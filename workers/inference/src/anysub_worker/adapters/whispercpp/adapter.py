from __future__ import annotations

import logging
import shutil
import sys
import wave
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from anysub_worker.adapter import (
    AdapterExecutionError,
    AdapterLibraryMissing,
    ProgressReporter,
    require_audio_track,
    require_shared_media,
)
from anysub_worker.config import AdapterRuntimeSettings
from anysub_worker.devices import selected_device
from anysub_worker.errors import describe_error
from anysub_worker.hardware import physical_core_count
from anysub_worker.hub_cache import delete_profile, download_profile
from anysub_worker.media.probe import normalize_probe, probe_source
from anysub_worker.media.process import run_media_tool, scaled_timeout_seconds
from anysub_worker.media.tracks import audio_track_map
from anysub_worker.models import (
    AdapterCapability,
    AdapterManifest,
    AdapterModel,
    TranscriptArtifact,
    TranscriptionRequest,
    WorkerDevice,
)
from anysub_worker.progress import progress_span
from anysub_worker.remote.languages import WHISPER_LANGUAGE_CODES
from anysub_worker.timing import MICROSECONDS_PER_SECOND
from anysub_worker.transcripts.normalize import normalize_segments
from anysub_worker.transcripts.segments import WhisperSegment
from anysub_worker.transcripts.split import split_subtitle_segments
from anysub_worker.workspace import WORK_DIRECTORY_PREFIX

from .aligner import ALIGNER_PROGRAM, SAMPLE_RATE, align_segments, supports_language
from .options import TranscriptionOptions, options_schema, parse_options
from .profiles import (
    ALIGNER_MODEL,
    MODEL_PROFILES,
    VAD_MODEL,
    HubFile,
    ModelProfile,
    find_profile,
)
from .transcriber import WHISPER_PROGRAM, WhisperRun, transcribe_file

MODEL_DOWNLOAD_SPAN = (0.0, 0.1)
TRANSCRIBE_SPAN = (0.14, 0.72)
DECODE_SECONDS_PER_MEDIA_SECOND = 0.25
DECODE_TIMEOUT_FLOOR_SECONDS = 120
WHISPER_LANGUAGES = frozenset(WHISPER_LANGUAGE_CODES.values())
DOWNLOAD_MODULE = f"{__package__}.download"
LOGGER = logging.getLogger(__name__)


