from __future__ import annotations

import math
import os
import shutil
from pathlib import Path

from .config import AdapterRuntimeSettings
from .devices import detected_gpus, select_device
from .models import WorkerCpu, WorkerGpu, WorkerHardware, WorkerMemory, WorkerStorage

KIB = 1024


def detect_hardware(
    runtime: AdapterRuntimeSettings,
    *,
    proc_root: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
    gpus: tuple[WorkerGpu, ...] | None = None,
) -> WorkerHardware:
    gpus = detected_gpus() if gpus is None else gpus
    return WorkerHardware(
        device=select_device(runtime.device, gpus),
        cpu=WorkerCpu(
            model=_cpu_model(proc_root),
            logicalCores=_logical_cores(),
        ),
        memory=detect_memory(proc_root=proc_root, cgroup_root=cgroup_root),
        gpus=gpus,
    )


def detect_memory(
    *,
    proc_root: Path = Path("/proc"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
) -> WorkerMemory:
    values: dict[str, int] = {}
    try:
        for line in (proc_root / "meminfo").read_text(encoding="utf-8").splitlines():
            key, separator, remainder = line.partition(":")
            if not separator:
                continue
            raw_value = remainder.strip().split(maxsplit=1)[0]
            if raw_value.isdigit():
                values[key] = int(raw_value) * KIB
    except OSError:
        pass

    host_total = max(1, values.get("MemTotal", 1))
    host_available = values.get(
        "MemAvailable",
        values.get("MemFree", 0) + values.get("Buffers", 0) + values.get("Cached", 0),
    )
    host_available = min(host_total, max(0, host_available))

    # cgroup v2 writes "max" when the container has no memory limit.
    limit = _read_int_file(cgroup_root / "memory.max")
    if not limit:
        return WorkerMemory(totalBytes=host_total, availableBytes=host_available)

    current = _read_int_file(cgroup_root / "memory.current") or 0
    total = min(host_total, limit)
    cgroup_available = max(0, limit - current)
    return WorkerMemory(
        totalBytes=total, availableBytes=min(host_available, total, cgroup_available)
    )


def detect_storage(path: Path) -> WorkerStorage | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    if usage.total <= 0:
        return None
    return WorkerStorage(totalBytes=usage.total, availableBytes=min(usage.free, usage.total))


def _read_int_file(path: Path) -> int | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return int(value) if value.isdigit() else None


def _cpu_model(proc_root: Path) -> str | None:
    try:
        for line in (proc_root / "cpuinfo").read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition(":")
            if separator and key.strip() in {"model name", "Hardware", "Processor"}:
                model = value.strip()
                if model:
                    return model
    except OSError:
        pass
    return None


def _logical_cores() -> int:
    try:
        affinity = os.sched_getaffinity(0)
        if affinity:
            return len(affinity)
    except (AttributeError, OSError):
        pass
    return max(1, os.cpu_count() or 1)


def usable_cpu_count(*, cgroup_root: Path = Path("/sys/fs/cgroup")) -> int:
    cores = _logical_cores()
    quota = _cpu_quota(cgroup_root)
    return min(cores, quota) if quota else cores


# ggml runs slower when two of its threads share a physical core, so with
# simultaneous multithreading on it gets half of the usable logical cores.
def physical_core_count(
    *,
    cpu_root: Path = Path("/sys/devices/system/cpu"),
    cgroup_root: Path = Path("/sys/fs/cgroup"),
) -> int:
    usable = usable_cpu_count(cgroup_root=cgroup_root)
    return max(1, usable // 2) if _read_int_file(cpu_root / "smt" / "active") == 1 else usable


# A docker --cpus limit shows up only as a cgroup quota, not in the CPU affinity.
def _cpu_quota(cgroup_root: Path) -> int | None:
    try:
        fields = (cgroup_root / "cpu.max").read_text(encoding="utf-8").split()
    except OSError:
        return None
    if len(fields) != 2 or not fields[0].isdigit() or not fields[1].isdigit():
        return None
    quota, period = int(fields[0]), int(fields[1])
    if period == 0:
        return None
    return max(1, math.ceil(quota / period))


def describe_hardware(hardware: WorkerHardware) -> str:
    gpus = ", ".join(
        f"{gpu.name} ({gpu.total_memory_bytes / 1024**3:.1f} GiB)" for gpu in hardware.gpus
    )
    return f"device={hardware.device} gpus={gpus or 'none'} cores={hardware.cpu.logical_cores}"
