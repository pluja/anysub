import logging
from pathlib import Path

import pytest

from anysub_worker import legacy_models
from anysub_worker.legacy_models import remove_legacy_models


def write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as file:
        file.truncate(size)


def test_the_whisperx_folders_go_and_every_other_model_stays(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write(tmp_path / "whisperx" / "models--small" / "model.bin", 1_500_000_000)
    write(tmp_path / "whisperx-align" / "model.bin", 300_000_000)
    write(tmp_path / "ggml" / "small" / "ggml-small.bin", 10)
    write(tmp_path / "madlad" / "model.bin", 10)

    with caplog.at_level(logging.INFO):
        remove_legacy_models(tmp_path)

    assert sorted(path.name for path in tmp_path.iterdir()) == ["ggml", "madlad"]
    assert f"{tmp_path / 'whisperx'}, freeing 1.5 GB" in caplog.text
    assert f"{tmp_path / 'whisperx-align'}, freeing 0.3 GB" in caplog.text


def test_nothing_to_remove_is_quiet(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        remove_legacy_models(tmp_path / "missing")

    assert caplog.text == ""


def test_a_folder_that_cannot_be_removed_is_reported_and_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / "torch" / "hub" / "model.pt", 10)

    def refuse(path: Path) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(legacy_models.shutil, "rmtree", refuse)
    remove_legacy_models(tmp_path)

    assert (tmp_path / "torch").is_dir()
    assert "Could not remove the old models" in caplog.text


def test_a_linked_folder_and_what_it_points_to_stay(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    write(target / "model.bin", 10)
    root = tmp_path / "models"
    root.mkdir()
    (root / "whisperx").symlink_to(target)

    remove_legacy_models(root)

    assert (root / "whisperx").is_symlink()
    assert (target / "model.bin").is_file()


def test_a_folder_that_cannot_be_measured_is_reported_and_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path / "whisperx" / "model.bin", 10)

    def refuse(folder: Path) -> int:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(legacy_models, "_size", refuse)
    remove_legacy_models(tmp_path)

    assert (tmp_path / "whisperx").is_dir()
    assert "Could not remove the old models" in caplog.text
