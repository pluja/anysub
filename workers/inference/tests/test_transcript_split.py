from anysub_worker.transcripts.segments import WhisperSegment, WhisperWord
from anysub_worker.transcripts.split import split_subtitle_segments


def timed_words(text: str, *, start: float = 0.0, step: float = 0.5) -> list[WhisperWord]:
    return [
        {"word": token, "start": start + index * step, "end": start + index * step + 0.4}
        for index, token in enumerate(text.split())
    ]


def segment_of(words: list[WhisperWord]) -> WhisperSegment:
    return {
        "start": words[0].get("start", 0.0),
        "end": words[-1].get("end", 0.0),
        "text": " ".join(word["word"] for word in words),
        "words": words,
    }


def texts(segments: list[WhisperSegment]) -> list[str]:
    return [segment["text"] for segment in segments]


def test_a_long_line_breaks_after_a_comma() -> None:
    words = timed_words("When the morning train finally arrived, everyone on the platform cheered")
    result = split_subtitle_segments([segment_of(words)], language="en", max_line_length=42)

    assert texts(result) == [
        "When the morning train finally arrived,",
        "everyone on the platform cheered",
    ]


def test_a_long_line_breaks_before_a_conjunction() -> None:
    words = timed_words(
        "We walked along the quiet river for many hours because the boats kept drifting past"
    )
    result = split_subtitle_segments([segment_of(words)], language="en", max_line_length=80)

    assert texts(result) == [
        "We walked along the quiet river",
        "for many hours because the boats kept drifting past",
    ]


def test_a_line_without_commas_or_conjunctions_breaks_near_its_middle() -> None:
    words = timed_words(
        "Several enormous purple elephants wandered slowly across dusty roads today"
    )
    result = split_subtitle_segments([segment_of(words)], language="en", max_line_length=42)

    assert texts(result) == [
        "Several enormous purple",
        "elephants wandered slowly across",
        "dusty roads today",
    ]


def test_each_cue_keeps_its_own_words_and_times() -> None:
    words = timed_words("When the morning train finally arrived, everyone on the platform cheered")
    first, second = split_subtitle_segments([segment_of(words)], language="en", max_line_length=42)

    assert first.get("words", [])[-1]["word"] == "arrived,"
    assert second.get("words", [])[0]["word"] == "everyone"
    # A short pause closes the gap, so the first cue runs until the next word.
    assert first["end"] == second["start"] == 3.0


def test_untimed_words_get_times_from_their_neighbours() -> None:
    words: list[WhisperWord] = [
        {"word": "one", "start": 0.0, "end": 0.4},
        {"word": "-"},
        {"word": "two", "start": 1.0, "end": 1.4},
    ]
    (cue,) = split_subtitle_segments([segment_of(words)], language="en", max_line_length=42)

    assert cue.get("words", [])[1] == {"word": "-", "start": 0.4, "end": 1.0}


def test_a_segment_without_words_splits_its_time_by_word_count() -> None:
    segment: WhisperSegment = {
        "start": 0.0,
        "end": 10.0,
        "text": "Several enormous purple elephants wandered slowly across dusty roads today",
    }
    result = split_subtitle_segments([segment], language="en", max_line_length=42)

    assert [(cue["start"], cue["end"]) for cue in result] == [(0.0, 3.0), (3.0, 7.0), (7.0, 10.0)]
    assert all("words" not in cue for cue in result)


def test_unspaced_languages_join_words_without_spaces() -> None:
    words: list[WhisperWord] = [
        {"word": character, "start": index * 0.2, "end": index * 0.2 + 0.2}
        for index, character in enumerate("今天天气很好")
    ]
    (cue,) = split_subtitle_segments([segment_of(words)], language="zh", max_line_length=42)

    assert cue["text"] == "今天天气很好"


def test_a_segment_without_aligned_words_keeps_its_own_times() -> None:
    segment: WhisperSegment = {
        "start": 50.0,
        "end": 53.0,
        "text": "♪ ♪",
        "words": [{"word": "♪"}, {"word": "♪"}],
    }
    (cue,) = split_subtitle_segments([segment], language="en", max_line_length=42)

    assert (cue["start"], cue["end"]) == (50.0, 53.0)


def test_untimed_words_before_the_first_aligned_word_stay_inside_their_segment() -> None:
    segment: WhisperSegment = {
        "start": 10.0,
        "end": 12.0,
        "text": "uh well hello",
        "words": [{"word": "uh"}, {"word": "well"}, {"word": "hello", "start": 10.2, "end": 11.0}],
    }
    (cue,) = split_subtitle_segments([segment], language="en", max_line_length=42)

    assert cue["start"] == 10.0
    assert [word.get("start") for word in cue.get("words", [])] == [10.0, 10.2, 10.2]


def test_a_trailing_mark_the_aligner_skipped_does_not_stretch_the_cue() -> None:
    segment: WhisperSegment = {
        "start": 0.0,
        "end": 1.4,
        "text": "Comment ça va ?",
        "words": [
            {"word": "Comment", "start": 0.0, "end": 0.5},
            {"word": "ça", "start": 0.6, "end": 0.8},
            {"word": "va", "start": 0.9, "end": 1.2},
            {"word": "?"},
        ],
    }
    later: WhisperSegment = {"start": 30.0, "end": 31.0, "text": "Bien."}
    first, _ = split_subtitle_segments([segment, later], language="fr", max_line_length=42)

    assert first["end"] == 1.4


def test_a_cue_never_runs_into_the_next_one() -> None:
    first: WhisperSegment = {
        "start": 0.0,
        "end": 3.0,
        "text": "part of it.",
        "words": timed_words("part of it.", start=1.9),
    }
    # The engine starts this segment later than the aligner places its first word.
    second: WhisperSegment = {
        "start": 3.5,
        "end": 4.0,
        "text": "Um you know",
        "words": timed_words("Um you know", start=3.3),
    }

    cues = split_subtitle_segments([first, second], language="en", max_line_length=42)

    assert [(cue["start"], cue["end"]) for cue in cues] == [(1.9, 3.3), (3.3, 4.7)]


def test_words_never_start_before_the_previous_word_ends() -> None:
    first: WhisperSegment = {
        "start": 40.0,
        "end": 41.8,
        "text": "in the way.",
        "words": [
            {"word": "in", "start": 41.2, "end": 41.28},
            {"word": "the", "start": 41.28, "end": 41.36},
            {"word": "way.", "start": 41.36, "end": 41.76},
        ],
    }
    # Aligned in the next padded chunk, which reaches back into the first one.
    second: WhisperSegment = {
        "start": 41.6,
        "end": 42.4,
        "text": "And so",
        "words": [
            {"word": "And", "start": 41.63, "end": 41.95},
            {"word": "so", "start": 41.95, "end": 42.35},
        ],
    }

    cues = split_subtitle_segments([first, second], language="en", max_line_length=42)

    assert [(cue["start"], cue["end"]) for cue in cues] == [(41.2, 41.76), (41.76, 42.35)]
    assert cues[1].get("words", [])[0] == {"word": "And", "start": 41.76, "end": 41.95}
