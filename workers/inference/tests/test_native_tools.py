import asyncio
import os
from pathlib import Path

import pytest

from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.adapters.native import tools
from anysub_worker.adapters.native.tools import run_tool


async def test_each_output_line_reaches_the_callback(tmp_path: Path) -> None:
    lines: list[str] = []

    async def collect(line: str) -> None:
        lines.append(line)

    await run_tool(["sh", "-c", "echo one; echo two >&2"], cwd=tmp_path, on_line=collect)

    assert lines == ["one", "two"]


async def test_a_failing_program_reports_its_last_line(tmp_path: Path) -> None:
    with pytest.raises(AdapterExecutionError) as caught:
        await run_tool(["sh", "-c", "echo loading; echo 'error: bad model'; exit 3"], cwd=tmp_path)

    assert str(caught.value) == "sh exited with code 3: error: bad model"


async def test_a_program_out_of_memory_says_so(tmp_path: Path) -> None:
    script = "echo 'ggml_cuda: cudaMalloc failed: out of memory'; exit 1"
    with pytest.raises(AdapterExecutionError, match="ran out of memory"):
        await run_tool(["sh", "-c", script], cwd=tmp_path)


async def test_cancelling_stops_the_program(tmp_path: Path) -> None:
    task = asyncio.create_task(
        run_tool(["sh", "-c", "echo $$ > pid; echo started; exec sleep 30"], cwd=tmp_path)
    )
    while not (tmp_path / "pid").exists():
        await asyncio.sleep(0.01)
    pid = int((tmp_path / "pid").read_text())
    await asyncio.sleep(0.1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_a_line_over_the_limit_is_an_adapter_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "MAX_LINE_BYTES", 1024)
    with pytest.raises(AdapterExecutionError, match="longer than"):
        await run_tool(["sh", "-c", "head -c 4096 /dev/zero | tr '\\0' x; echo"], cwd=tmp_path)


async def test_a_failing_callback_keeps_its_own_error(tmp_path: Path) -> None:
    async def reject(line: str) -> None:
        raise ValueError("bad progress")

    with pytest.raises(ValueError, match="bad progress"):
        await run_tool(["sh", "-c", "echo one"], cwd=tmp_path, on_line=reject)
