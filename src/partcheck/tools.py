"""Finding and running the external programs, Gmsh and CalculiX.

Both are separate programs under copyleft licences. partcheck never imports or
ships them: it writes plain input files, starts the program and reads its output.
"""

import os
import re
import shutil
import subprocess
import sys
import sysconfig
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .errors import PartcheckError, ToolNotFoundError

CCX_ENV_VAR = "PARTCHECK_CCX"
GMSH_ENV_VAR = "PARTCHECK_GMSH"
_DLL_NOT_FOUND = 0xC0000135  # Windows' exit code when a program cannot load

_running: set[subprocess.Popen[str]] = set()
_starting = threading.Lock()


@dataclass(frozen=True)
class Tool:
    """A command prefix such as ``("/usr/bin/ccx",)``."""

    name: str
    command: tuple[str, ...]

    def version(self) -> str:
        """The version the program reports, or "unknown". For the record only."""
        flag = "-v" if self.name == "ccx" else "--version"
        try:
            done = subprocess.run(
                [*self.command, flag],
                env=_environment(Path(self.command[0])),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"
        found = re.search(r"\d+\.\d+(\.\d+)?", done.stdout + done.stderr)
        return found.group() if found else "unknown"


def find_ccx() -> Tool:
    """CalculiX, from ``PARTCHECK_CCX`` if that is set, otherwise from PATH."""
    path = _from_env(CCX_ENV_VAR) or shutil.which("ccx")
    if path is None:
        raise ToolNotFoundError(_not_found("CalculiX", "ccx", CCX_ENV_VAR))
    return Tool("ccx", (str(path),))


def find_gmsh() -> Tool:
    """Gmsh, from ``PARTCHECK_GMSH``, then PATH, then this Python environment.

    The last step covers ``pip install gmsh`` in a virtual environment that has
    not been activated, whose scripts folder is therefore not on PATH.
    """
    scripts = Path(sysconfig.get_path("scripts"))
    path = _from_env(GMSH_ENV_VAR) or shutil.which("gmsh")
    if path is None and (scripts / "gmsh").is_file():
        path = scripts / "gmsh"
    if path is None:
        raise ToolNotFoundError(_not_found("Gmsh", "gmsh", GMSH_ENV_VAR))
    path = Path(path)

    # pip installs "gmsh" as a Python script that starts whichever "python" is
    # first on PATH. Run this environment's own copy with this interpreter.
    script = path.with_suffix("") if path.suffix.lower() == ".bat" else path
    if script.parent == scripts and script.is_file() and script.read_bytes()[:2] == b"#!":
        return Tool("gmsh", (sys.executable, str(script)))
    return Tool("gmsh", (str(path),))


def run(
    tool: Tool,
    args: list[str],
    cwd: Path,
    timeout_s: float,
    error: type[PartcheckError],
    writes: Sequence[str],
) -> str:
    """Run the tool in ``cwd`` and return its output, which is also kept in a log.

    ``writes`` names the files it must produce. They are deleted first, so that
    results left over from an earlier run can never be read as new ones.
    """
    for name in writes:
        (cwd / name).unlink(missing_ok=True)
    log = cwd / f"{tool.name}-{Path(args[-1]).stem}.log"
    try:
        output, code = _run_to_end([*tool.command, *args], cwd, timeout_s)
    except subprocess.TimeoutExpired as expired:
        raise error(f"{tool.name} did not finish within {timeout_s:g} s") from expired
    except OSError as failure:
        raise error(f"cannot start {tool.command[0]}: {failure}") from failure
    log.write_text(output, encoding="utf-8")
    if code == _DLL_NOT_FOUND:
        raise error(f"{tool.command[0]} cannot start: Windows could not find a DLL that it needs")
    if code != 0:
        raise error(f"{tool.name} exited with code {code}:\n{tail(output)}")
    for name in writes:
        if not (cwd / name).is_file():
            raise error(f"{tool.name} did not write {name}:\n{tail(output)}")
    return output


def _run_to_end(command: list[str], cwd: Path, timeout_s: float) -> tuple[str, int]:
    """Like ``subprocess.run``, but :func:`stop_all` can reach the program."""
    with _starting:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=_environment(Path(command[0])),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        _running.add(process)
    try:
        with process:
            try:
                output, _ = process.communicate(timeout=timeout_s)
            except BaseException:
                process.kill()
                raise
        return output, process.returncode
    finally:
        _running.discard(process)


def stop_all() -> None:
    """Kill every program started by :func:`run`, and let no other one start.

    For a process that is about to exit: any later call to ``run`` waits for ever.
    """
    _starting.acquire()
    for process in list(_running):
        process.kill()


def _environment(program: Path) -> dict[str, str]:
    """This process's environment, plus where conda keeps DLLs on Windows.

    conda puts ccx.exe in Library/bin but one of its DLLs in
    Library/mingw-w64/bin. Windows only looks there if the conda environment is
    activated, which it need not be when PARTCHECK_CCX gives the path.
    """
    env = dict(os.environ)
    dlls = program.parent.parent / "mingw-w64" / "bin"
    if dlls.is_dir():
        env["PATH"] = os.pathsep.join([str(dlls), env.get("PATH", "")])
    return env


def tail(output: str, lines: int = 25) -> str:
    return "\n".join(output.strip().splitlines()[-lines:])


def _from_env(variable: str) -> Path | None:
    """The program named by an environment variable, or None if it is not set.

    A value that is set but wrong is an error. Falling back to PATH would run a
    different solver from the one the user asked for.
    """
    value = os.environ.get(variable)
    if not value:
        return None
    found = shutil.which(value)
    if found is None:
        raise ToolNotFoundError(f"{variable} is set to {value!r}, which is not an executable file")
    return Path(found).absolute()


def _not_found(product: str, program: str, variable: str) -> str:
    return (
        f"{product} is not installed, or not on PATH. partcheck does not include it: "
        f"see the README for how to install it, or set {variable} to the full path of {program}"
    )
