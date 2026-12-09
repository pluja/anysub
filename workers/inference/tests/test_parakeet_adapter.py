import pytest
from native_fakes import (
    FakeNativeTools,
    ignore_progress,
    model_root,
    place,
    place_profile,
    transcription_request,
)

from anysub_worker import devices
from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.adapters.native.audio import AudioWindow
from anysub_worker.adapters.native.files import ALIGNER_MODEL, find_profile
from anysub_worker.adapters.parakeet.adapter import ParakeetAdapter, keep_model_times
from anysub_worker.adapters.parakeet.profiles import (
    LANGUAGE_MODEL,
    MODEL_PROFILES,
    PARAKEET_LANGUAGES,
    PARAKEET_WEIGHTS,
)
from anysub_worker.adapters.parakeet.transcriber import lost_its_way, sentence_segments
from anysub_worker.adapters.whispercpp.adapter import WhisperCppAdapter
from anysub_worker.adapters.whispercpp.profiles import MODEL_PROFILES as WHISPER_PROFILES
from anysub_worker.config import WorkerSettings
from anysub_worker.models import TranscriptArtifact, TranscriptionRequest, WorkerGpu
from anysub_worker.transcripts.segments import WhisperSegment, WhisperWord

MODEL_ID = "v3"
(PROFILE,) = MODEL_PROFILES


def request(settings: WorkerSettings, **overrides: object) -> TranscriptionRequest:
    return transcription_request(settings, MODEL_ID, **overrides)


async def transcribe(settings: WorkerSettings, **overrides: object) -> TranscriptArtifact:
    place_profile(settings, PROFILE)
    return await ParakeetAdapter(settings.runtime).transcribe(
        request(settings, **overrides), ignore_progress
    )


def word_times(artifact: TranscriptArtifact) -> list[list[tuple[int | None, int | None]]]:
    return [[(word.start_us, word.end_us) for word in cue.words] for cue in artifact.cues]


def test_the_manifest_offers_one_model_for_its_languages(settings: WorkerSettings) -> None:
    manifest = ParakeetAdapter(settings.runtime).manifest

    assert manifest.id == "parakeet"
    (model,) = manifest.models
    assert model.id == MODEL_ID
    assert model.languages == PARAKEET_LANGUAGES
    assert len(model.languages) == 25
    assert model.downloaded is False
    assert model.download_size_bytes == (
        PARAKEET_WEIGHTS.download_size_bytes
        + LANGUAGE_MODEL.download_size_bytes
        + ALIGNER_MODEL.download_size_bytes
    )
    # Parakeet cannot take a prompt, so the form leaves it out.
    assert set(model.options_schema["properties"]) == {"alignment", "maxLineLength"}


def test_the_download_size_leaves_out_files_whisper_already_brought(
    settings: WorkerSettings,
) -> None:
    place(settings, ALIGNER_MODEL, LANGUAGE_MODEL)

    (model,) = ParakeetAdapter(settings.runtime).manifest.models

    assert model.download_size_bytes == PARAKEET_WEIGHTS.download_size_bytes

    place(settings, PARAKEET_WEIGHTS)
    (model,) = ParakeetAdapter(settings.runtime).manifest.models
    assert model.download_size_bytes == PROFILE.download_size_bytes


