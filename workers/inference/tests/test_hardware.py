import os
from pathlib import Path

import pytest

from anysub_worker.config import AdapterRuntimeSettings, DevicePreference
from anysub_worker.hardware import (
    describe_hardware,
    detect_hardware,
    physical_core_count,
    usable_cpu_count,
)
from anysub_worker.models import WorkerGpu

GIB = 1024**3


def write_host_files(root: Path, *, total_gib: int = 32, available_gib: int = 20) -> None:
    proc = root / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text(
        f"MemTotal:       {total_gib * 1024**2} kB\nMemAvailable:   {available_gib * 1024**2} kB\n",
        encoding="utf-8",
    )
    (proc / "cpuinfo").write_text(
        "processor: 0\nmodel name: Test Ryzen CPU\n",
        encoding="utf-8",
    )


def runtime_settings(*, device: DevicePreference = "auto") -> AdapterRuntimeSettings:
    return AdapterRuntimeSettings(device=device)


RADEON = WorkerGpu(name="AMD Radeon Graphics", backend="vulkan", totalMemoryBytes=16 * GIB)


def test_detect_hardware_respects_container_memory_limit(tmp_path: Path) -> None:
    write_host_files(tmp_path)
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    (cgroup / "memory.max").write_text(str(8 * GIB), encoding="utf-8")
    (cgroup / "memory.current").write_text(str(2 * GIB), encoding="utf-8")

    hardware = detect_hardware(
        runtime_settings(), proc_root=tmp_path / "proc", cgroup_root=cgroup, gpus=()
    )

    assert hardware.device == "cpu"
    assert hardware.cpu.model == "Test Ryzen CPU"
    assert hardware.memory.total_bytes == 8 * GIB
    assert hardware.memory.available_bytes == 6 * GIB
    assert hardware.gpus == ()


def test_detect_hardware_runs_on_the_first_gpu_found(tmp_path: Path) -> None:
    write_host_files(tmp_path)

    hardware = detect_hardware(
        runtime_settings(),
        proc_root=tmp_path / "proc",
        cgroup_root=tmp_path / "missing",
        gpus=(RADEON,),
    )

    assert hardware.device == "vulkan"
    assert hardware.gpus == (RADEON,)


def test_describe_hardware_names_the_device_and_gpus(tmp_path: Path) -> None:
    write_host_files(tmp_path)
    hardware = detect_hardware(
        runtime_settings(),
        proc_root=tmp_path / "proc",
        cgroup_root=tmp_path / "missing",
        gpus=(RADEON,),
    )

    cores = hardware.cpu.logical_cores
    assert describe_hardware(hardware) == (
        f"device=vulkan gpus=AMD Radeon Graphics (16.0 GiB) cores={cores}"
    )


def test_usable_cpu_count_honours_a_container_cpu_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(16)))
    (tmp_path / "cpu.max").write_text("250000 100000\n", encoding="utf-8")

    assert usable_cpu_count(cgroup_root=tmp_path) == 3


def test_usable_cpu_count_uses_the_affinity_without_a_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(6)))
    (tmp_path / "cpu.max").write_text("max 100000\n", encoding="utf-8")

    assert usable_cpu_count(cgroup_root=tmp_path) == 6
    assert usable_cpu_count(cgroup_root=tmp_path / "missing") == 6


def test_physical_core_count_halves_the_cores_when_multithreading_is_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(16)))
    smt = tmp_path / "cpu" / "smt"
    smt.mkdir(parents=True)
    (smt / "active").write_text("1\n", encoding="utf-8")

    assert physical_core_count(cpu_root=tmp_path / "cpu", cgroup_root=tmp_path) == 8

    (smt / "active").write_text("0\n", encoding="utf-8")
    assert physical_core_count(cpu_root=tmp_path / "cpu", cgroup_root=tmp_path) == 16
    assert physical_core_count(cpu_root=tmp_path / "missing", cgroup_root=tmp_path) == 16
