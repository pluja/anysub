from __future__ import annotations

import shutil
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from anysub_worker.adapter import (
    AdapterExecutionError,
    AdapterLibraryMissing,
    ProgressReporter,
    require_shared_media,
)
from anysub_worker.adapters.native.aligner import align_or_explain, supports_language
from anysub_worker.adapters.native.audio import AudioWindow, decode_audio, write_windows
from anysub_worker.adapters.native.files import (
    ALIGNER_MODEL,
    ModelProfile,
    delete_weights,
    download_files,
    find_profile,
    native_model_root,
)
from anysub_worker.adapters.native.tools import AUDIOCPP_PROGRAM, WHISPER_PROGRAM
from anysub_worker.adapters.whispercpp.transcriber import WhisperRun, transcribe_file
from anysub_worker.config import AdapterRuntimeSettings
from anysub_worker.devices import selected_device
from anysub_worker.hardware import physical_core_count
from anysub_worker.models import (
    AdapterCapability,
    AdapterManifest,
    AdapterModel,
    TranscriptArtifact,
    TranscriptionRequest,
    WorkerDevice,
)
from anysub_worker.options import ALIGNMENT, MAX_LINE_LENGTH
from anysub_worker.progress import progress_span
from anysub_worker.remote.languages import WHISPER_LANGUAGE_CODES
from anysub_worker.transcripts.normalize import normalize_segments
from anysub_worker.transcripts.segments import WhisperSegment, WhisperWord
from anysub_worker.transcripts.split import split_subtitle_segments
from anysub_worker.workspace import WORK_DIRECTORY_PREFIX

from .profiles import LANGUAGE_MODEL, MODEL_PROFILES, PARAKEET_LANGUAGES
from .transcriber import (
    detect_language,
    lost_its_way,
    plan_windows,
    sentence_segments,
    transcribe_windows,
)

ADAPTER_ID = "parakeet"
OPTIONS = (ALIGNMENT, MAX_LINE_LENGTH)
MODEL_DOWNLOAD_SPAN = (0.0, 0.1)
TRANSCRIBE_SPAN = (0.2, 0.72)
# audio.cpp ships Silero next to its program, in the format it reads.
VOICE_MODEL_DIRECTORY = "silero_vad"
UNDETERMINED_LANGUAGE = "und"


@dataclass(frozen=True)
class TranscriptionOptions:
    alignment: bool
    max_line_length: int