class WhisperCppAdapter:
    """whisper.cpp transcription with Qwen3 forced alignment behind the adapter v1 contract."""

    def __init__(self, runtime: AdapterRuntimeSettings | None = None) -> None:
        self._runtime = runtime if runtime is not None else AdapterRuntimeSettings()

    @property
    def manifest(self) -> AdapterManifest:
        return AdapterManifest(
            id="whispercpp",
            displayName="whisper.cpp",
            version=version("anysub-worker"),
            description="Local Whisper transcription with accurate word timing.",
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
                    downloadSizeBytes=profile.download_size_bytes,
                    downloaded=profile.is_downloaded(self._model_root),
                    optionsSchema=options_schema(),
                )
                for profile in MODEL_PROFILES
            ),
        )

    async def download_model(self, model_id: str, report_progress: ProgressReporter) -> None:
        await self._download(self._profile(model_id), report_progress)

    async def delete_model(self, model_id: str) -> None:
        # The voice detection and aligner files stay, since every model shares them.
        await delete_profile(self._profile(model_id).weights, self._model_root)

    async def transcribe(
        self, request: TranscriptionRequest, report_progress: ProgressReporter
    ) -> TranscriptArtifact:
        media_path = require_shared_media(request.media_path, self._runtime.data_root)
        options = parse_options(request.options)
        _require_supported_language(request.language)
        profile = self._profile(request.model_id)
        if not profile.is_downloaded(self._model_root):
            await self._download(profile, progress_span(report_progress, *MODEL_DOWNLOAD_SPAN))

        with TemporaryDirectory(prefix=WORK_DIRECTORY_PREFIX) as temporary:
            work_directory = Path(temporary)
            await report_progress(MODEL_DOWNLOAD_SPAN[1], "Loading source audio")
            audio, duration_us = await _decode_audio(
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
            segments, alignment_fallback = await self._align(
                segments, audio, language, device, work_directory
            )

        if segments:
            await report_progress(0.88, "Splitting readable subtitle cues")
            segments = split_subtitle_segments(
                segments, language=language, max_line_length=options.max_line_length
            )

        await report_progress(0.94, "Building subtitle cues")
        metadata: dict[str, object] = {
            "adapter": "whispercpp",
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

    async def _align(
        self,
        segments: list[WhisperSegment],
        audio: Path,
        language: str,
        device: WorkerDevice,
        work_directory: Path,
    ) -> tuple[list[WhisperSegment], str | None]:
        """Returns word-aligned segments, or the unaligned ones and why alignment failed."""
        if not supports_language(language):
            return segments, f"Word timing is not available for the language code {language}."
        align_directory = work_directory / "align"
        align_directory.mkdir()
        try:
            aligned = await align_segments(
                segments,
                audio=audio,
                language=language,
                model=ALIGNER_MODEL.local_path(self._model_root),
                backend=device,
                threads=self._threads,
                work_directory=align_directory,
            )
        except AdapterExecutionError as error:
            fallback = describe_error(error)
            LOGGER.warning(
                "Forced alignment failed for %s, keeping unaligned segments: %s",
                language,
                fallback,
            )
            return segments, fallback
        return aligned, None

    @property
    def _model_root(self) -> Path:
        return self._runtime.model_root / "whispercpp"

    @property
    def _threads(self) -> int:
        return self._runtime.cpu_threads or physical_core_count()

    async def _download(self, profile: ModelProfile, report_progress: ProgressReporter) -> None:
        missing = [file for file in profile.files if not file.is_downloaded(self._model_root)]
        total = sum(file.download_size_bytes for file in missing)
        done = 0
        for file in missing:
            span = (done / total, (done + file.download_size_bytes) / total)
            await self._download_file(file, progress_span(report_progress, *span))
            done += file.download_size_bytes
        await report_progress(1.0, f"Downloaded {profile.display_name}")

    async def _download_file(self, file: HubFile, report_progress: ProgressReporter) -> None:
        await download_profile(
            file,
            self._model_root,
            report_progress,
            command=(
                sys.executable,
                "-m",
                DOWNLOAD_MODULE,
                file.repository,
                file.revision,
                file.path,
                str(file.cache_directory(self._model_root).parent),
            ),
        )

    def _profile(self, model_id: str) -> ModelProfile:
        profile = find_profile(model_id)
        if profile is None:
            raise AdapterExecutionError(f"Unknown model: {model_id}.", retryable=False)
        return profile


class InstalledWhisperCppAdapter(WhisperCppAdapter):
    """Skips whisper.cpp on worker images built without its programs."""

    def __init__(self) -> None:
        for program in (WHISPER_PROGRAM, ALIGNER_PROGRAM):
            if shutil.which(program) is None:
                raise AdapterLibraryMissing(f"{program} is not installed in this worker image")
        super().__init__()


async def _decode_audio(source: Path, track: int, output: Path) -> tuple[Path, int]:
    """Writes one audio track as the 16 kHz mono WAV both whisper.cpp and the aligner read."""
    probe = normalize_probe(await probe_source(source))
    require_audio_track(probe, track)
    await run_media_tool(
        [
            "-v", "error", "-nostdin", "-i", str(source), *audio_track_map(track),
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(output),
        ],
        scaled_timeout_seconds(
            probe.duration_us, DECODE_SECONDS_PER_MEDIA_SECOND, DECODE_TIMEOUT_FLOOR_SECONDS
        ),
    )  # fmt: skip
    with wave.open(str(output), "rb") as decoded:
        frames = decoded.getnframes()
    return output, frames * MICROSECONDS_PER_SECOND // SAMPLE_RATE


def _require_supported_language(language: str | None) -> None:
    if language is None or language in WHISPER_LANGUAGES:
        return
    raise AdapterExecutionError(
        f"whisper.cpp cannot transcribe the language code {language}. Choose another language "
        "or automatic detection.",
        retryable=False,
    )
