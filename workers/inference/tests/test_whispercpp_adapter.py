import asyncio
import json
import re
import wave
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest

from anysub_worker import devices, hub_cache
from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.adapters.whispercpp import adapter as adapter_module
from anysub_worker.adapters.whispercpp import aligner as aligner_module
from anysub_worker.adapters.whispercpp import transcriber as transcriber_module
from anysub_worker.adapters.whispercpp.adapter import WhisperCppAdapter
from anysub_worker.adapters.whispercpp.profiles import (
    ALIGNER_MODEL,
    VAD_MODEL,
    HubFile,
    find_profile,
)
from anysub_worker.adapters.whispercpp.tools import tool_failure
from anysub_worker.config import WorkerSettings
from anysub_worker.models import TranscriptionRequest, WorkerGpu

MODEL_ROOT_NAME = "whispercpp"
SPEECH = [
    {"offsets": {"from": 0, "to": 2000}, "text": " Hello, world."},
    {"offsets": {"from": 2500, "to": 4000}, "text": " Good to see you."},
]


def model_root(settings: WorkerSettings) -> Path:
    return settings.runtime.model_root / MODEL_ROOT_NAME


def place(settings: WorkerSettings, *files: HubFile) -> None:
    for file in files:
        path = file.local_path(model_root(settings))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def place_model(settings: WorkerSettings, model_id: str = "small") -> None:
    profile = find_profile(model_id)
    assert profile is not None
    place(settings, *profile.files)


