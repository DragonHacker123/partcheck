"""Running a job of the MCP server in a worker process, and cleaning up after it."""

import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

import anyio
import anyio.abc
from anyio.streams.buffered import BufferedByteReceiveStream

from .errors import PartcheckError
from .tools import CCX_ENV_VAR, GMSH_ENV_VAR, tail

_HEARTBEAT_S = 5.0
_MAX_LINE = 50_000_000
_STOP_S = 10.0
logger = logging.getLogger(__name__)


class JobError(PartcheckError):
    """The job gave no answer: it failed, crashed or ran out of time."""


async def run_job(
    job: Mapping[str, Any],
    files: Mapping[str, bytes],
    time_limit_s: float,
    on_progress: Callable[[float, str], Awaitable[None]],
) -> Any:
    """Run one job and return its result.

    ``files`` are written to the worker's own temporary folder, and the job
    refers to them by name. However this function ends, also by cancellation,
    the worker and the solvers it started are gone and the folder is deleted.
    ``on_progress`` gets the seconds so far and a message, at least every
    few seconds.
    """
    with tempfile.TemporaryDirectory(prefix="partcheck-mcp-", ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        for file, content in files.items():
            (folder / file).write_bytes(content)
        with (folder / "worker.log").open("wb") as log:
            process = await anyio.open_process(
                # -P: never import a module from the current folder.
                [sys.executable, "-P", "-m", "partcheck.worker"],
                cwd=folder,
                env=_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                start_new_session=os.name == "posix",
            )
        answer = None
        try:
            with anyio.move_on_after(time_limit_s) as limit:
                answer = await _converse(process, {**job, "time_limit_s": time_limit_s}, on_progress)
            # Before stopping it: on Windows it then deletes this folder itself.
            output = (folder / "worker.log").read_text(encoding="utf-8", errors="replace")
        finally:
            with anyio.CancelScope(shield=True):
                await _stop(process)
        if limit.cancelled_caught:
            raise JobError(f"stopped at the time limit of {time_limit_s:g} s")
        if output.strip():
            logger.debug("worker output:\n%s", output)
        if answer is None:
            logger.error("a worker crashed with code %s:\n%s", process.returncode, tail(output))
            raise JobError(f"the process doing the work crashed (code {process.returncode})")
        if "error" in answer:
            raise JobError(answer["error"])
        return answer["result"]


async def _converse(
    process: anyio.abc.Process,
    job: Mapping[str, Any],
    on_progress: Callable[[float, str], Awaitable[None]],
) -> dict[str, Any] | None:
    """Send the job, pass on its progress and return its last message."""
    assert process.stdin is not None and process.stdout is not None
    started = time.monotonic()
    message = "reading the part"
    reported = -0.001
    answer = None

    async def report() -> None:
        # MCP wants every report to be higher than the last, but the clock of Windows
        # stands still for 16 ms at a time.
        nonlocal reported
        reported = max(time.monotonic() - started, reported + 0.001)
        await on_progress(reported, message)

    async def heartbeat() -> None:
        # Some clients give up on a call that says nothing for a while.
        while True:
            await anyio.sleep(_HEARTBEAT_S)
            await report()

    async with anyio.create_task_group() as tasks:
        try:
            await process.stdin.send(json.dumps(job).encode() + b"\n")
            await report()
            tasks.start_soon(heartbeat)
            lines = BufferedByteReceiveStream(process.stdout)
            while answer is None:
                line = json.loads(await lines.receive_until(b"\n", _MAX_LINE))
                if "progress" in line:
                    message = line["progress"]
                    await report()
                else:
                    answer = line
        except (anyio.EndOfStream, anyio.IncompleteRead, anyio.BrokenResourceError):
            pass  # it crashed
        tasks.cancel_scope.cancel()
    return answer


async def _stop(process: anyio.abc.Process) -> None:
    """End the worker and every solver that it started."""
    if sys.platform != "win32":
        # The worker leads a process group of its own, which holds the solvers.
        _kill_group(process.pid)
    elif process.stdin is not None:
        # It stops its solvers and exits as soon as this pipe closes.
        await process.stdin.aclose()
    with anyio.move_on_after(_STOP_S):
        await process.wait()
    if process.returncode is None:
        process.kill()
    await process.aclose()


def _kill_group(pid: int) -> None:
    if sys.platform != "win32":
        # macOS denies permission if every member of the group has already exited.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)


def _environment() -> dict[str, str]:
    """This process's environment, for a process that starts in another folder."""
    env = dict(os.environ)
    for variable in (CCX_ENV_VAR, GMSH_ENV_VAR):
        if os.path.dirname(env.get(variable, "")):
            env[variable] = os.path.abspath(env[variable])
    return env
