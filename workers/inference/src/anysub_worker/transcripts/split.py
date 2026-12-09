"""Splits transcript segments into readable subtitle cues.

The break rules follow WhisperX's SubtitlesProcessor (BSD-2-Clause, Copyright (c) 2024,
Max Bain): break near the middle once a line grows too long, after a comma, or before
a conjunction, as long as both sides keep a minimum length.
"""

from __future__ import annotations

from .conjunctions import COMMAS, CONJUNCTIONS
from .line_length import (
    UNSPACED_LANGUAGES,
    TimedWord,
    clean_subtitle_text,
    enforce_max_line_length,
    sorted_timed_words,
)
from .segments import WhisperSegment, WhisperWord

MIN_SPLIT_LENGTH = 30
COMPLEX_SCRIPT_MAX_LINE_LENGTH = 30
COMPLEX_SCRIPT_MIN_SPLIT_LENGTH = 20
COMPLEX_SCRIPT_LANGUAGES = frozenset(
    {"th", "lo", "my", "km", "am", "ko", "ja", "zh", "ti", "ta", "te", "kn", "ml", "hi", "ne"}
    | {"mr", "ar", "fa", "ur", "ka"}
)
# A cue ends where the next one starts when the pause between them is this short.
GAP_TO_CLOSE_SECONDS = 0.8
SECONDS_PER_CHARACTER = 0.25


def split_subtitle_segments(
    segments: list[WhisperSegment], *, language: str, max_line_length: int
) -> list[WhisperSegment]:
    splitter = _PhraseSplitter(language, max_line_length)
    segments = _words_in_order(segments)
    output: list[WhisperSegment] = []
    for index, segment in enumerate(segments):
        next_start = _start_of(segments[index + 1]) if index + 1 < len(segments) else None
        for phrase in splitter.split(segment, next_start):
            output.extend(
                enforce_max_line_length(
                    phrase["start"],
                    max(phrase["start"], phrase["end"]),
                    clean_subtitle_text(phrase["text"], language),
                    sorted_timed_words(phrase.get("words") or []),
                    language=language,
                    max_line_length=max_line_length,
                )
            )
    return output


# Aligned chunks are padded, so the first word of one chunk can land inside the
# last word of the one before. A word never starts before the previous word ends.
def _words_in_order(segments: list[WhisperSegment]) -> list[WhisperSegment]:
    previous_end = 0.0
    ordered: list[WhisperSegment] = []
    for segment in segments:
        words: list[WhisperWord] = []
        for word in segment.get("words") or []:
            if "start" not in word or "end" not in word:
                words.append(word)
                continue
            start = max(word["start"], previous_end)
            previous_end = max(word["end"], start)
            in_order: WhisperWord = {"word": word["word"], "start": start, "end": previous_end}
            words.append(in_order)
        ordered.append({**segment, "words": words} if "words" in segment else segment)
    return ordered


# Where the cue made from a segment starts: at its first timed word, which the
# aligner can place apart from where the engine started the segment.
def _start_of(segment: WhisperSegment) -> float:
    return next(
        (word["start"] for word in segment.get("words") or [] if "start" in word),
        segment["start"],
    )


