from __future__ import annotations

import logging
import shutil
from pathlib import Path

# Where WhisperX, which Anysub 4.5 replaced, kept its models. Nothing reads them
# any more, and they hold gigabytes.
LEGACY_FOLDERS = ("whisperx", "whisperx-align", "torch")
LOGGER = logging.getLogger(__name__)


def remove_legacy_models(model_root: Path) -> None:
    for name in LEGACY_FOLDERS:
        folder = model_root / name
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            size = _size(folder)
            shutil.rmtree(folder)
        except OSError as error:
            LOGGER.warning("Could not remove the old models in %s: %s", folder, error)
            continue
        LOGGER.info("Removed the old models in %s, freeing %.1f GB", folder, size / 1e9)


def _size(folder: Path) -> int:
    return sum(
        path.stat().st_size
        for path in folder.rglob("*")
        if path.is_file() and not path.is_symlink()
    )
