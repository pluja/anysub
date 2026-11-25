import json
import logging
from pathlib import Path

import pytest

from anysub_worker.devices import DeviceUnavailable, list_gpus, parse_gpus, select_device
from anysub_worker.models import WorkerGpu

GIB = 1024**3
LISTING = {
    "schema_version": 1,
    "devices": [
        {
            "backend": "vulkan",
            "name": "Vulkan0",
            "description": "AMD Radeon Graphics (RADV PHOENIX)",
            "type": "igpu",
            "memory": {"free_bytes": 30 * GIB, "total_bytes": 32 * GIB},
        },
        {
            "backend": "cpu",
            "name": "CPU",
            "description": "AMD Ryzen 7 8845HS",
            "type": "cpu",
            "memory": {"free_bytes": 40 * GIB, "total_bytes": 64 * GIB},
        },
    ],
}
RADEON = WorkerGpu(
    name="AMD Radeon Graphics (RADV PHOENIX)", backend="vulkan", totalMemoryBytes=32 * GIB
)
RTX = WorkerGpu(name="NVIDIA GeForce RTX 4070", backend="cuda", totalMemoryBytes=12 * GIB)


def test_the_listing_keeps_graphics_devices_after_the_backend_log() -> None:
    output = "\n".join(["ggml_vulkan: Found 1 Vulkan devices:", json.dumps(LISTING)])

    assert parse_gpus(output) == (RADEON,)


def test_the_listing_skips_unknown_backends_and_accelerators() -> None:
    listing = {
        "devices": [
            {"backend": "metal", "name": "MTL0", "type": "gpu", "memory": {"total_bytes": GIB}},
            {"backend": "blas", "name": "BLAS", "type": "accel", "memory": {"total_bytes": 0}},
        ]
    }

    assert parse_gpus(json.dumps(listing)) == ()


def test_a_listing_without_json_is_an_error() -> None:
    with pytest.raises(ValueError, match="no JSON"):
        parse_gpus("error: unknown option --list-devices")


def test_a_missing_program_lists_no_gpus() -> None:
    assert list_gpus("anysub-missing-device-lister") == ()


def test_a_failing_program_lists_no_gpus_and_says_why(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    program = tmp_path / "lister"
    program.write_text("#!/bin/sh\necho 'vulkan: driver crashed' >&2\nexit 3\n")
    program.chmod(0o755)

    with caplog.at_level(logging.WARNING):
        assert list_gpus(str(program)) == ()

    assert "Could not list the graphics devices" in caplog.text


def test_a_working_program_lists_its_gpus(tmp_path: Path) -> None:
    program = tmp_path / "lister"
    program.write_text(f"#!/bin/sh\ncat <<'END'\n{json.dumps(LISTING)}\nEND\n")
    program.chmod(0o755)

    assert list_gpus(str(program)) == (RADEON,)


def test_auto_runs_on_the_first_gpu_or_the_processor() -> None:
    assert select_device("auto", (RTX, RADEON)) == "cuda"
    assert select_device("auto", ()) == "cpu"


def test_cpu_keeps_models_on_the_processor_beside_a_gpu() -> None:
    assert select_device("cpu", (RTX,)) == "cpu"


def test_a_named_backend_needs_a_gpu_of_that_backend() -> None:
    assert select_device("vulkan", (RTX, RADEON)) == "vulkan"
    with pytest.raises(DeviceUnavailable, match="NVIDIA Container Toolkit"):
        select_device("cuda", (RADEON,))
    with pytest.raises(DeviceUnavailable, match="/dev/dri"):
        select_device("vulkan", ())
