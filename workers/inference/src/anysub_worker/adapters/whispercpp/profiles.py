from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

GIB = 1024**3
WHISPER_REPOSITORY = "ggerganov/whisper.cpp"
WHISPER_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"


@dataclass(frozen=True)
class HubFile:
    """One file of a Hugging Face repository, kept in the huggingface_hub cache layout."""

    # Each file gets a cache of its own, because removing a cache removes every
    # file of its repository, and all the Whisper weights share one repository.
    folder: str
    display_name: str
    repository: str
    # Pinned, so every worker runs the same weights.
    revision: str
    path: str
    download_size_bytes: int

    def cache_directory(self, model_root: Path) -> Path:
        return model_root / self.folder / f"models--{self.repository.replace('/', '--')}"

    def local_path(self, model_root: Path) -> Path:
        return self.cache_directory(model_root) / "snapshots" / self.revision / self.path

    def is_downloaded(self, model_root: Path) -> bool:
        return self.local_path(model_root).is_file()


VAD_MODEL = HubFile(
    folder="vad",
    display_name="Silero VAD",
    repository="ggml-org/whisper-vad",
    revision="9ffd54a1e1ee413ddf265af9913beaf518d1639b",
    path="ggml-silero-v6.2.0.bin",
    download_size_bytes=885_098,
)
ALIGNER_MODEL = HubFile(
    folder="aligner",
    display_name="Qwen3 Forced Aligner",
    repository="audio-cpp/audio.cpp-gguf",
    revision="047ec541cc3f7e50c583acd56e0177ae286c4078",
    path="Qwen3-ForcedAligner-0.6B-GGUF/qwen3-forced-aligner-0.6b-q8_0.gguf",
    download_size_bytes=1_142_622_368,
)
SHARED_FILES = (VAD_MODEL, ALIGNER_MODEL)


@dataclass(frozen=True)
class ModelProfile:
    id: str
    display_name: str
    description: str
    parameter_count: int
    required_vram_bytes: int
    recommended_ram_bytes: int
    weights: HubFile

    @property
    def files(self) -> tuple[HubFile, ...]:
        return (*SHARED_FILES, self.weights)

    @property
    def download_size_bytes(self) -> int:
        return sum(file.download_size_bytes for file in self.files)

    def is_downloaded(self, model_root: Path) -> bool:
        return all(file.is_downloaded(model_root) for file in self.files)


def find_profile(model_id: str) -> ModelProfile | None:
    return next((profile for profile in MODEL_PROFILES if profile.id == model_id), None)


def _whisper_weights(model_id: str, display_name: str, filename: str, size: int) -> HubFile:
    return HubFile(model_id, display_name, WHISPER_REPOSITORY, WHISPER_REVISION, filename, size)


# Memory figures include the aligner, which runs after the transcription model exits.
MODEL_PROFILES = (
    ModelProfile(
        id="tiny",
        display_name="Tiny",
        description="Fastest. Best for quick drafts.",
        parameter_count=39_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=3 * GIB,
        weights=_whisper_weights("tiny", "Tiny", "ggml-tiny.bin", 77_691_713),
    ),
    ModelProfile(
        id="base",
        display_name="Base",
        description="Fast, with a little more accuracy than Tiny.",
        parameter_count=74_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=3 * GIB,
        weights=_whisper_weights("base", "Base", "ggml-base.bin", 147_951_465),
    ),
    ModelProfile(
        id="small",
        display_name="Small",
        description="Best balance of speed and accuracy.",
        parameter_count=244_000_000,
        required_vram_bytes=2 * GIB,
        recommended_ram_bytes=4 * GIB,
        weights=_whisper_weights("small", "Small", "ggml-small.bin", 487_601_967),
    ),
    ModelProfile(
        id="medium",
        display_name="Medium",
        description="More accurate, but slow without a graphics card.",
        parameter_count=769_000_000,
        required_vram_bytes=3 * GIB,
        recommended_ram_bytes=6 * GIB,
        weights=_whisper_weights("medium", "Medium", "ggml-medium.bin", 1_533_763_059),
    ),
    ModelProfile(
        id="large-v3",
        display_name="Large v3",
        description="Highest accuracy. Slowest and most demanding.",
        parameter_count=1_550_000_000,
        required_vram_bytes=5 * GIB,
        recommended_ram_bytes=8 * GIB,
        weights=_whisper_weights("large-v3", "Large v3", "ggml-large-v3.bin", 3_095_033_483),
    ),
    ModelProfile(
        id="large-v3-turbo",
        display_name="Large v3 Turbo",
        description="High accuracy at a fraction of Large v3's time.",
        parameter_count=809_000_000,
        required_vram_bytes=3 * GIB,
        recommended_ram_bytes=6 * GIB,
        weights=_whisper_weights(
            "large-v3-turbo", "Large v3 Turbo", "ggml-large-v3-turbo.bin", 1_624_555_275
        ),
    ),
)
