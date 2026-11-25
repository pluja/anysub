from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from anysub_worker.adapter import AdapterExecutionError

WHISPER_PROGRAM = "whisper-cli"
AUDIOCPP_PROGRAM = "audiocpp_cli"
ERROR_TAIL_LINES = 20
# asyncio refuses lines over 64 KiB by default, and a tool may print its
# results as one JSON line.
MAX_LINE_BYTES = 16 * 1024 * 1024
# ggml reports exhausted CPU or GPU memory with these messages.
OUT_OF_MEMORY_MESSAGES = (
    "out of memory",
    "outofdevicememory",
    "failed to allocate",
    "bad_alloc",
    "cannot allocate memory",
)


async def run_tool(
    arguments: Sequence[str],
    *,
    cwd: Path,
    on_line: Callable[[str], Awaitable[None]] | None = None,
) -> None:
    """Runs a native tool, passing each output line to `on_line`, and kills it on cancel."""
    process = await asyncio.create_subprocess_exec(
        *arguments,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        cwd=cwd,
        limit=MAX_LINE_BYTES,
    )
    assert process.stdout is not None
    tail: deque[str] = deque(maxlen=ERROR_TAIL_LINES)
    program = Path(arguments[0]).name
    try:
        while raw_line := await _read_line(process.stdout, program):
            line = raw_line.decode("utf-8", errors="replace").rstrip()
            tail.append(line)
            if on_line is not None:
                await on_line(line)
        await process.wait()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()

    exit_code = await process.wait()
    if exit_code != 0:
        raise tool_failure(program, exit_code, list(tail))


async def _read_line(stream: asyncio.StreamReader, program: str) -> bytes:
    try:
        return await stream.readline()
    except ValueError as error:
        raise AdapterExecutionError(
            f"{program} printed a line longer than {MAX_LINE_BYTES // 1024**2} MiB.",
            retryable=False,
        ) from error


def tool_failure(program: str, exit_code: int, output: list[str]) -> AdapterExecutionError:
    text = "\n".join(output)
    if any(message in text.lower() for message in OUT_OF_MEMORY_MESSAGES):
        return AdapterExecutionError(
            "The worker ran out of memory. Choose a smaller model, or free up memory on "
            "the server or graphics card.",
            retryable=False,
        )
    detail = next((line for line in reversed(output) if line.strip()), "no output")
    return AdapterExecutionError(
        f"{program} exited with code {exit_code}: {detail}", retryable=False
    )
