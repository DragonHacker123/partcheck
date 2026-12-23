"""One job for the MCP server, in a process of its own.

Reading a STEP file cannot be interrupted, can crash the process and prints to
standard output. Here it can do all three without harm to the server.

The first line of standard input is the job. After that, the input stays open for
as long as the server wants the answer: if it closes, even because the server was
killed, this process stops the solvers and exits. Each line of standard output
is a JSON object with ``progress``, ``result`` or ``error``.
"""

import base64
import dataclasses
import json
import os
import shutil
import signal
import threading
import time
import traceback
from pathlib import Path
from typing import Any, BinaryIO

from . import tools
from .errors import PartcheckError

# How long after the server should have stopped this process it stops itself.
_GRACE_S = 30


def main() -> None:
    wire_in, wire_out = _take_over_standard_streams()
    job = json.loads(wire_in.readline())
    watcher = threading.Thread(target=_exit_with_the_server, args=(wire_in,), daemon=True)
    watcher.start()
    if hasattr(signal, "alarm"):
        # This works even if the CAD kernel is stuck and no Python code can run.
        signal.alarm(int(job["time_limit_s"]) + _GRACE_S)

    def send(message: dict[str, Any]) -> None:
        wire_out.write(json.dumps(message, allow_nan=False).encode() + b"\n")
        wire_out.flush()

    answer: dict[str, Any]
    try:
        jobs = {"inspect": _inspect, "preview": _preview, "check": _check}
        answer = {"result": jobs[job["name"]](job, lambda text: send({"progress": text}))}
    except PartcheckError as error:
        answer = {"error": f"{type(error).__name__}: {error}"}
    except Exception as error:
        traceback.print_exc()
        answer = {"error": f"unexpected, a bug in partcheck: {type(error).__name__}: {error}"}
    try:
        send(answer)
    except OSError:  # the server is gone, so let the watcher finish cleaning up
        watcher.join()


def _take_over_standard_streams() -> tuple[BinaryIO, BinaryIO]:
    """Keep the pipes to the server, and give everyone else harmless ones.

    Libraries written in C print to descriptor 1 whatever Python does. On
    Windows, some also hang if descriptor 0 is a pipe that is being read.
    """
    wire_in, wire_out = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)
    return wire_in, wire_out


def _exit_with_the_server(wire_in: BinaryIO) -> None:
    wire_in.read()  # returns when the server closes the pipe or dies
    tools.stop_all()
    # The server deletes this folder too, unless it is dead.
    folder = Path.cwd()
    # Windows cannot delete the current folder, nor a file that is open: the log is in there.
    os.chdir(folder.parent)
    nothing = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nothing, 1)
    os.dup2(nothing, 2)
    for _ in range(50):  # the main thread may still be writing a file
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            break
        time.sleep(0.1)
    os._exit(1)


def _inspect(job: dict[str, Any], progress: Any) -> dict[str, Any]:
    from .checkfile import selector_data
    from .geometry import suggest_selectors

    part = _load(job["part"])
    selectors = [s and selector_data(s) for s in suggest_selectors(part)]
    return {
        "lower_mm": part.lower,
        "upper_mm": part.upper,
        "volume_mm3": part.volume,
        "area_mm2": part.area,
        "faces": [{**face, "selector": s} for face, s in zip(_faces(part), selectors, strict=True)],
    }


def _preview(job: dict[str, Any], progress: Any) -> dict[str, Any]:
    from .checkfile import parse_selector
    from .geometry import select_faces

    selector = parse_selector(job["selector"])
    part = _load(job["part"])
    matches = select_faces(part, selector)
    faces = _faces(part)
    png = None
    if job["image"]:
        from .preview import draw_faces

        png = draw_faces(part, set(matches))
    return {
        "face_count": len(faces),
        "faces": [faces[i] for i in matches],
        "png": base64.b64encode(png).decode("ascii") if png else None,
    }


def _check(job: dict[str, Any], progress: Any) -> dict[str, Any]:
    from .checkfile import CheckFile
    from .geometry import refuse_external_files

    part = Path(job["part"])
    refuse_external_files(part)
    file = CheckFile.parse(job["text"], job["path"], lambda _: part)
    settings = dataclasses.replace(
        file.settings,
        max_nodes=min(file.settings.max_nodes, job["max_nodes"]),
        timeout_s=min(file.settings.timeout_s, job["time_limit_s"]),
    )
    file = dataclasses.replace(file, settings=settings)
    return file.run(work_dir=Path.cwd() / "work", on_progress=progress).to_dict()


def _load(path: str) -> Any:
    from .geometry import load_step, refuse_external_files

    refuse_external_files(path)
    return load_step(path)


def _faces(part: Any) -> list[dict[str, Any]]:
    from .geometry import face_info

    return [dataclasses.asdict(face) for face in face_info(part)]


if __name__ == "__main__":
    main()
