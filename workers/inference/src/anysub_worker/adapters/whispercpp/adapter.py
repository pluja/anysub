from __future__ import annotations

import shutil
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from anysub_worker.adapter import (
    AdapterExecutionError,
    AdapterLibraryMissing,
    ProgressReporter,
    require_shared_media,
)
from anysub_worker.adapters.native.aligner import align_or_explain
from anysub_worker.adapters.native.audio import decode_audio
from anysub_worker.adapters.native.files import (
    ALIGNER_MODEL,
    ModelProfile,
    delete_weights,
    download_files,
    find_profile,
    native_model_root,
)
from anysub_worker.adapters.native.tools import AUDIOCPP_PROGRAM, WHISPER_PROGRAM
from anysub_worker.config import AdapterRuntimeSettings
from anysub_worker.devices import selected_device
from anysub_worker.hardware import physical_core_count
from anysub_worker.models import (
    AdapterCapability,
    AdapterManifest,
    AdapterModel,
    TranscriptArtifact,
    TranscriptionRequest,
)
from anysub_worker.progress import progress_span
from anysub_worker.remote.languages import WHISPER_LANGUAGE_CODES
from anysub_worker.transcripts.normalize import normalize_segments
from anysub_worker.transcripts.split import split_subtitle_segments
from anysub_worker.workspace import WORK_DIRECTORY_PREFIX

from .options import TranscriptionOptions, options_schema, parse_options
from .profiles import MODEL_PROFILES, VAD_MODEL
from .transcriber import WhisperRun, transcribe_file

ADAPTER_ID = "whispercpp"
MODEL_DOWNLOAD_SPAN = (0.0, 0.1)
TRANSCRIBE_SPAN = (0.14, 0.72)
WHISPER_LANGUAGES = frozenset(WHISPER_LANGUAGE_CODES.values())


class WhisperCppAdapter:
    """whisper.cpp transcription with Qwen3 forced alignment behind the adapter v1 contract."""

    def __init__(self, runtime: AdapterRuntimeSettings | None = None) -> None:
        self._runtime = runtime if runtime is not None else AdapterRuntimeSettings()

    @property
    def manifest(self) -> AdapterManifest:
        return AdapterManifest(
            id=ADAPTER_ID,
            displayName="Whisper",
            version=version("anysub-worker"),
            description="Whisper through whisper.cpp, in about 100 languages.",
            models=tuple(
                AdapterModel(
                    id=profile.id,
                    displayName=profile.display_name,
                    capabilities=(AdapterCapability.TRANSCRIBE, AdapterCapability.ALIGN),
                    languages="all",
                    description=profile.description,
                    parameterCount=profile.parameter_count,
                    requiredVramBytes=profile.required_vram_bytes,
                    recommendedRamBytes=profile.recommended_ram_bytes,
                    downloadSizeBytes=profile.remaining_download_bytes(self._model_root),
                    downloaded=profile.is_downloaded(self._model_root),
                    optionsSchema=options_schema(),
                )
                for profile in MODEL_PROFILES
            ),
        )

    async def download_model(self, model_id: str, report_progress: ProgressReporter) -> None:
        await download_files(self._profile(model_id), self._model_root, report_progress)

    async def delete_model(self, model_id: str) -> None:
        await delete_weights(self._profile(model_id), self._model_root)

    async def transcribe(
        self, request: TranscriptionRequest, report_progress: ProgressReporter
    ) -> TranscriptArtifact:
        media_path = require_shared_media(request.media_path, self._runtime.data_root)
        options = parse_options(request.options)
        _require_supported_language(request.language)
        profile = self._profile(request.model_id)
        if not profile.is_downloaded(self._model_root):
            await download_files(
                profile, self._model_root, progress_span(report_progress, *MODEL_DOWNLOAD_SPAN)
            )

        with TemporaryDirectory(prefix=WORK_DIRECTORY_PREFIX) as temporary:
            work_directory = Path(temporary)
            await report_progress(MODEL_DOWNLOAD_SPAN[1], "Loading source audio")
            audio, duration_us = await decode_audio(
                media_path, request.audio_track, work_directory / "audio.wav"
            )
            return await self._transcribe_audio(
                audio, duration_us, profile, request, options, work_directory, report_progress
            )

    async def _transcribe_audio(
        self,
        audio: Path,
        duration_us: int,
        profile: ModelProfile,
        request: TranscriptionRequest,
        options: TranscriptionOptions,
        work_directory: Path,
        report_progress: ProgressReporter,
    ) -> TranscriptArtifact:
        await report_progress(TRANSCRIBE_SPAN[0], f"Loading {request.model_id} model")
        device = selected_device(self._runtime.device)
        result = await transcribe_file(
            WhisperRun(
                model=profile.weights.local_path(self._model_root),
                vad_model=VAD_MODEL.local_path(self._model_root),
                audio=audio,
                language=request.language,
                prompt=options.prompt,
                threads=self._threads,
                use_gpu=device != "cpu",
            ),
            work_directory,
            progress_span(report_progress, *TRANSCRIBE_SPAN),
        )
        language = result.language
        segments = result.segments

        alignment_fallback: str | None = None
        if options.alignment and segments:
            await report_progress(TRANSCRIBE_SPAN[1], f"Aligning {language} word timestamps")
            segments, alignment_fallback = await align_or_explain(
                segments,
                audio=audio,
                language=language,
                model=ALIGNER_MODEL.local_path(self._model_root),
                backend=device,
                threads=self._threads,
                work_directory=work_directory / "align",
            )

        if segments:
            await report_progress(0.88, "Splitting readable subtitle cues")
            segments = split_subtitle_segments(
                segments, language=language, max_line_length=options.max_line_length
            )

        await report_progress(0.94, "Building subtitle cues")
        metadata: dict[str, object] = {
            "adapter": ADAPTER_ID,
            "model": request.model_id,
            "alignment": options.alignment and alignment_fallback is None,
            "device": device,
            "maxLineLength": options.max_line_length,
        }
        if alignment_fallback is not None:
            metadata["alignmentFallback"] = alignment_fallback
        artifact = normalize_segments(
            segments, language=language, duration_us=duration_us, metadata=metadata
        )
        await report_progress(0.99, "Saving aligned transcript")
        return artifact

    @property
    def _model_root(self) -> Path:
        return native_model_root(self._runtime)

    @property
    def _threads(self) -> int:
        return self._runtime.cpu_threads or physical_core_count()

    def _profile(self, model_id: str) -> ModelProfile:
        return find_profile(MODEL_PROFILES, model_id)


class InstalledWhisperCppAdapter(WhisperCppAdapter):
    """Skips whisper.cpp on worker images built without its programs."""

    def __init__(self) -> None:
        for program in (WHISPER_PROGRAM, AUDIOCPP_PROGRAM):
            if shutil.which(program) is None:
                raise AdapterLibraryMissing(f"{program} is not installed in this worker image")
        super().__init__()


def _require_supported_language(language: str | None) -> None:
    if language is None or language in WHISPER_LANGUAGES:
        return
    raise AdapterExecutionError(
        f"whisper.cpp cannot transcribe the language code {language}. Choose another language "
        "or automatic detection.",
        retryable=False,
    )
