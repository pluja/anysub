from __future__ import annotations

from dataclasses import replace

from anysub_worker.adapters.native.files import (
    ALIGNER_MODEL,
    AUDIOCPP_REPOSITORY,
    AUDIOCPP_REVISION,
    GIB,
    WHISPER_BASE,
    HubFile,
    ModelProfile,
)

# The languages Parakeet-TDT 0.6B v3 was trained on.
PARAKEET_LANGUAGES = (
    "bg", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr", "hr", "hu", "it",
    "lt", "lv", "mt", "nl", "pl", "pt", "ro", "ru", "sk", "sl", "sv", "uk",
)  # fmt: skip

# Its own copy of Whisper Base, so deleting the Whisper Base model never takes
# Parakeet's language detection with it.
LANGUAGE_MODEL = replace(WHISPER_BASE, folder="language-detection")

PARAKEET_WEIGHTS = HubFile(
    folder="parakeet-tdt-0.6b-v3",
    display_name="Parakeet v3",
    repository=AUDIOCPP_REPOSITORY,
    revision=AUDIOCPP_REVISION,
    path="Parakeet-TDT-0.6B-v3-GGUF/parakeet-tdt-0.6b-v3-q8_0.gguf",
    download_size_bytes=915_735_760,
)

# Whisper Base names the spoken language, which Parakeet does not report, and
# the aligner refines Parakeet's word times. Memory figures include the aligner,
# which runs after Parakeet exits.
MODEL_PROFILES = (
    ModelProfile(
        id="v3",
        display_name="Parakeet v3",
        description="Several times faster than Whisper on a processor. 25 European languages.",
        parameter_count=600_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=3 * GIB,
        weights=PARAKEET_WEIGHTS,
        shared_files=(LANGUAGE_MODEL, ALIGNER_MODEL),
    ),
)