class ParakeetAdapter:
    """Parakeet transcription through audio.cpp, for 25 European languages."""

    def __init__(self, runtime: AdapterRuntimeSettings | None = None) -> None:
        self._runtime = runtime if runtime is not None else AdapterRuntimeSettings()

    @property
    def manifest(self) -> AdapterManifest:
        return AdapterManifest(
            id=ADAPTER_ID,
            displayName="Parakeet",
            version=version("anysub-worker"),
            description="NVIDIA's Parakeet through audio.cpp, fast even on a processor.",
            models=tuple(
                AdapterModel(
                    id=profile.id,
                    displayName=profile.display_name,
                    capabilities=(AdapterCapability.TRANSCRIBE, AdapterCapability.ALIGN),
                    languages=PARAKEET_LANGUAGES,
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
        if request.language is not None:
            _require_supported_language(request.language, detected=False)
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
        device = selected_device(self._runtime.device)
        await report_progress(0.12, "Finding speech")
        # audio.cpp refuses audio without samples.
        windows = (
            await plan_windows(
                audio,
                voice_model=_require_voice_model(),
                threads=self._threads,
                work_directory=work_directory,
            )
            if duration_us > 0
            else []
        )
        files = write_windows(audio, windows, work_directory)
        # A recording without speech has no language to hear, like an empty
        # Whisper transcript.
        language = request.language or (
            await self._detect_language(windows, files, device, work_directory, report_progress)
            if windows
            else UNDETERMINED_LANGUAGE
        )

        segments: list[WhisperSegment] = []
        retranscribed: list[AudioWindow] = []
        if windows:
            await report_progress(TRANSCRIBE_SPAN[0], "Transcribing speech")
            heard = await transcribe_windows(
                windows,
                files,
                model=profile.weights.local_path(self._model_root),
                backend=device,
                threads=self._threads,
                work_directory=work_directory,
                report_progress=progress_span(report_progress, *TRANSCRIBE_SPAN),
            )
            retranscribed = [window for window in windows if lost_its_way(window, heard[window.id])]
            if retranscribed:
                await report_progress(
                    TRANSCRIBE_SPAN[1], "Transcribing hard passages again with Whisper"
                )
            redone = {
                window.id: await self._transcribe_with_whisper(
                    window, files[window.id], language, device, work_directory
                )
                for window in retranscribed
            }
            segments = [
                segment
                for window in windows
                for segment in (
                    redone[window.id]
                    if window.id in redone
                    else sentence_segments(heard[window.id])
                )
            ]

        # Parakeet times every word itself. The aligner, where it knows the
        # language, times them more precisely.
        refine = options.alignment and supports_language(language) and bool(segments)
        alignment_fallback: str | None = None
        if refine:
            await report_progress(TRANSCRIBE_SPAN[1], f"Aligning {language} word timestamps")
            aligned, alignment_fallback = await align_or_explain(
                segments,
                audio=audio,
                language=language,
                model=ALIGNER_MODEL.local_path(self._model_root),
                backend=device,
                threads=self._threads,
                work_directory=work_directory / "align",
            )
            segments = keep_model_times(aligned, segments)

        if segments:
            await report_progress(0.88, "Splitting readable subtitle cues")
            segments = split_subtitle_segments(
                segments, language=language, max_line_length=options.max_line_length
            )

        await report_progress(0.94, "Building subtitle cues")
        metadata: dict[str, object] = {
            "adapter": ADAPTER_ID,
            "model": request.model_id,
            "alignment": refine and alignment_fallback is None,
            "device": device,
            "maxLineLength": options.max_line_length,
        }
        if alignment_fallback is not None:
            metadata["alignmentFallback"] = alignment_fallback
        if retranscribed:
            metadata["whisperWindows"] = len(retranscribed)
        artifact = normalize_segments(
            segments, language=language, duration_us=duration_us, metadata=metadata
        )
        await report_progress(0.99, "Saving transcript")
        return artifact

    async def _detect_language(
        self,
        windows: list[AudioWindow],
        files: dict[str, Path],
        device: WorkerDevice,
        work_directory: Path,
        report_progress: ProgressReporter,
    ) -> str:
        await report_progress(0.16, "Detecting the spoken language")
        # Whisper hears the language best in a long stretch of speech near the start.
        sample = max(windows[:3], key=lambda window: window.end - window.start)
        language = await detect_language(
            files[sample.id],
            model=LANGUAGE_MODEL.local_path(self._model_root),
            threads=self._threads,
            use_gpu=device != "cpu",
            work_directory=work_directory,
        )
        _require_supported_language(language, detected=True)
        return language

    async def _transcribe_with_whisper(
        self,
        window: AudioWindow,
        audio: Path,
        language: str,
        device: WorkerDevice,
        work_directory: Path,
    ) -> list[WhisperSegment]:
        """Transcribes a window Parakeet lost its way in with Whisper Base, which is
        already downloaded for language detection and stays steady on such speech."""
        directory = work_directory / f"whisper_{window.id}"
        directory.mkdir()
        result = await transcribe_file(
            WhisperRun(
                model=LANGUAGE_MODEL.local_path(self._model_root),
                vad_model=None,
                audio=audio,
                language=language,
                prompt=None,
                threads=self._threads,
                use_gpu=device != "cpu",
            ),
            directory,
            _ignore_progress,
        )
        return [
            {
                **segment,
                "start": segment["start"] + window.start,
                "end": segment["end"] + window.start,
            }
            for segment in result.segments
        ]

    @property
    def _model_root(self) -> Path:
        return native_model_root(self._runtime)

    @property
    def _threads(self) -> int:
        return self._runtime.cpu_threads or physical_core_count()

    def _profile(self, model_id: str) -> ModelProfile:
        return find_profile(MODEL_PROFILES, model_id)


class InstalledParakeetAdapter(ParakeetAdapter):
    """Skips Parakeet on worker images built without audio.cpp and whisper.cpp."""

    def __init__(self) -> None:
        for program in (WHISPER_PROGRAM, AUDIOCPP_PROGRAM):
            if shutil.which(program) is None:
                raise AdapterLibraryMissing(f"{program} is not installed in this worker image")
        voice_model = _voice_model()
        if voice_model is None or not voice_model.is_dir():
            raise AdapterLibraryMissing("audio.cpp's Silero model is not in this worker image")
        super().__init__()


async def _ignore_progress(fraction: float, message: str) -> None:
    return None


def options_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {option.name: option.schema() for option in OPTIONS},
        "additionalProperties": False,
    }


def parse_options(options: dict[str, Any]) -> TranscriptionOptions:
    return TranscriptionOptions(
        alignment=ALIGNMENT.parse(options), max_line_length=MAX_LINE_LENGTH.parse(options)
    )


def keep_model_times(
    aligned: list[WhisperSegment], transcribed: list[WhisperSegment]
) -> list[WhisperSegment]:
    """Gives words the aligner could not place, such as numbers it skipped, the times
    Parakeet gave them, so no word loses its time. A segment whose words the aligner
    split differently keeps the aligner's words, and the splitter times the rest."""
    merged: list[WhisperSegment] = []
    for aligned_segment, transcribed_segment in zip(aligned, transcribed, strict=True):
        aligned_words = aligned_segment.get("words") or []
        own_words = transcribed_segment.get("words") or []
        if len(aligned_words) != len(own_words):
            merged.append(aligned_segment)
            continue
        words: list[WhisperWord] = []
        for word, own in zip(aligned_words, own_words, strict=True):
            if "start" in word or "start" not in own or "end" not in own:
                words.append(word)
                continue
            timed: WhisperWord = {"word": word["word"], "start": own["start"], "end": own["end"]}
            words.append(timed)
        merged.append({**aligned_segment, "words": words})
    return merged


def _voice_model() -> Path | None:
    program = shutil.which(AUDIOCPP_PROGRAM)
    return Path(program).resolve().parent / VOICE_MODEL_DIRECTORY if program else None


def _require_voice_model() -> Path:
    voice_model = _voice_model()
    if voice_model is None or not voice_model.is_dir():
        raise AdapterExecutionError(
            "audio.cpp's Silero model is not in this worker image.", retryable=False
        )
    return voice_model


def _require_supported_language(language: str, *, detected: bool) -> None:
    if language in PARAKEET_LANGUAGES:
        return
    name = _language_name(language)
    if detected:
        message = (
            f"This recording seems to be in {name}, which Parakeet doesn't know. "
            "Transcribe it with a Whisper model, or choose its language if it is one "
            "of Parakeet's."
        )
    else:
        message = f"Parakeet doesn't know {name}. Transcribe it with a Whisper model."
    raise AdapterExecutionError(message, retryable=False)


def _language_name(code: str) -> str:
    name = next((name for name, value in WHISPER_LANGUAGE_CODES.items() if value == code), None)
    return name.title() if name else f"the language {code}"
