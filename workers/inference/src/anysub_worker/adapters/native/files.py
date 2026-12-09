"""Model files of the native engines, kept in the huggingface_hub cache layout.

Every native adapter keeps its files in one folder, so a file two adapters need,
such as the aligner, downloads once.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from anysub_worker.adapter import AdapterExecutionError, ProgressReporter
from anysub_worker.config import AdapterRuntimeSettings
from anysub_worker.hub_cache import delete_profile, download_profile
from anysub_worker.progress import progress_span

GIB = 1024**3
DOWNLOAD_MODULE = f"{__package__}.download"
WHISPER_REPOSITORY = "ggerganov/whisper.cpp"
WHISPER_REVISION = "5359861c739e955e79d9a303bcbc70fb988958b1"
AUDIOCPP_REPOSITORY = "audio-cpp/audio.cpp-gguf"
AUDIOCPP_REVISION = "047ec541cc3f7e50c583acd56e0177ae286c4078"


@dataclass(frozen=True)
class HubFile:
    """One file of a Hugging Face repository."""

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


@dataclass(frozen=True)
class ModelProfile:
    id: str
    display_name: str
    description: str
    parameter_count: int
    required_vram_bytes: int
    recommended_ram_bytes: int
    weights: HubFile
    # Files other models need too, which deleting this model leaves in place.
    shared_files: tuple[HubFile, ...]

    @property
    def files(self) -> tuple[HubFile, ...]:
        return (*self.shared_files, self.weights)

    @property
    def download_size_bytes(self) -> int:
        return sum(file.download_size_bytes for file in self.files)

    def is_downloaded(self, model_root: Path) -> bool:
        return all(file.is_downloaded(model_root) for file in self.files)

    def remaining_download_bytes(self, model_root: Path) -> int:
        """The full size once downloaded, and until then what is still missing, which
        leaves out files another model already brought."""
        missing = [file for file in self.files if not file.is_downloaded(model_root)]
        return sum(file.download_size_bytes for file in missing or self.files)


def whisper_weights(model_id: str, display_name: str, filename: str, size: int) -> HubFile:
    return HubFile(model_id, display_name, WHISPER_REPOSITORY, WHISPER_REVISION, filename, size)


ALIGNER_MODEL = HubFile(
    folder="aligner",
    display_name="Qwen3 Forced Aligner",
    repository=AUDIOCPP_REPOSITORY,
    revision=AUDIOCPP_REVISION,
    path="Qwen3-ForcedAligner-0.6B-GGUF/qwen3-forced-aligner-0.6b-q8_0.gguf",
    download_size_bytes=1_142_622_368,
)
WHISPER_BASE = whisper_weights("base", "Base", "ggml-base.bin", 147_951_465)


def native_model_root(runtime: AdapterRuntimeSettings) -> Path:
    return runtime.model_root / "ggml"


def find_profile(profiles: tuple[ModelProfile, ...], model_id: str) -> ModelProfile:
    profile = next((profile for profile in profiles if profile.id == model_id), None)
    if profile is None:
        raise AdapterExecutionError(f"Unknown model: {model_id}.", retryable=False)
    return profile


async def download_files(
    profile: ModelProfile, model_root: Path, report_progress: ProgressReporter
) -> None:
    """Downloads the files of the profile that are missing, one progress span each."""
    missing = [file for file in profile.files if not file.is_downloaded(model_root)]
    total = sum(file.download_size_bytes for file in missing)
    done = 0
    for file in missing:
        span = (done / total, (done + file.download_size_bytes) / total)
        await _download_file(file, model_root, progress_span(report_progress, *span))
        done += file.download_size_bytes
    await report_progress(1.0, f"Downloaded {profile.display_name}")


async def delete_weights(profile: ModelProfile, model_root: Path) -> None:
    await delete_profile(profile.weights, model_root)


async def _download_file(
    file: HubFile, model_root: Path, report_progress: ProgressReporter
) -> None:
    await download_profile(
        file,
        model_root,
        report_progress,
        command=(
            sys.executable,
            "-m",
            DOWNLOAD_MODULE,
            file.repository,
            file.revision,
            file.path,
            str(file.cache_directory(model_root).parent),
        ),
    )