async def test_a_chosen_language_skips_detection_and_aligns_the_words(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    artifact = await transcribe(settings, language="en")

    assert artifact.language == "en"
    assert [cue.text for cue in artifact.cues] == ["Hello, world.", "Good to see you."]
    assert not any("-dl" in call for call in tools.calls)
    assert tools.ran("audiocpp_cli", "align")
    assert artifact.metadata["alignment"] is True
    # The fake aligner spaces words half a second apart from the start of its one
    # chunk, so its times replace Parakeet's 2.5 s start of "Good".
    assert word_times(artifact)[1][0] == (1_000_000, 1_400_000)


async def test_detection_listens_to_the_longest_of_the_first_windows(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.detected_language = "es"
    tools.speech_windows = [(0.0, 1.0), (1.5, 4.0), (4.2, 5.0)]
    tools.parakeet_text = ["Hola.", "Buenos días a todos.", "Adiós."]

    artifact = await transcribe(settings)

    detection = next(call for call in tools.calls if "-dl" in call)
    assert detection[detection.index("-m") + 1] == str(
        LANGUAGE_MODEL.local_path(model_root(settings))
    )
    assert detection[detection.index("-f") + 1].endswith("window_00001.wav")
    assert artifact.language == "es"


async def test_a_detected_language_parakeet_lacks_stops_the_job(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.detected_language = "ja"

    with pytest.raises(AdapterExecutionError) as caught:
        await transcribe(settings)

    assert "seems to be in Japanese" in str(caught.value)
    assert "Whisper model" in str(caught.value)
    assert caught.value.retryable is False
    assert not tools.ran("audiocpp_cli", "asr")


async def test_a_chosen_language_parakeet_lacks_fails_before_any_work(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    with pytest.raises(AdapterExecutionError, match="Parakeet doesn't know Japanese"):
        await transcribe(settings, language="ja")

    assert tools.calls == []


async def test_without_alignment_the_words_keep_parakeets_times(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    artifact = await transcribe(settings, language="en", options={"alignment": False})

    assert not tools.ran("audiocpp_cli", "align")
    assert artifact.metadata["alignment"] is False
    # Each window's words count from where the window starts in the recording.
    assert word_times(artifact) == [
        [(0, 400_000), (500_000, 900_000)],
        [(2_500_000, 2_900_000), (3_000_000, 3_400_000), (3_500_000, 3_900_000),
         (4_000_000, 4_400_000)],
    ]  # fmt: skip


async def test_a_language_the_aligner_lacks_keeps_parakeets_times(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.parakeet_text = ["Hallo, wereld.", "Fijn je te zien."]

    artifact = await transcribe(settings, language="nl")

    assert not tools.ran("audiocpp_cli", "align")
    assert artifact.metadata["alignment"] is False
    assert "alignmentFallback" not in artifact.metadata
    assert all(word.start_us is not None for cue in artifact.cues for word in cue.words)


async def test_an_aligner_failure_keeps_parakeets_times(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.aligner_failure = "ggml_vulkan: ErrorOutOfDeviceMemory"

    artifact = await transcribe(settings, language="en")

    assert artifact.metadata["alignment"] is False
    assert "ran out of memory" in str(artifact.metadata["alignmentFallback"])
    assert word_times(artifact)[0] == [(0, 400_000), (500_000, 900_000)]


async def test_a_window_without_speech_adds_no_cue(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.parakeet_text = ["", "Good to see you."]

    artifact = await transcribe(settings, language="en")

    assert [cue.text for cue in artifact.cues] == ["Good to see you."]


async def test_a_recording_without_speech_is_an_empty_transcript_in_no_language(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.speech_windows = []

    artifact = await transcribe(settings)

    assert artifact.cues == ()
    assert artifact.language == "und"
    assert not any("-dl" in call for call in tools.calls)


async def test_a_recording_without_speech_in_a_chosen_language_has_no_cues(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.speech_windows = []

    artifact = await transcribe(settings, language="de")

    assert artifact.cues == ()
    assert not tools.ran("audiocpp_cli", "asr")


async def test_audio_without_samples_is_an_empty_transcript(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.audio_seconds = 0

    artifact = await transcribe(settings)

    assert artifact.cues == ()
    assert not tools.ran("audiocpp_cli")


async def test_each_finished_window_moves_the_progress(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    place_profile(settings, PROFILE)
    reports: list[tuple[float, str]] = []

    async def record(fraction: float, message: str) -> None:
        reports.append((fraction, message))

    await ParakeetAdapter(settings.runtime).transcribe(request(settings, language="en"), record)

    speech = [fraction for fraction, message in reports if message == "Transcribing speech"]
    assert speech == pytest.approx([0.2, 0.46, 0.72])


async def test_a_gpu_runs_parakeet_and_detection_but_not_voice_detection(
    settings: WorkerSettings, tools: FakeNativeTools, monkeypatch: pytest.MonkeyPatch
) -> None:
    radeon = WorkerGpu(name="AMD Radeon Graphics", backend="vulkan", totalMemoryBytes=2**34)
    monkeypatch.setattr(devices, "detected_gpus", lambda: (radeon,))

    await transcribe(settings)

    parakeet = tools.program_arguments("audiocpp_cli", "asr")
    voice = tools.program_arguments("audiocpp_cli", "vad")
    detection = next(call for call in tools.calls if "-dl" in call)
    assert parakeet[parakeet.index("--backend") + 1] == "vulkan"
    assert voice[voice.index("--backend") + 1] == "cpu"
    assert "-ng" not in detection


async def test_missing_files_download_before_transcribing(
    settings: WorkerSettings, tools: FakeNativeTools, downloads: list[str]
) -> None:
    place(settings, ALIGNER_MODEL)

    await ParakeetAdapter(settings.runtime).transcribe(
        request(settings, language="en"), ignore_progress
    )

    assert downloads == [LANGUAGE_MODEL.path, PARAKEET_WEIGHTS.path]


async def test_deleting_parakeet_keeps_the_aligner_whisper_shares(
    settings: WorkerSettings,
) -> None:
    place_profile(settings, PROFILE)

    await ParakeetAdapter(settings.runtime).delete_model(MODEL_ID)

    root = model_root(settings)
    assert not PARAKEET_WEIGHTS.is_downloaded(root)
    assert LANGUAGE_MODEL.is_downloaded(root)
    assert ALIGNER_MODEL.is_downloaded(root)


def test_sentences_and_long_pauses_end_segments() -> None:
    words: list[WhisperWord] = [
        {"word": "Hello", "start": 0.0, "end": 0.4},
        {"word": "there.", "start": 0.4, "end": 0.8},
        {"word": "How", "start": 0.8, "end": 1.0},
        {"word": "are", "start": 1.0, "end": 1.2},
        {"word": "you", "start": 2.5, "end": 2.8},
        {"word": "doing?»", "start": 2.8, "end": 3.2},
    ]

    segments = sentence_segments(words)

    assert [(segment["text"], segment["start"], segment["end"]) for segment in segments] == [
        ("Hello there.", 0.0, 0.8),
        ("How are", 0.8, 1.2),
        ("you doing?»", 2.5, 3.2),
    ]


def test_words_the_aligner_skipped_take_parakeets_times() -> None:
    transcribed: list[WhisperSegment] = [
        {
            "start": 0.0,
            "end": 1.0,
            "text": "In 1999 then",
            "words": [
                {"word": "In", "start": 0.0, "end": 0.2},
                {"word": "1999", "start": 0.2, "end": 0.7},
                {"word": "then", "start": 0.7, "end": 1.0},
            ],
        }
    ]
    aligned: list[WhisperSegment] = [
        {
            **transcribed[0],
            "words": [
                {"word": "In", "start": 0.05, "end": 0.15},
                {"word": "1999"},
                {"word": "then", "start": 0.75, "end": 0.95},
            ],
        }
    ]

    (merged,) = keep_model_times(aligned, transcribed)

    assert merged.get("words") == [
        {"word": "In", "start": 0.05, "end": 0.15},
        {"word": "1999", "start": 0.2, "end": 0.7},
        {"word": "then", "start": 0.75, "end": 0.95},
    ]


async def test_deleting_whisper_base_leaves_parakeets_language_detection(
    settings: WorkerSettings,
) -> None:
    place_profile(settings, PROFILE)
    place_profile(settings, find_profile(WHISPER_PROFILES, "base"))

    await WhisperCppAdapter(settings.runtime).delete_model("base")

    assert PROFILE.is_downloaded(model_root(settings))


def test_a_segment_the_aligner_split_differently_keeps_the_aligners_words() -> None:
    transcribed: list[WhisperSegment] = [
        {
            "start": 0.0,
            "end": 1.0,
            "text": "New York",
            "words": [{"word": "New York", "start": 0.0, "end": 1.0}],
        }
    ]
    aligned: list[WhisperSegment] = [
        {**transcribed[0], "words": [{"word": "New", "start": 0.1, "end": 0.4}, {"word": "York"}]}
    ]

    (merged,) = keep_model_times(aligned, transcribed)

    assert merged.get("words") == [{"word": "New", "start": 0.1, "end": 0.4}, {"word": "York"}]


async def test_a_long_window_parakeet_lost_its_way_in_is_redone_with_whisper(
    settings: WorkerSettings, tools: FakeNativeTools
) -> None:
    tools.speech_windows = [(0.0, 2.0), (2.5, 12.0)]
    tools.parakeet_text = ["Hello, world.", ""]

    artifact = await transcribe(settings, language="en", options={"alignment": False})

    whisper = next(call for call in tools.calls if call[0] == "whisper-cli")
    assert whisper[whisper.index("-m") + 1] == str(LANGUAGE_MODEL.local_path(model_root(settings)))
    assert whisper[whisper.index("-l") + 1] == "en"
    assert "--vad" not in whisper
    # Whisper's segments count from where the window starts in the recording.
    assert [(cue.start_us, cue.text) for cue in artifact.cues] == [
        (0, "Hello, world."),
        (2_500_000, "Hello, world."),
        (5_000_000, "Good to see you."),
    ]
    assert artifact.metadata["whisperWindows"] == 1


@pytest.mark.parametrize(
    ("seconds", "words", "lost"),
    [(24.0, 0, True), (24.0, 30, True), (24.0, 40, False), (6.0, 0, False)],
)
def test_parakeet_is_lost_when_a_long_window_holds_too_few_words(
    seconds: float, words: int, lost: bool
) -> None:
    window = AudioWindow("00000", 10.0, 10.0 + seconds)
    heard: list[WhisperWord] = [{"word": "word"} for _ in range(words)]

    assert lost_its_way(window, heard) is lost
