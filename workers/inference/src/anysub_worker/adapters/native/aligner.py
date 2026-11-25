"""Word timing with the Qwen3 forced aligner, run through audio.cpp.

The aligner times the words inside each group of transcribed segments, and the
times are copied back onto the transcript's words, which keep the punctuation the
aligner drops.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.errors import describe_error
from anysub_worker.transcripts.line_length import UNSPACED_LANGUAGES
from anysub_worker.transcripts.segments import WhisperSegment, WhisperWord

from .audio import SAMPLE_RATE, AudioWindow, write_windows
from .tools import AUDIOCPP_PROGRAM, run_tool

MAX_CHUNK_SECONDS = 25.0
CHUNK_PADDING_SECONDS = 0.3
ALIGNER_LANGUAGES = {
    "zh": "Chinese",
    "en": "English",
    "yue": "Cantonese",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "pt": "Portuguese",
    "ru": "Russian",
    "es": "Spanish",
}
NOT_A_LETTER = re.compile(r"[\W_]+")
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AlignedUnit:
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class _Chunk:
    id: str
    start: float
    segments: list[WhisperSegment]


def supports_language(language: str) -> bool:
    return language in ALIGNER_LANGUAGES


async def align_or_explain(
    segments: list[WhisperSegment],
    *,
    audio: Path,
    language: str,
    model: Path,
    backend: str,
    threads: int,
    work_directory: Path,
) -> tuple[list[WhisperSegment], str | None]:
    """Returns the aligned segments, or the segments as they were and why alignment
    did not happen. A failed alignment keeps the transcript."""
    if not supports_language(language):
        return segments, f"Word timing is not available for the language code {language}."
    work_directory.mkdir()
    try:
        aligned = await align_segments(
            segments,
            audio=audio,
            language=language,
            model=model,
            backend=backend,
            threads=threads,
            work_directory=work_directory,
        )
    except AdapterExecutionError as error:
        fallback = describe_error(error)
        LOGGER.warning(
            "Forced alignment failed for %s, keeping the segments: %s", language, fallback
        )
        return segments, fallback
    return aligned, None


async def align_segments(
    segments: list[WhisperSegment],
    *,
    audio: Path,
    language: str,
    model: Path,
    backend: str,
    threads: int,
    work_directory: Path,
) -> list[WhisperSegment]:
    chunks = _group_segments(segments)
    requests = _write_chunk_audio(chunks, audio, work_directory, ALIGNER_LANGUAGES[language])
    (work_directory / "requests.json").write_text(json.dumps({"requests": requests}))
    await run_tool(
        [
            AUDIOCPP_PROGRAM,
            "--task", "align",
            "--family", "qwen3_forced_aligner",
            "--model", str(model),
            "--backend", backend,
            "--threads", str(threads),
            "--request-sequence", "requests.json",
            "--words-out", "words.json",
        ],
        cwd=work_directory,
    )  # fmt: skip
    aligned: list[WhisperSegment] = []
    for chunk in chunks:
        units = _read_units(work_directory / f"words_{chunk.id}.json", chunk.start)
        aligned.extend(transfer_times(chunk.segments, units, language))
    return aligned


def transfer_times(
    segments: list[WhisperSegment], units: list[AlignedUnit], language: str
) -> list[WhisperSegment]:
    """Gives each segment its words, timed from the aligner where the text matches.

    Words the aligner did not match, such as lone punctuation, stay untimed for the
    subtitle splitter to estimate.
    """
    unspaced = language in UNSPACED_LANGUAGES
    if unspaced:
        units = [character for unit in units for character in _split_characters(unit)]
    words_by_segment = [_segment_words(segment["text"], unspaced) for segment in segments]
    words = [word for segment_words in words_by_segment for word in segment_words]
    matcher = SequenceMatcher(
        None,
        [_comparable(word["word"]) for word in words],
        [_comparable(unit.text) for unit in units],
        autojunk=False,
    )
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            word = words[block.a + offset]
            if not _comparable(word["word"]):
                continue
            unit = units[block.b + offset]
            word["start"] = unit.start
            word["end"] = unit.end
    return [
        {**segment, "words": segment_words}
        for segment, segment_words in zip(segments, words_by_segment, strict=True)
    ]


def _group_segments(segments: list[WhisperSegment]) -> list[_Chunk]:
    groups: list[list[WhisperSegment]] = []
    for segment in segments:
        if groups and segment["end"] - groups[-1][0]["start"] <= MAX_CHUNK_SECONDS:
            groups[-1].append(segment)
        else:
            groups.append([segment])
    return [
        _Chunk(f"{index:05d}", max(0.0, group[0]["start"] - CHUNK_PADDING_SECONDS), group)
        for index, group in enumerate(groups)
    ]


def _write_chunk_audio(
    chunks: list[_Chunk], audio: Path, work_directory: Path, language_name: str
) -> list[dict[str, str]]:
    windows = [
        AudioWindow(chunk.id, chunk.start, chunk.segments[-1]["end"] + CHUNK_PADDING_SECONDS)
        for chunk in chunks
    ]
    paths = write_windows(audio, windows, work_directory)
    return [
        {
            "id": chunk.id,
            "audio": str(paths[chunk.id]),
            "text": " ".join(segment["text"] for segment in chunk.segments),
            "language": language_name,
        }
        for chunk in chunks
    ]


def _read_units(path: Path, offset: float) -> list[AlignedUnit]:
    """The aligner writes no word file for a chunk whose text holds no words, such
    as a lone music note."""
    if not path.exists():
        return []
    try:
        return [
            AlignedUnit(
                text=str(entry["word"]),
                start=offset + entry["start_sample"] / SAMPLE_RATE,
                end=offset + entry["end_sample"] / SAMPLE_RATE,
            )
            for entry in json.loads(path.read_text(encoding="utf-8"))
        ]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise AdapterExecutionError(
            f"The aligner finished without readable word times: {error!r}", retryable=False
        ) from error


def _segment_words(text: str, unspaced: bool) -> list[WhisperWord]:
    tokens = (
        [character for character in text if not character.isspace()] if unspaced else text.split()
    )
    return [{"word": token} for token in tokens]


def _split_characters(unit: AlignedUnit) -> list[AlignedUnit]:
    characters = [character for character in unit.text if not character.isspace()]
    if not characters:
        return []
    step = (unit.end - unit.start) / len(characters)
    return [
        AlignedUnit(character, unit.start + index * step, unit.start + (index + 1) * step)
        for index, character in enumerate(characters)
    ]


def _comparable(text: str) -> str:
    return NOT_A_LETTER.sub("", text.casefold())
