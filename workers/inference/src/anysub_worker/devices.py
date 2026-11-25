from __future__ import annotations

import json
import logging
import shutil
import subprocess
from functools import cache
from typing import Any, get_args

from .config import DevicePreference
from .models import GpuBackend, WorkerDevice, WorkerGpu

# audio.cpp and whisper.cpp load the same ggml backends, so the devices one of
# them lists are the devices both can run on.
LISTING_PROGRAM = "audiocpp_cli"
LISTING_TIMEOUT_SECONDS = 60
GPU_TYPES = frozenset({"gpu", "igpu"})
GPU_BACKENDS: frozenset[str] = frozenset(get_args(GpuBackend.__value__))
LOGGER = logging.getLogger(__name__)

MISSING_DEVICE_ADVICE: dict[GpuBackend, str] = {
    "cuda": (
        "ANYSUB_DEVICE=cuda, but the worker found no NVIDIA GPU. Start Anysub with "
        "compose.cuda.yaml, which runs the CUDA worker image, and install the NVIDIA "
        "Container Toolkit on the host so the container can reach the GPU."
    ),
    "vulkan": (
        "ANYSUB_DEVICE=vulkan, but the worker found no Vulkan GPU. Give the worker "
        "container the GPU, for example /dev/dri on Linux, or remove ANYSUB_DEVICE to "
        "use the processor when no GPU is found."
    ),
}


class DeviceUnavailable(Exception):
    pass


def select_device(preference: DevicePreference, gpus: tuple[WorkerGpu, ...]) -> WorkerDevice:
    if preference == "cpu":
        return "cpu"
    if preference == "auto":
        return gpus[0].backend if gpus else "cpu"
    if any(gpu.backend == preference for gpu in gpus):
        return preference
    raise DeviceUnavailable(MISSING_DEVICE_ADVICE[preference])


def selected_device(preference: DevicePreference) -> WorkerDevice:
    return select_device(preference, detected_gpus())


# Listing loads every backend, which takes a moment, and the devices of a
# running container do not change.
@cache
def detected_gpus() -> tuple[WorkerGpu, ...]:
    return list_gpus(LISTING_PROGRAM)


def list_gpus(program: str) -> tuple[WorkerGpu, ...]:
    """Lists the GPUs a ggml program can run on. The image without local models
    has no such program, so it has none."""
    if shutil.which(program) is None:
        return ()
    try:
        completed = subprocess.run(
            [program, "--list-devices", "--json"],
            capture_output=True,
            text=True,
            timeout=LISTING_TIMEOUT_SECONDS,
            check=True,
        )
        return parse_gpus(completed.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        LOGGER.warning(
            "Could not list the graphics devices, so models run on the processor: %s", error
        )
        return ()


def parse_gpus(output: str) -> tuple[WorkerGpu, ...]:
    listing = next((line for line in reversed(output.splitlines()) if line.startswith("{")), None)
    if listing is None:
        raise ValueError("the device listing printed no JSON")
    devices: list[dict[str, Any]] = json.loads(listing)["devices"]
    return tuple(
        WorkerGpu(
            name=device.get("description") or device["name"],
            backend=device["backend"],
            totalMemoryBytes=device["memory"]["total_bytes"],
        )
        for device in devices
        if device["type"] in GPU_TYPES
        and device["backend"] in GPU_BACKENDS
        and device["memory"]["total_bytes"] > 0
    )
