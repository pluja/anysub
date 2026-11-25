from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anysub_worker.adapter import AdapterExecutionError, ProgressReporter
from anysub_worker.adapters.native.tools import WHISPER_PROGRAM, run_tool
from anysub_worker.transcripts.segments import WhisperSegment

PROGRESS_LINE = re.compile(r"progress\s*=\s*(\d+)%")
# Silero's defaults cut quiet phrase endings in the benchmark, which loses words
# in languages such as Spanish. These keep more of the speech around each pause.
VAD_ARGUMENTS = ("-vt", "0.35", "-vsd", "500", "-vp", "200")


@dataclass(frozen=True)
class WhisperRun:
    model: Path
    # None for audio that is already speech, such as a piece voice detection cut.
    vad_model: Path | None
    audio: Path
    language: str | None
    prompt: str | None
    threads: int
    use_gpu: bool


@dataclass(frozen=True)
class WhisperResult:
    language: str
    segments: list[WhisperSegment]


async def transcribe_file(
    run: WhisperRun, work_directory: Path, report_progress: ProgressReporter
) -> WhisperResult:
    output_stem = work_directory / "whisper"
    arguments = [
        WHISPER_PROGRAM,
        "-m", str(run.model),
        "-f", str(run.audio),
        "-l", run.language or "auto",
        "-t", str(run.threads),
        "-oj", "-of", str(output_stem),
        # Not -np: it also silences ggml, whose log names an out-of-memory failure.
        "-pp",
    ]  # fmt: skip
    if run.vad_model is not None:
        arguments += ["--vad", "-vm", str(run.vad_model), *VAD_ARGUMENTS]
    if run.prompt:
        arguments += ["--prompt", run.prompt]
    if not run.use_gpu:
        arguments.append("-ng")

    async def report_line(line: str) -> None:
        match = PROGRESS_LINE.search(line)
        if match:
            await report_progress(int(match.group(1)) / 100, "Transcribing speech")

    await run_tool(arguments, cwd=work_directory, on_line=report_line)
    return parse_whisper_output(output_stem.with_suffix(".json"), run.language)


def parse_whisper_output(path: Path, requested_language: str | None) -> WhisperResult:
    # whisper.cpp escapes only quotes and backslashes, so a segment can hold a raw
    # tab or newline, and a cut at a segment edge can split a UTF-8 character.
    try:
        document = json.loads(path.read_text(encoding="utf-8", errors="replace"), strict=False)
        segments = [
            _segment(entry)
            for entry in document.get("transcription") or []
            if str(entry.get("text") or "").strip()
        ]
        detected = (document.get("result") or {}).get("language")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise AdapterExecutionError(
            f"whisper.cpp finished without a readable transcript: {error!r}", retryable=False
        ) from error
    return WhisperResult(language=str(detected or requested_language or "und"), segments=segments)


def _segment(entry: dict[str, Any]) -> WhisperSegment:
    offsets = entry["offsets"]
    return {
        "start": offsets["from"] / 1000,
        "end": offsets["to"] / 1000,
        "text": " ".join(str(entry["text"]).split()),
    }
