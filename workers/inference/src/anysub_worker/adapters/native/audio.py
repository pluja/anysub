from __future__ import annotations

import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from anysub_worker.adapter import AdapterExecutionError, require_audio_track
from anysub_worker.media.probe import normalize_probe, probe_source
from anysub_worker.media.process import run_media_tool, scaled_timeout_seconds
from anysub_worker.media.tracks import audio_track_map
from anysub_worker.timing import MICROSECONDS_PER_SECOND

SAMPLE_RATE = 16_000
BYTES_PER_SAMPLE = 2
DECODE_SECONDS_PER_MEDIA_SECOND = 0.25
DECODE_TIMEOUT_FLOOR_SECONDS = 120


@dataclass(frozen=True)
class AudioWindow:
    id: str
    start: float
    end: float


async def decode_audio(source: Path, track: int, output: Path) -> tuple[Path, int]:
    """Writes one audio track as the 16 kHz mono WAV every native engine reads, and
    returns it with its duration in microseconds."""
    probe = normalize_probe(await probe_source(source))
    require_audio_track(probe, track)
    await run_media_tool(
        [
            "-v", "error", "-nostdin", "-i", str(source), *audio_track_map(track),
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(output),
        ],
        scaled_timeout_seconds(
            probe.duration_us, DECODE_SECONDS_PER_MEDIA_SECOND, DECODE_TIMEOUT_FLOOR_SECONDS
        ),
    )  # fmt: skip
    with wave.open(str(output), "rb") as decoded:
        frames = decoded.getnframes()
    return output, frames * MICROSECONDS_PER_SECOND // SAMPLE_RATE


def write_windows(audio: Path, windows: Sequence[AudioWindow], directory: Path) -> dict[str, Path]:
    """Cuts each window out of the audio into a WAV of its own, reading only what the
    windows cover, and returns the files by window ID."""
    with wave.open(str(audio), "rb") as source:
        if source.getframerate() != SAMPLE_RATE or source.getnchannels() != 1:
            raise AdapterExecutionError("The prepared audio is not 16 kHz mono.", retryable=False)
        total_frames = source.getnframes()
        paths: dict[str, Path] = {}
        for window in windows:
            first = min(int(window.start * SAMPLE_RATE), total_frames)
            last = min(int(window.end * SAMPLE_RATE), total_frames)
            source.setpos(first)
            path = directory / f"window_{window.id}.wav"
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(BYTES_PER_SAMPLE)
                output.setframerate(SAMPLE_RATE)
                output.writeframes(source.readframes(max(0, last - first)))
            paths[window.id] = path
    return paths