class FakeTools:
    """Stands in for whisper-cli and audiocpp_cli, writing the files each one writes."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.aligner_failure: str | None = None

    async def __call__(
        self,
        arguments: Sequence[str],
        *,
        cwd: Path,
        on_line: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.calls.append(list(arguments))
        if arguments[0] == "whisper-cli":
            if on_line is not None:
                await on_line("whisper_print_progress_callback: progress =  50%")
            stem = Path(arguments[arguments.index("-of") + 1])
            language = arguments[arguments.index("-l") + 1]
            document = {
                "result": {"language": "en" if language == "auto" else language},
                "transcription": SPEECH,
            }
            stem.with_suffix(".json").write_text(json.dumps(document))
            return
        if self.aligner_failure is not None:
            raise tool_failure("audiocpp_cli", 1, [self.aligner_failure])
        requests = json.loads((cwd / "requests.json").read_text())["requests"]
        for request in requests:
            words = re.findall(r"\w+", request["text"])
            times = [
                {"word": word, "start_sample": index * 8000, "end_sample": index * 8000 + 6400}
                for index, word in enumerate(words)
            ]
            (cwd / f"words_{request['id']}.json").write_text(json.dumps(times))

    def program_arguments(self, program: str) -> list[str]:
        return next(call for call in self.calls if call[0] == program)

    def ran_aligner(self) -> bool:
        return any(call[0] == "audiocpp_cli" for call in self.calls)


@pytest.fixture
def tools(monkeypatch: pytest.MonkeyPatch) -> FakeTools:
    fake = FakeTools()
    monkeypatch.setattr(transcriber_module, "run_tool", fake)
    monkeypatch.setattr(aligner_module, "run_tool", fake)

    async def decode_audio(source: Path, track: int, output: Path) -> tuple[Path, int]:
        with wave.open(str(output), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16_000)
            audio.writeframes(b"\0\0" * 16_000 * 5)
        return output, 5_000_000

    monkeypatch.setattr(adapter_module, "_decode_audio", decode_audio)
    return fake


def request(settings: WorkerSettings, **overrides: object) -> TranscriptionRequest:
    media = settings.runtime.data_root / "media.wav"
    media.touch()
    fields: dict[str, object] = {
        "jobId": "job-1",
        "projectId": "project-1",
        "runId": "run-1",
        "modelId": "small",
        "language": None,
        "mediaPath": str(media),
        "options": {},
    }
    fields.update(overrides)
    return TranscriptionRequest.model_validate(fields)


async def ignore_progress(fraction: float, message: str) -> None:
    return None


def test_manifest_lists_models_with_their_full_download_size(settings: WorkerSettings) -> None:
    manifest = WhisperCppAdapter(settings.runtime).manifest

    assert manifest.id == "whispercpp"
    small = next(model for model in manifest.models if model.id == "small")
    assert small.downloaded is False
    assert small.download_size_bytes == (
        487_601_967 + VAD_MODEL.download_size_bytes + ALIGNER_MODEL.download_size_bytes
    )
    assert set(small.options_schema["properties"]) == {"alignment", "maxLineLength", "prompt"}


def test_a_model_counts_as_downloaded_only_with_the_shared_files(
    settings: WorkerSettings,
) -> None:
    profile = find_profile("small")
    assert profile is not None
    place(settings, profile.weights)
    assert not profile.is_downloaded(model_root(settings))

    place(settings, VAD_MODEL, ALIGNER_MODEL)
    assert profile.is_downloaded(model_root(settings))


async def test_a_transcript_gets_aligned_word_times_and_keeps_punctuation(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    artifact = await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings), ignore_progress
    )

    assert artifact.language == "en"
    assert [cue.text for cue in artifact.cues] == ["Hello, world.", "Good to see you."]
    first_words = artifact.cues[0].words
    assert [word.text for word in first_words] == ["Hello,", "world."]
    assert [(word.start_us, word.end_us) for word in first_words] == [
        (0, 400_000),
        (500_000, 900_000),
    ]
    assert artifact.metadata["alignment"] is True
    assert "alignmentFallback" not in artifact.metadata


async def test_whisper_runs_on_the_cpu_with_voice_detection_and_the_prompt(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings, language="es", options={"prompt": "Names: Anysub."}), ignore_progress
    )

    arguments = tools.program_arguments("whisper-cli")
    assert arguments[arguments.index("-l") + 1] == "es"
    assert arguments[arguments.index("-vm") + 1] == str(VAD_MODEL.local_path(model_root(settings)))
    assert "--vad" in arguments
    assert "-ng" in arguments
    assert arguments[arguments.index("--prompt") + 1] == "Names: Anysub."
    aligner = tools.program_arguments("audiocpp_cli")
    assert aligner[aligner.index("--backend") + 1] == "cpu"


async def test_both_programs_run_on_the_gpu_found(
    settings: WorkerSettings, tools: FakeTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    place_model(settings)
    radeon = WorkerGpu(name="AMD Radeon Graphics", backend="vulkan", totalMemoryBytes=2**34)
    monkeypatch.setattr(devices, "detected_gpus", lambda: (radeon,))
    artifact = await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings), ignore_progress
    )

    assert "-ng" not in tools.program_arguments("whisper-cli")
    aligner = tools.program_arguments("audiocpp_cli")
    assert aligner[aligner.index("--backend") + 1] == "vulkan"
    assert artifact.metadata["device"] == "vulkan"


async def test_the_processor_setting_keeps_models_off_the_gpu(
    settings: WorkerSettings, tools: FakeTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    place_model(settings)
    radeon = WorkerGpu(name="AMD Radeon Graphics", backend="vulkan", totalMemoryBytes=2**34)
    monkeypatch.setattr(devices, "detected_gpus", lambda: (radeon,))
    runtime = settings.runtime.model_copy(update={"device": "cpu"})
    artifact = await WhisperCppAdapter(runtime).transcribe(request(settings), ignore_progress)

    assert "-ng" in tools.program_arguments("whisper-cli")
    assert artifact.metadata["device"] == "cpu"


async def test_languages_the_aligner_lacks_keep_unaligned_cues(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    artifact = await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings, language="nl"), ignore_progress
    )

    assert all(cue.words == () for cue in artifact.cues)
    assert artifact.metadata["alignment"] is False
    assert "nl" in str(artifact.metadata["alignmentFallback"])
    assert not tools.ran_aligner()


async def test_an_aligner_failure_keeps_the_unaligned_transcript(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    tools.aligner_failure = "ggml_vulkan: ErrorOutOfDeviceMemory"
    artifact = await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings), ignore_progress
    )

    assert [cue.text for cue in artifact.cues] == ["Hello, world.", "Good to see you."]
    assert artifact.metadata["alignment"] is False
    assert "ran out of memory" in str(artifact.metadata["alignmentFallback"])


async def test_alignment_can_be_turned_off(settings: WorkerSettings, tools: FakeTools) -> None:
    place_model(settings)
    artifact = await WhisperCppAdapter(settings.runtime).transcribe(
        request(settings, options={"alignment": False}), ignore_progress
    )

    assert artifact.metadata["alignment"] is False
    assert "alignmentFallback" not in artifact.metadata
    assert not tools.ran_aligner()


async def test_whisper_progress_maps_onto_the_transcription_span(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    reports: list[tuple[float, str]] = []

    async def record(fraction: float, message: str) -> None:
        reports.append((fraction, message))

    await WhisperCppAdapter(settings.runtime).transcribe(request(settings), record)

    assert (pytest.approx(0.43), "Transcribing speech") in reports


async def test_an_unsupported_language_fails_permanently(
    settings: WorkerSettings, tools: FakeTools
) -> None:
    place_model(settings)
    with pytest.raises(AdapterExecutionError) as caught:
        await WhisperCppAdapter(settings.runtime).transcribe(
            request(settings, language="xx"), ignore_progress
        )

    assert caught.value.retryable is False
    assert tools.calls == []


async def test_only_missing_files_download_before_transcribing(
    settings: WorkerSettings, tools: FakeTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    place(settings, VAD_MODEL)
    downloaded: list[str] = []

    async def download(file: HubFile, root: Path, report: object, *, command: object) -> None:
        downloaded.append(file.path)
        place(settings, file)

    monkeypatch.setattr(adapter_module, "download_profile", download)
    await WhisperCppAdapter(settings.runtime).transcribe(request(settings), ignore_progress)

    assert downloaded == [ALIGNER_MODEL.path, "ggml-small.bin"]


async def test_deleting_a_model_keeps_the_shared_files(settings: WorkerSettings) -> None:
    place_model(settings)
    profile = find_profile("small")
    assert profile is not None

    await WhisperCppAdapter(settings.runtime).delete_model("small")

    root = model_root(settings)
    assert not profile.weights.is_downloaded(root)
    assert VAD_MODEL.is_downloaded(root)
    assert ALIGNER_MODEL.is_downloaded(root)


def test_out_of_memory_output_reads_as_a_memory_problem() -> None:
    error = tool_failure("whisper-cli", 1, ["ggml_vulkan: ErrorOutOfDeviceMemory"])

    assert "ran out of memory" in str(error)
    assert error.retryable is False


def test_other_failures_report_the_last_output_line() -> None:
    error = tool_failure("whisper-cli", 2, ["loading model", "error: invalid model file", ""])

    assert str(error) == "whisper-cli exited with code 2: error: invalid model file"


async def test_deleting_a_model_keeps_the_other_models(settings: WorkerSettings) -> None:
    place_model(settings, "tiny")
    place_model(settings, "small")

    await WhisperCppAdapter(settings.runtime).delete_model("tiny")

    small = find_profile("small")
    assert small is not None
    assert small.is_downloaded(model_root(settings))


async def test_a_cancelled_download_keeps_the_other_models(
    settings: WorkerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    place_model(settings, "tiny")
    medium = find_profile("medium")
    assert medium is not None
    partial = medium.weights.cache_directory(model_root(settings)) / "blobs" / "partial"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"half")

    async def cancelled(*args: object) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(hub_cache, "_run_download", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await WhisperCppAdapter(settings.runtime).download_model("medium", ignore_progress)

    tiny = find_profile("tiny")
    assert tiny is not None
    assert tiny.is_downloaded(model_root(settings))
    assert not partial.exists()