class _PhraseSplitter:
    def __init__(self, language: str, max_line_length: int) -> None:
        self._comma = COMMAS.get(language, ",")
        self._conjunctions = CONJUNCTIONS.get(language, frozenset())
        self._separator = "" if language in UNSPACED_LANGUAGES else " "
        if language in COMPLEX_SCRIPT_LANGUAGES:
            self._max_length = COMPLEX_SCRIPT_MAX_LINE_LENGTH
            self._min_split_length = COMPLEX_SCRIPT_MIN_SPLIT_LENGTH
        else:
            self._max_length = max_line_length
            self._min_split_length = MIN_SPLIT_LENGTH

    def split(self, segment: WhisperSegment, next_start: float | None) -> list[WhisperSegment]:
        words = [word.copy() for word in segment.get("words") or []]
        # Without one aligned word there is nothing to place the others by, so
        # the segment's own times are spread over its words instead.
        if not any("start" in word for word in words):
            return self._split_untimed(segment)
        timed = _with_estimated_times(words, segment["start"], segment["end"])
        tokens = [word["word"] for word in words]
        phrases: list[WhisperSegment] = []
        for first, last in self._phrase_ranges(tokens):
            following = timed[last + 1].start if last + 1 < len(timed) else next_start
            end = timed[last].end
            if following is not None and 0 <= following - end <= GAP_TO_CLOSE_SECONDS:
                end = following
            phrases.append(
                {
                    "start": timed[first].start,
                    "end": end,
                    "text": self._separator.join(tokens[first : last + 1]),
                    "words": words[first : last + 1],
                }
            )
        return phrases

    def _split_untimed(self, segment: WhisperSegment) -> list[WhisperSegment]:
        tokens = segment["text"].split()
        duration = segment["end"] - segment["start"]
        elapsed = segment["start"]
        phrases: list[WhisperSegment] = []
        for first, last in self._phrase_ranges(tokens):
            share = (last + 1 - first) / len(tokens) * duration
            text = self._separator.join(tokens[first : last + 1])
            phrases.append({"start": elapsed, "end": elapsed + share, "text": text})
            elapsed += share
        return phrases

    def _phrase_ranges(self, tokens: list[str]) -> list[tuple[int, int]]:
        """First and last token index of each phrase."""
        ranges: list[tuple[int, int]] = []
        first = 0
        for last in [*self._break_points(tokens), len(tokens) - 1]:
            if last >= first:
                ranges.append((first, last))
                first = last + 1
        return ranges

    def _break_points(self, tokens: list[str]) -> list[int]:
        """Indexes of the last token of every phrase but the final one."""
        spacing = len(self._separator)
        lengths = [len(token) + spacing for token in tokens]
        remaining = sum(lengths)
        line_length = 0
        last_break = 0
        breaks: list[int] = []
        for index, token in enumerate(tokens):
            line_length += lengths[index]
            remaining -= lengths[index]
            before = line_length - lengths[index]
            keeps_minimum = before >= self._min_split_length
            if line_length >= self._max_length:
                if keeps_minimum:
                    midpoint = _round_half_up((last_break + index) / 2)
                    breaks.append(midpoint)
                    last_break = midpoint + 1
                    line_length = sum(lengths[last_break : index + 1])
            elif keeps_minimum and remaining >= self._min_split_length:
                if token.endswith(self._comma):
                    breaks.append(index)
                    last_break = index + 1
                    line_length = 0
                elif token.lower() in self._conjunctions:
                    breaks.append(index - 1)
                    last_break = index
                    line_length = lengths[index]
        return breaks


def _with_estimated_times(
    words: list[WhisperWord], segment_start: float, segment_end: float
) -> list[TimedWord]:
    """Fills in missing word times from the neighbouring words, in place. At least one
    word must be timed. Estimates stay inside the segment, whose bounds whisper.cpp
    times well, so a trailing "?" never stretches a cue to the next speech."""
    for index, word in enumerate(words):
        if "start" in word and "end" in word:
            continue
        previous_end = words[index - 1].get("end") if index > 0 else None
        following_start = next(
            (later["start"] for later in words[index + 1 :] if "start" in later), None
        )
        if previous_end is not None:
            word["start"] = previous_end
            if following_start is not None:
                word["end"] = following_start
            else:
                spoken = len(word["word"]) * SECONDS_PER_CHARACTER
                word["end"] = max(previous_end, min(previous_end + spoken, segment_end))
        elif following_start is not None:
            spoken = len(word["word"]) * SECONDS_PER_CHARACTER
            word["start"] = max(segment_start, following_start - spoken)
            word["end"] = following_start
    return [TimedWord(word.get("start", 0.0), word.get("end", 0.0), word) for word in words]


def _round_half_up(value: float) -> int:
    whole = int(value)
    return whole + 1 if value - whole >= 0.5 else whole
