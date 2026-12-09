"""Stand-ins for whisper-cli and audiocpp_cli, which write the files each real
program writes, and helpers to place model files without downloading them."""

import json
import re
import wave
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest

from anysub_worker.adapters.native import aligner, files
from anysub_worker.adapters.native.files import HubFile, ModelProfile, native_model_root
from anysub_worker.adapters.native.tools import tool_failure
from anysub_worker.adapters.parakeet import adapter as parakeet_adapter
from anysub_worker.adapters.parakeet import transcriber as parakeet_transcriber
from anysub_worker.adapters.whispercpp import adapter as whispercpp_adapter
from anysub_worker.adapters.whispercpp import transcriber as whispercpp_transcriber
from anysub_worker.config import WorkerSettings
from anysub_worker.models import TranscriptionRequest

SAMPLES_PER_SECOND = 16_000
AUDIO_SECONDS = 5
WHISPER_SPEECH = [
    {"offsets": {"from": 0, "to": 2000}, "text": " Hello, world."},
    {"offsets": {"from": 2500, "to": 4000}, "text": " Good to see you."},
]

type LineCallback = Callable[[str], Awaitable[None]]


class FakeNativeTools:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.aligner_failure: str | None = None
        self.detected_language = "en"
        self.audio_seconds = AUDIO_SECONDS
        # Speech windows in seconds, as Silero would find them.
        self.speech_windows: list[tuple[float, float]] = [(0.0, 2.0), (2.5, 4.0)]
        # What Parakeet hears in each window, by window position.
        self.parakeet_text = ["Hello, world.", "Good to see you."]

    async def __call__(
        self, arguments: Sequence[str], *, cwd: Path, on_line: LineCallback | None = None
    ) -> None:
        self.calls.append(list(arguments))
        if arguments[0] == "whisper-cli":
            await self._whisper(arguments, on_line)
            return
        task = arguments[arguments.index("--task") + 1]
        if task == "vad":
            self._voice_detection(cwd)
        elif task == "asr":
            await self._parakeet(cwd, on_line)
        else:
            self._aligner(cwd)

    def program_arguments(self, program: str, task: str | None = None) -> list[str]:
        return next(
            call
            for call in self.calls
            if call[0] == program and (task is None or call[call.index("--task") + 1] == task)
        )

    def ran(self, program: str, task: str | None = None) -> bool:
        try:
            self.program_arguments(program, task)
        except StopIteration:
            return False
        return True

    async def _whisper(self, arguments: Sequence[str], on_line: LineCallback | None) -> None:
        assert on_line is not None
        if "-dl" in arguments:
            await on_line(
                f"whisper_full_with_state: auto-detected language: {self.detected_language} "
                "(p = 0.990000)"
            )
            return
        await on_line("whisper_print_progress_callback: progress =  50%")
        stem = Path(arguments[arguments.index("-of") + 1])
        language = arguments[arguments.index("-l") + 1]
        document = {
            "result": {"language": "en" if language == "auto" else language},
            "transcription": WHISPER_SPEECH,
        }
        stem.with_suffix(".json").write_text(json.dumps(document))

    def _voice_detection(self, cwd: Path) -> None:
        windows = [
            {
                "index": index,
                "start_sample": int(start * SAMPLES_PER_SECOND),
                "end_sample": int(end * SAMPLES_PER_SECOND),
            }
            for index, (start, end) in enumerate(self.speech_windows)
        ]
        (cwd / "windows.json").write_text(json.dumps(windows))

    async def _parakeet(self, cwd: Path, on_line: LineCallback | None) -> None:
        assert on_line is not None
        requests = json.loads((cwd / "requests.json").read_text())["requests"]
        for index, request in enumerate(requests):
            text = self.parakeet_text[index]
            (cwd / f"text_{request['id']}.txt").write_text(text)
            if text:
                (cwd / f"words_{request['id']}.json").write_text(json.dumps(_timed(text.split())))
            await on_line(f"request_index={index}")

    def _aligner(self, cwd: Path) -> None:
        if self.aligner_failure is not None:
            raise tool_failure("audiocpp_cli", 1, [self.aligner_failure])
        requests = json.loads((cwd / "requests.json").read_text())["requests"]
        for request in requests:
            words = re.findall(r"\w+", request["text"])
            if words:
                (cwd / f"words_{request['id']}.json").write_text(json.dumps(_timed(words)))


def _timed(words: list[str]) -> list[dict[str, object]]:
    """Gives each word half a second, as an engine reports them in samples."""
    return [
        {"word": word, "start_sample": index * 8000, "end_sample": index * 8000 + 6400}
        for index, word in enumerate(words)
    ]


@pytest.fixture
def tools(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeNativeTools:
    fake = FakeNativeTools()
    for module in (whispercpp_transcriber, parakeet_transcriber, aligner):
        monkeypatch.setattr(module, "run_tool", fake)
    voice_model = tmp_path / "silero_vad"
    voice_model.mkdir()
    monkeypatch.setattr(parakeet_adapter, "_voice_model", lambda: voice_model)

    async def decode_audio(source: Path, track: int, output: Path) -> tuple[Path, int]:
        with wave.open(str(output), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(SAMPLES_PER_SECOND)
            audio.writeframes(b"\0\0" * SAMPLES_PER_SECOND * fake.audio_seconds)
        return output, fake.audio_seconds * 1_000_000

    for module in (whispercpp_adapter, parakeet_adapter):
        monkeypatch.setattr(module, "decode_audio", decode_audio)
    return fake


@pytest.fixture
def downloads(settings: WorkerSettings, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Records each downloaded file's path and places the file instead."""
    downloaded: list[str] = []

    async def download(file: HubFile, root: Path, report: object, *, command: object) -> None:
        downloaded.append(file.path)
        place(settings, file)

    monkeypatch.setattr(files, "download_profile", download)
    return downloaded


def model_root(settings: WorkerSettings) -> Path:
    return native_model_root(settings.runtime)


def place(settings: WorkerSettings, *placed: HubFile) -> None:
    for file in placed:
        path = file.local_path(model_root(settings))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def place_profile(settings: WorkerSettings, profile: ModelProfile) -> None:
    place(settings, *profile.files)


def transcription_request(
    settings: WorkerSettings, model_id: str, **overrides: object
) -> TranscriptionRequest:
    media = settings.runtime.data_root / "media.wav"
    media.touch()
    fields: dict[str, object] = {
        "jobId": "job-1",
        "projectId": "project-1",
        "runId": "run-1",
        "modelId": model_id,
        "language": None,
        "mediaPath": str(media),
        "options": {},
    }
    fields.update(overrides)
    return TranscriptionRequest.model_validate(fields)


async def ignore_progress(fraction: float, message: str) -> None:
    return None
