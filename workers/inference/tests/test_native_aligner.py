import json
import wave
from pathlib import Path

import pytest

from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.adapters.native.aligner import (
    AlignedUnit,
    _Chunk,
    _group_segments,
    _read_units,
    _write_chunk_audio,
    transfer_times,
)
from anysub_worker.transcripts.segments import WhisperSegment


def test_aligned_times_land_on_the_original_words_with_their_punctuation() -> None:
    segments: list[WhisperSegment] = [
        {"start": 0.0, "end": 2.0, "text": "Hello, world."},
        {"start": 2.0, "end": 3.0, "text": "Bye!"},
    ]
    units = [
        AlignedUnit("Hello", 0.1, 0.5),
        AlignedUnit("world", 0.6, 1.2),
        AlignedUnit("Bye", 2.1, 2.5),
    ]

    first, second = transfer_times(segments, units, "en")

    assert first.get("words") == [
        {"word": "Hello,", "start": 0.1, "end": 0.5},
        {"word": "world.", "start": 0.6, "end": 1.2},
    ]
    assert second.get("words") == [{"word": "Bye!", "start": 2.1, "end": 2.5}]
    assert first["start"] == 0.0


def test_words_the_aligner_skipped_stay_untimed() -> None:
    segments: list[WhisperSegment] = [{"start": 0.0, "end": 2.0, "text": "one - two"}]
    units = [AlignedUnit("one", 0.0, 0.4), AlignedUnit("two", 1.0, 1.4)]

    (segment,) = transfer_times(segments, units, "en")

    assert segment.get("words", [])[1] == {"word": "-"}


def test_unspaced_languages_align_character_by_character() -> None:
    segments: list[WhisperSegment] = [{"start": 0.0, "end": 1.0, "text": "你好。"}]
    units = [AlignedUnit("你好", 0.0, 0.4)]

    (segment,) = transfer_times(segments, units, "zh")

    assert segment.get("words") == [
        {"word": "你", "start": 0.0, "end": 0.2},
        {"word": "好", "start": 0.2, "end": 0.4},
        {"word": "。"},
    ]


def test_segments_group_into_chunks_of_at_most_25_seconds() -> None:
    segments: list[WhisperSegment] = [
        {"start": 0.0, "end": 10.0, "text": "a"},
        {"start": 10.0, "end": 24.0, "text": "b"},
        {"start": 24.0, "end": 30.0, "text": "c"},
        {"start": 31.0, "end": 70.0, "text": "d"},
    ]

    chunks = _group_segments(segments)

    assert [[segment["text"] for segment in chunk.segments] for chunk in chunks] == [
        ["a", "b"],
        ["c"],
        ["d"],
    ]
    assert [chunk.start for chunk in chunks] == [0.0, 23.7, 30.7]


def test_each_chunk_gets_its_own_stretch_of_the_audio(tmp_path: Path) -> None:
    source = tmp_path / "audio.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16_000)
        for second in range(3):
            audio.writeframes(second.to_bytes(2, "little") * 16_000)
    chunk = _Chunk(id="7", start=1.0, segments=[{"start": 1.0, "end": 2.9, "text": "late"}])

    (request,) = _write_chunk_audio([chunk], source, tmp_path, "English")

    with wave.open(request["audio"], "rb") as written:
        frames = written.readframes(written.getnframes())
    # From 1.0 s to the end of the file, which comes before 2.9 s plus the padding.
    assert len(frames) == 2 * 32_000
    assert frames[:2] == (1).to_bytes(2, "little")
    assert frames[-2:] == (2).to_bytes(2, "little")
    assert request["text"] == "late"


@pytest.mark.parametrize("entries", [[{"word": "hi"}], [["hi", 0, 1]], {"word": "hi"}])
def test_word_times_in_an_unexpected_shape_are_an_aligner_failure(
    tmp_path: Path, entries: object
) -> None:
    path = tmp_path / "words_1.json"
    path.write_text(json.dumps(entries))

    with pytest.raises(AdapterExecutionError, match="without readable word times"):
        _read_units(path, 0.0)


def test_a_chunk_without_words_has_no_word_times(tmp_path: Path) -> None:
    assert _read_units(tmp_path / "words_1.json", 0.0) == []
