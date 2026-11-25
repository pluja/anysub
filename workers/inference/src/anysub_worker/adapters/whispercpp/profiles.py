from __future__ import annotations

from anysub_worker.adapters.native.files import (
    ALIGNER_MODEL,
    GIB,
    WHISPER_BASE,
    HubFile,
    ModelProfile,
    whisper_weights,
)

# Silero voice detection in the format whisper.cpp reads.
VAD_MODEL = HubFile(
    folder="vad",
    display_name="Silero VAD",
    repository="ggml-org/whisper-vad",
    revision="9ffd54a1e1ee413ddf265af9913beaf518d1639b",
    path="ggml-silero-v6.2.0.bin",
    download_size_bytes=885_098,
)
SHARED_FILES = (VAD_MODEL, ALIGNER_MODEL)

# Memory figures include the aligner, which runs after the transcription model exits.
MODEL_PROFILES = (
    ModelProfile(
        id="tiny",
        display_name="Tiny",
        description="Fastest. Best for quick drafts.",
        parameter_count=39_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=3 * GIB,
        weights=whisper_weights("tiny", "Tiny", "ggml-tiny.bin", 77_691_713),
        shared_files=SHARED_FILES,
    ),
    ModelProfile(
        id="base",
        display_name="Base",
        description="Fast, with a little more accuracy than Tiny.",
        parameter_count=74_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=3 * GIB,
        weights=WHISPER_BASE,
        shared_files=SHARED_FILES,
    ),
    ModelProfile(
        id="small",
        display_name="Small",
        description="Best balance of speed and accuracy.",
        parameter_count=244_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=4 * GIB,
        weights=whisper_weights("small", "Small", "ggml-small.bin", 487_601_967),
        shared_files=SHARED_FILES,
    ),
    ModelProfile(
        id="medium",
        display_name="Medium",
        description="More accurate, but slow without a graphics card.",
        parameter_count=769_000_000,
        required_vram_bytes=3 * GIB,
        recommended_ram_bytes=6 * GIB,
        weights=whisper_weights("medium", "Medium", "ggml-medium.bin", 1_533_763_059),
        shared_files=SHARED_FILES,
    ),
    ModelProfile(
        id="large-v3",
        display_name="Large v3",
        description="Highest accuracy. Slowest and most demanding.",
        parameter_count=1_550_000_000,
        required_vram_bytes=5 * GIB,
        recommended_ram_bytes=8 * GIB,
        weights=whisper_weights("large-v3", "Large v3", "ggml-large-v3.bin", 3_095_033_483),
        shared_files=SHARED_FILES,
    ),
    ModelProfile(
        id="large-v3-turbo",
        display_name="Large v3 Turbo",
        description="High accuracy at a fraction of Large v3's time.",
        parameter_count=809_000_000,
        required_vram_bytes=3 * GIB,
        recommended_ram_bytes=6 * GIB,
        weights=whisper_weights(
            "large-v3-turbo", "Large v3 Turbo", "ggml-large-v3-turbo.bin", 1_624_555_275
        ),
        shared_files=SHARED_FILES,
    ),
)
