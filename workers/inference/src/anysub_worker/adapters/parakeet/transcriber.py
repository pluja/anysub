"""Parakeet transcription through audio.cpp.

Silero cuts the audio into pieces that end at pauses, and Parakeet transcribes them
in one session, one request per piece, so each finished piece moves the progress.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from anysub_worker.adapter import AdapterExecutionError, ProgressReporter
from anysub_worker.adapters.native.audio import SAMPLE_RATE, AudioWindow
from anysub_worker.adapters.native.tools import AUDIOCPP_PROGRAM, WHISPER_PROGRAM, run_tool
from anysub_worker.transcripts.segments import WhisperSegment, WhisperWord

# Parakeet's full-context mode handles up to 30 seconds well; longer pieces need
# its windowed mode, which is many times slower.
MAX_WINDOW_SECONDS = 25
# A pause this long ends a segment even without punctuation.
SEGMENT_PAUSE_SECONDS = 1.0
# Short windows can hold a single word between pauses, so only longer ones are
# checked for words Parakeet lost.
MIN_CHECKED_SECONDS = 8.0
MIN_WORDS_PER_SECOND = 1.5
SENTENCE_END = re.compile(r"[.!?\u2026]+[\"'\u00bb\u201d\u2019)\]]*$")
FINISHED_REQUEST = re.compile(r"^request_index=(\d+)$")
DETECTED_LANGUAGE = re.compile(r"auto-detected language: ([a-z]+)")


async def plan_windows(
    audio: Path, *, voice_model: Path, threads: int, work_directory: Path
) -> list[AudioWindow]:
    """Returns the stretches of the audio that hold speech, each short enough for
    Parakeet. Silero is small enough that the CPU runs it fastest."""
    await run_tool(
        [
            AUDIOCPP_PROGRAM,
            "--task", "vad",
            "--family", "silero_vad",
            "--model", str(voice_model),
            "--backend", "cpu",
            "--threads", str(threads),
            "--audio", str(audio),
            "--vad-chunks-out", "windows.json",
            "--vad-chunk-max-seconds", str(MAX_WINDOW_SECONDS),
        ],
        cwd=work_directory,
    )  # fmt: skip
    try:
        entries = json.loads((work_directory / "windows.json").read_text(encoding="utf-8"))
        return [
            AudioWindow(
                f"{index:05d}",
                entry["start_sample"] / SAMPLE_RATE,
                entry["end_sample"] / SAMPLE_RATE,
            )
            for index, entry in enumerate(entries)
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AdapterExecutionError(
            f"Voice detection finished without readable speech windows: {error!r}",
            retryable=False,
        ) from error


async def detect_language(
    audio: Path, *, model: Path, threads: int, use_gpu: bool, work_directory: Path
) -> str:
    lines: list[str] = []

    async def collect(line: str) -> None:
        lines.append(line)

    arguments = [
        WHISPER_PROGRAM, "-m", str(model), "-f", str(audio), "-l", "auto", "-dl",
        "-t", str(threads),
    ]  # fmt: skip
    if not use_gpu:
        arguments.append("-ng")
    await run_tool(arguments, cwd=work_directory, on_line=collect)
    match = next((found for line in lines if (found := DETECTED_LANGUAGE.search(line))), None)
    if match is None:
        raise AdapterExecutionError(
            "Whisper could not tell the spoken language. Choose it, then try again.",
            retryable=False,
        )
    return match.group(1)


async def transcribe_windows(
    windows: Sequence[AudioWindow],
    files: dict[str, Path],
    *,
    model: Path,
    backend: str,
    threads: int,
    work_directory: Path,
    report_progress: ProgressReporter,
) -> dict[str, list[WhisperWord]]:
    """Returns the timed words Parakeet heard in each window, by window ID."""
    requests = [{"id": window.id, "audio": str(files[window.id])} for window in windows]
    (work_directory / "requests.json").write_text(json.dumps({"requests": requests}))

    async def report_line(line: str) -> None:
        finished = FINISHED_REQUEST.match(line)
        if finished:
            done = int(finished.group(1)) + 1
            await report_progress(done / len(windows), "Transcribing speech")

    await run_tool(
        [
            AUDIOCPP_PROGRAM,
            "--task", "asr",
            "--family", "parakeet_tdt",
            "--model", str(model),
            "--backend", backend,
            "--threads", str(threads),
            "--request-sequence", "requests.json",
            "--words-out", "words.json",
            "--text-out", "text.txt",
        ],
        cwd=work_directory,
        on_line=report_line,
    )  # fmt: skip
    return {window.id: _read_words(work_directory, window) for window in windows}


def lost_its_way(window: AudioWindow, words: list[WhisperWord]) -> bool:
    """Whether Parakeet wrote far too little for the speech in a window. On speech
    it can't follow, such as old legal Spanish, it writes nothing or a few English
    words, while it writes two or more words a second on speech it follows."""
    seconds = window.end - window.start
    return seconds >= MIN_CHECKED_SECONDS and len(words) / seconds < MIN_WORDS_PER_SECOND


def sentence_segments(words: list[WhisperWord]) -> list[WhisperSegment]:
    """Groups timed words into segments that end with a sentence or a long pause."""
    groups: list[list[WhisperWord]] = []
    for word in words:
        if not groups or _ends_segment(groups[-1][-1], word):
            groups.append([])
        groups[-1].append(word)
    return [
        {
            "start": group[0].get("start", 0.0),
            "end": group[-1].get("end", 0.0),
            "text": " ".join(word["word"] for word in group),
            "words": group,
        }
        for group in groups
    ]


def _ends_segment(previous: WhisperWord, word: WhisperWord) -> bool:
    if SENTENCE_END.search(previous["word"]):
        return True
    return word.get("start", 0.0) - previous.get("end", 0.0) >= SEGMENT_PAUSE_SECONDS


def _read_words(work_directory: Path, window: AudioWindow) -> list[WhisperWord]:
    """Reads a piece's timed words. Parakeet writes no word file for a piece it
    heard nothing in, only an empty text file."""
    words_path = work_directory / f"words_{window.id}.json"
    text_path = work_directory / f"text_{window.id}.txt"
    try:
        if not words_path.exists() and not text_path.read_text(encoding="utf-8").strip():
            return []
        entries: list[dict[str, Any]] = json.loads(words_path.read_text(encoding="utf-8"))
        return [
            {
                "word": str(entry["word"]),
                "start": window.start + entry["start_sample"] / SAMPLE_RATE,
                "end": window.start + entry["end_sample"] / SAMPLE_RATE,
            }
            for entry in entries
            if str(entry["word"]).strip()
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AdapterExecutionError(
            f"Parakeet finished without readable words: {error!r}", retryable=False
        ) from error
