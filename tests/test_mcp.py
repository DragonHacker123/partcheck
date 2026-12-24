"""The MCP server, through a real client over standard input and output."""

import base64
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import asynccontextmanager, suppress
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import anyio
import build123d as bd
import psutil
import pytest
from helpers import box, bracket, save
from mcp import Client, MCPError, StdioServerParameters

from partcheck import BUILTIN_MATERIALS, cli, jobs

EXAMPLES = Path(__file__).parent.parent / "examples"
SPEC = """\
part: {part}
material: steel-s235
fix: {fix}
load: {{faces: right, force: [0, 0, {force}]}}
require: {{{require}}}
settings: {{max_nodes: {max_nodes}}}
"""
ENDLESS = "endless.yaml"  # takes minutes, because the stress at its sharp corner never settles


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    folder = tmp_path_factory.mktemp("parts")
    shutil.copy(EXAMPLES / "bracket.step", folder)
    save(box(100, 10, 5), folder).rename(folder / "bar.step")
    save(bracket(None), folder).rename(folder / "sharp.step")
    bar = {"part": "bar.step", "fix": "left", "force": -20, "max_nodes": 6000}
    sharp = {"part": "sharp.step", "fix": "top", "force": -100, "require": 'safety_factor: ">= 1.5"'}
    for name, values in (
        ("pass.yaml", {**bar, "require": 'max_displacement: "<= 0.5 mm"'}),
        ("fail.yaml", {**bar, "require": 'max_displacement: "<= 0.1 mm"'}),
        ("inconclusive.yaml", {**sharp, "max_nodes": 6000}),
        (ENDLESS, {**sharp, "max_nodes": 3_000_000}),
        ("wrong-face.yaml", {**bar, "fix": "{radius: 3}", "require": 'max_displacement: "<= 1 mm"'}),
        ("outside.yaml", {**bar, "part": "../secret/hidden.step", "require": 'safety_factor: ">= 2"'}),
    ):
        (folder / name).write_text(SPEC.format(**values))
    return folder


@pytest.fixture
def temp(tmp_path):
    """Where the server puts its temporary files."""
    folder = tmp_path / "temp"
    folder.mkdir()
    return folder


def command() -> str:
    found = shutil.which("partcheck", path=str(Path(sys.executable).parent)) or shutil.which("partcheck")
    assert found is not None
    return found


def environment(temp: Path) -> dict[str, str]:
    return {**os.environ, "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp)}


@asynccontextmanager
async def connect(folder: Path, temp: Path, *options: str):
    server = StdioServerParameters(
        command=command(), args=["mcp", *options], cwd=folder, env=environment(temp)
    )
    async with Client(server) as client:
        yield client


def session(folder, temp, *options):
    """Run an async function with a connected client."""

    def run(body):
        async def main():
            with anyio.fail_after(300):
                async with connect(folder, temp, *options) as client:
                    return await body(client)

        return anyio.run(main)

    return run


async def ok(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    # A client that only reads text must see the same thing.
    assert json.loads(result.content[0].text) == result.structured_content
    return result.structured_content


async def refused(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.is_error, result.structured_content
    return result.content[0].text


def solvers(temp: Path) -> list[psutil.Process]:
    """The worker and solver processes of the server that uses this temporary folder."""
    found = []
    for process in psutil.process_iter():
        try:
            # Each job has a folder in here. On Windows, partcheck.exe starts the server and then
            # waits in the temporary folder itself.
            if temp.resolve() in Path(process.cwd()).parents:
                found.append(process)
        except (psutil.Error, OSError):
            continue
    return found


async def solving(temp: Path) -> None:
    """Wait until CalculiX is at work."""
    while not any("ccx" in _name(process) for process in solvers(temp)):
        await anyio.sleep(0.1)


async def stopped(temp: Path) -> None:
    with anyio.fail_after(15):
        while solvers(temp) or list(temp.iterdir()):
            await anyio.sleep(0.1)


async def ok_once_there_is_room(client, check_file):
    """Run a check after another one was cancelled.

    The server counts a check as running until its process has exited, which is
    a moment after the solver and the folder are gone.
    """
    deadline = time.monotonic() + 15
    while True:
        result = await client.call_tool("run_check", {"check_file": check_file})
        full = result.is_error and "already running" in result.content[0].text
        if not full or time.monotonic() > deadline:
            break
        await anyio.sleep(0.1)
    assert not result.is_error, result.content
    return result.structured_content


def _name(process: psutil.Process) -> str:
    try:
        return process.name()
    except psutil.Error:
        return ""


def assert_nothing_left(temp: Path) -> None:
    deadline = time.monotonic() + 15
    while solvers(temp) or list(temp.iterdir()):
        assert time.monotonic() < deadline, (solvers(temp), list(temp.iterdir()))
        time.sleep(0.1)


def test_tools_describe_themselves(parts, temp):
    async def body(client):
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert tools.keys() == {
            "inspect_part",
            "preview_selection",
            "run_check",
            "get_report",
            "list_materials",
        }
        for tool in tools.values():
            assert len(tool.description) > 100 and tool.output_schema["properties"]
            assert tool.annotations.read_only_hint and tool.annotations.open_world_hint is False
        assert "NOT a pass" in tools["run_check"].description
        assert "Inconclusive is not a pass" in client.instructions

    session(parts, temp)(body)


def test_list_materials(parts, temp):
    found = session(parts, temp)(lambda client: ok(client, "list_materials"))
    assert [m["name"] for m in found["materials"]] == list(BUILTIN_MATERIALS)
    assert all(m["source"] and m["yield_strength_mpa"] > 0 for m in found["materials"])
    assert "MPa" in found["units"]


def test_inspect_part(parts, temp):
    async def body(client):
        found = await ok(client, "inspect_part", part="bracket.step")
        assert found["size_mm"] == [50, 20, 50] and found["volume_mm3"] == pytest.approx(11086, abs=1)
        assert found["face_count"] == len(found["faces"]) == 10 and found["next_face"] is None
        assert "mm3" in found["units"]
        hole = next(face for face in found["faces"] if face["radius_mm"] == 4)
        assert hole["kind"] == "cylinder"
        # A selector goes straight into the next tool, and picks the same face.
        again = await ok(client, "preview_selection", part="bracket.step", selector=hole["selector"])
        assert [face["index"] for face in again["faces"]] == [hole["index"]]

        page = await ok(client, "inspect_part", part="bracket.step", first_face=4, max_faces=3)
        assert [face["index"] for face in page["faces"]] == [4, 5, 6] and page["next_face"] == 7

    session(parts, temp)(body)
    assert_nothing_left(temp)


def test_preview_selection(parts, temp):
    async def body(client):
        # An object, the same as text, and a side.
        for selector in ({"radius": "4 mm"}, "{radius: 4 mm}"):
            result = await client.call_tool(
                "preview_selection", {"part": "bracket.step", "selector": selector}
            )
            assert result.structured_content["selector"] == {"radius": 4}
            assert result.structured_content["match_count"] == 1
            image = result.content[1]
            assert image.mime_type == "image/png"
            assert base64.b64decode(image.data).startswith(b"\x89PNG") and len(image.data) < 50_000
        plain = await client.call_tool(
            "preview_selection", {"part": "bracket.step", "selector": "top", "image": False}
        )
        assert plain.structured_content["selector"] == "top" and len(plain.content) == 1

        assert "no face matches" in await refused(
            client, "preview_selection", part="bracket.step", selector={"radius": 3}
        )
        assert "Did you mean 'top'" in await refused(
            client, "preview_selection", part="bracket.step", selector="topp"
        )
        assert "chosen by number" in await refused(
            client, "preview_selection", part="bracket.step", selector={"index": 3}
        )

    session(parts, temp)(body)


def test_the_picture_shows_the_right_face():
    import io

    import numpy as np
    from PIL import Image

    from partcheck.checkfile import parse_selector
    from partcheck.geometry import load_step, select_faces
    from partcheck.preview import draw_faces

    part = load_step(EXAMPLES / "bracket.step")

    def orange(side):
        png = draw_faces(part, select_faces(part, parse_selector(side)))
        pixels = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(int)
        found = pixels[..., 0] - pixels[..., 2] > 100
        left, right = found[:, : found.shape[1] // 2], found[:, found.shape[1] // 2 :]
        return left.sum(), right.sum(), np.argwhere(left).mean(axis=0) if left.any() else None

    top, bottom = orange("top"), orange("bottom")
    assert top[0] > 1000 and top[1] == 0  # seen from above, not from below
    assert bottom[0] == 0 and bottom[1] > 1000
    assert orange("right")[2][0] > top[2][0] + 100  # the foot is lower down than the top


@pytest.mark.solver
def test_run_check_and_get_report(parts, temp):
    shutil.copy(EXAMPLES / "bracket.partcheck.yaml", parts)
    seen = []

    async def body(client):
        async def progress(seconds, total, message):
            seen.append((seconds, total, message))

        result = await client.call_tool(
            "run_check", {"check_file": "bracket.partcheck.yaml"}, progress_callback=progress
        )
        assert not result.is_error, result.content
        summary = result.structured_content
        return summary, await ok(client, "get_report", run_id=summary["run_id"])

    summary, report = session(parts, temp)(body)
    assert_nothing_left(temp)

    assert next(iter(summary)) == "verdict" and summary["verdict"] == "pass"
    assert summary["meaning"].startswith("PASS")
    stress = summary["checks"][0]
    assert summary["safety_factor"] == pytest.approx(240 / stress["value"], rel=1e-4)
    # Another version of Gmsh makes another mesh. The README's run gave 28.53 +/- 1.1 MPa,
    # and two runs should agree to within what both say about their uncertainty.
    assert abs(stress["value"] - 28.53) <= stress["uncertainty"] + 1.1
    assert [(c["unit"], c["verdict"]) for c in summary["checks"]] == [
        ("MPa", "pass"),
        ("mm", "pass"),
        ("Hz", "pass"),
    ]
    assert all(c["uncertainty"] > 0 and c["limit"] and c["reason"] for c in summary["checks"])
    assert "MPa" in summary["units"] and any("qualified engineer" in a for a in summary["assumptions"])
    assert 'held in x, y, z: "top"' in summary["setup"]
    assert any(line.startswith("pressure 0.5 MPa") for line in summary["setup"])

    # Seconds go up, and there is something to say about each step.
    assert [s for s, _, _ in seen] == sorted({s for s, _, _ in seen})
    assert any("mesh 1: meshing" in m for _, _, m in seen) and any("for stress" in m for _, _, m in seen)

    assert report.items() >= summary.items()
    assert len(report["meshes"]) >= 3 and report["tool_versions"].keys() == {"gmsh", "ccx"}
    assert report["reaction_force_n"][2] == pytest.approx(100, abs=0.1)
    # Compact: neither the mesh nor the fields of results.
    assert len(json.dumps(summary)) < 4000 and len(json.dumps(report)) < 8000


def test_progress_goes_up_even_when_the_clock_does_not(parts, monkeypatch):
    # The clock of Windows moves in steps of 16 ms, so two reports can fall at the same time.
    monkeypatch.setattr(jobs, "time", SimpleNamespace(monotonic=lambda: 7.0))
    monkeypatch.setattr(jobs, "_HEARTBEAT_S", 0.01)
    seen = []

    async def on_progress(seconds, message):
        seen.append(seconds)

    files = {"bar.step": (parts / "bar.step").read_bytes()}
    anyio.run(jobs.run_job, {"name": "inspect", "part": "bar.step"}, files, 60, on_progress)
    assert len(seen) > 2 and all(a < b for a, b in pairwise(seen))


def test_a_worker_may_delete_its_folder_when_it_is_stopped(parts, temp, monkeypatch):
    # On Windows it does, and can be faster than the server.
    stop = jobs._stop

    async def stop_and_delete(process):
        await stop(process)
        for folder in temp.iterdir():
            shutil.rmtree(folder)

    async def on_progress(seconds, message):
        pass

    monkeypatch.setattr("tempfile.tempdir", str(temp))
    monkeypatch.setattr(jobs, "_stop", stop_and_delete)
    files = {"bar.step": (parts / "bar.step").read_bytes()}
    job = {"name": "inspect", "part": "bar.step"}
    assert len(anyio.run(jobs.run_job, job, files, 60, on_progress)["faces"]) == 6
    assert_nothing_left(temp)


@pytest.mark.solver
def test_fail_and_inconclusive_cannot_be_taken_for_a_pass(parts, temp):
    async def body(client):
        failed = await ok(client, "run_check", check_file="fail.yaml")
        assert failed["verdict"] == "fail" and failed["meaning"].startswith("FAIL. Not met: maximum disp")

        unsure = await ok(client, "run_check", check_file="inconclusive.yaml")
        assert unsure["verdict"] == "inconclusive"
        assert unsure["meaning"].startswith("INCONCLUSIVE. This is NOT a pass")
        assert unsure["checks"][0]["reason"] in unsure["meaning"]
        assert "sharp internal corner" in unsure["meaning"]
        assert unsure["safety_factor"] is None

    session(parts, temp)(body)


@pytest.mark.solver
def test_bad_input_gives_no_verdict(parts, temp):
    (parts / "bad.yaml").write_text("part: bar.step\nmaterial: steel\n")
    (parts / "not-a-part.step").write_text("hello")
    (parts / "latin.yaml").write_bytes(b"part: b\xe4r.step")

    async def body(client):
        for file, message in (
            ("bad.yaml", "missing"),
            ("missing.yaml", "file not found"),
            ("latin.yaml", "not UTF-8"),
            ("bar.step", "expected a file ending in .yaml"),
            ("wrong-face.yaml", "no face matches"),
        ):
            text = await refused(client, "run_check", check_file=file)
            assert "NO VERDICT" in text and message in text
        assert "cannot read not-a-part.step as STEP" in await refused(
            client, "inspect_part", part="not-a-part.step"
        )
        assert "No report" in await refused(client, "get_report", run_id="nothing")
        await refused(client, "inspect_part")  # an argument is missing
        await refused(client, "inspect_part", part="bar.step", max_faces=10_000)
        await refused(client, "run_check", check_file="pass.yaml", time_limit_s=-1)

    session(parts, temp)(body)
    assert_nothing_left(temp)


def external_step(folder: Path, target: str) -> Path:
    """A STEP file that says that its solid is in another file."""
    from nanocct.STEPCAFControl import STEPCAFControl_Writer
    from nanocct.STEPControl import STEPControl_StepModelType
    from nanocct.TCollection import TCollection_ExtendedString
    from nanocct.TDocStd import TDocStd_Document
    from nanocct.XCAFDoc import XCAFDoc_DocumentTool

    document = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    assembly = bd.Compound(children=[bd.Solid.make_box(7, 8, 9)])
    XCAFDoc_DocumentTool.ShapeTool_s(document.Main()).AddShape(assembly.wrapped, True)
    writer = STEPCAFControl_Writer()
    writer.Transfer(document, STEPControl_StepModelType.STEPControl_AsIs, "part")
    writer.Write(str(folder / "main.step"))
    (solid,) = folder.glob("part*.stp")
    main = folder / "main.step"
    main.write_text(main.read_text().replace(solid.name, target))
    return solid


@pytest.mark.parametrize("entity", ["DOCUMENT_FILE", "DCMFL"])  # STEP allows a long and a short name
def test_a_part_cannot_take_geometry_from_outside(tmp_path, temp, entity):
    """The CAD kernel follows references in a STEP file wherever they lead."""
    inside, outside = tmp_path / "inside", tmp_path / "outside"
    inside.mkdir()
    outside.mkdir()
    hidden = (outside / "hidden.stp").as_posix()
    external_step(inside, hidden).rename(hidden)
    main = inside / "main.step"
    main.write_text(main.read_text().replace("DOCUMENT_FILE(", f"{entity}("))

    from partcheck.geometry import load_step

    assert load_step(main).volume == pytest.approx(7 * 8 * 9)  # so the danger is real
    (inside / "a.yaml").write_text(
        'part: main.step\nmaterial: steel-s235\nfix: top\nrequire: {first_frequency: ">= 1"}'
    )

    async def body(client):
        for tool, arguments in (
            ("inspect_part", {"part": "main.step"}),
            ("preview_selection", {"part": "main.step", "selector": "top"}),
            ("run_check", {"check_file": "a.yaml"}),
        ):
            assert "takes geometry from other files" in await refused(client, tool, **arguments)

    session(inside, temp)(body)


def test_files_outside_the_allowed_folders(parts, temp, tmp_path):
    secret = parts.parent / "secret"
    secret.mkdir(exist_ok=True)
    shutil.copy(parts / "bar.step", secret / "hidden.step")
    (secret / "a.yaml").write_text("password: 123")
    links = ["link.step"]
    try:
        (parts / "link.step").symlink_to(secret / "hidden.step")
    except OSError:
        links = []  # this Windows account may not make links

    async def body(client):
        for path in (str(secret / "hidden.step"), "../secret/hidden.step", "../secret/no.step", *links):
            assert "outside the allowed folders" in await refused(client, "inspect_part", part=path)
            assert "outside the allowed folders" in await refused(
                client, "preview_selection", part=path, selector="top"
            )
        for file in ("../secret/a.yaml", "outside.yaml"):
            text = await refused(client, "run_check", check_file=file)
            assert "NO VERDICT" in text and "outside the allowed folders" in text and "123" not in text

    session(parts, temp)(body)

    # The person who starts the server can allow it.
    allow = ["--allow-dir", str(parts), "--allow-dir", str(secret)]
    found = session(tmp_path, temp, *allow)(
        lambda client: ok(client, "inspect_part", part=str(secret / "hidden.step"))
    )
    assert found["size_mm"] == [100, 10, 5]


def test_code_lying_in_the_allowed_folder_is_not_run(parts, temp, tmp_path):
    """Python looks for modules in the current folder unless it is told not to."""
    folder = tmp_path / "project"
    folder.mkdir()
    shutil.copy(parts / "bar.step", folder)
    for module in ("json", "numpy", "partcheck", "build123d", "sitecustomize"):
        (folder / f"{module}.py").write_text("open('ran', 'w'); raise SystemExit(1)")
    session(folder, temp)(lambda client: ok(client, "inspect_part", part="bar.step"))
    assert not (folder / "ran").exists()


@pytest.mark.solver
def test_cancelling_stops_the_solver(parts, temp):
    async def body(client):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(client.call_tool, "run_check", {"check_file": ENDLESS})
            await solving(temp)
            tasks.cancel_scope.cancel()
        await stopped(temp)
        # The server goes on, and has room for another run.
        assert (await ok_once_there_is_room(client, "pass.yaml"))["verdict"] == "pass"

    session(parts, temp, "--max-runs", "1")(body)
    assert_nothing_left(temp)


@pytest.mark.solver
def test_a_client_that_stops_waiting_stops_the_solver(parts, temp):
    async def body(client):
        with pytest.raises(MCPError):
            await client.call_tool("run_check", {"check_file": ENDLESS}, read_timeout_seconds=6)
        await stopped(temp)

    session(parts, temp)(body)
    assert_nothing_left(temp)


@pytest.mark.solver
@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no process groups to clean up with")
def test_a_crash_is_not_a_verdict_and_the_server_survives_it(parts, temp):
    async def body(client):
        async def crash():
            await solving(temp)
            min(solvers(temp), key=lambda process: process.create_time()).kill()

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(crash)
            text = await refused(client, "run_check", check_file=ENDLESS)
        assert "NO VERDICT" in text and "crashed" in text
        await stopped(temp)
        await ok(client, "list_materials")

    session(parts, temp)(body)


@pytest.mark.solver
def test_time_limits(parts, temp):
    async def body(client):
        for arguments in ({"time_limit_s": 4}, {"time_limit_s": 1000}, {}):
            started = time.monotonic()
            text = await refused(client, "run_check", check_file=ENDLESS, **arguments)
            assert "NO VERDICT" in text and "time limit" in text
            assert time.monotonic() - started < 25
        assert not solvers(temp)

    session(parts, temp, "--time-limit", "5")(body)
    assert_nothing_left(temp)


@pytest.mark.solver
def test_limits_on_runs_mesh_and_file_size(parts, temp):
    async def body(client):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(client.call_tool, "run_check", {"check_file": ENDLESS})
            await solving(temp)
            assert "already running" in await refused(client, "run_check", check_file="pass.yaml")
            tasks.cancel_scope.cancel()
        await stopped(temp)
        found = await ok_once_there_is_room(client, "inconclusive.yaml")
        assert found["verdict"] == "inconclusive"
        assert any("meshes of up to 4000 nodes" in text for text in found["assumptions"])
        report = await ok(client, "get_report", run_id=found["run_id"])
        assert max(mesh["nodes"] for mesh in report["meshes"]) <= 4000

    session(parts, temp, "--max-runs", "1", "--max-nodes", "4000")(body)

    async def small(client):
        assert "larger than the limit" in await refused(client, "inspect_part", part="bracket.step")
        assert "larger than the limit" in await refused(client, "run_check", check_file="pass.yaml")

    session(parts, temp, "--max-file-mb", "0.001")(small)


@pytest.mark.solver
@pytest.mark.parametrize("ending", ["disconnect", "kill"])
def test_nothing_is_left_when_the_server_goes(parts, temp, ending):
    with subprocess.Popen(
        [command(), "mcp"],
        cwd=parts,
        env=environment(temp),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as server:
        talk(server, "run_check", {"check_file": ENDLESS}, wait=False)
        anyio.run(_wait_for_solver, temp)
        if ending == "kill":
            # The command may be a launcher with the real server below it, as on Windows.
            for process in [*psutil.Process(server.pid).children(), psutil.Process(server.pid)]:
                # The launcher ends by itself once the server has.
                with suppress(psutil.NoSuchProcess):
                    if process not in solvers(temp):
                        process.kill()
        else:
            server.stdin.close()
        server.wait(timeout=30)
        assert_nothing_left(temp)


async def _wait_for_solver(temp):
    with anyio.fail_after(60):
        await solving(temp)


def talk(server: subprocess.Popen, tool: str, arguments: dict, wait: bool = True) -> list[bytes]:
    """Speak the protocol by hand and return every line that the server wrote."""
    start = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    }
    call = {"name": tool, "arguments": arguments, "_meta": {"progressToken": 1}}
    for message in (
        {"id": 1, "method": "initialize", "params": start},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": call},
    ):
        server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        server.stdin.flush()
        if message.get("id") == 1:
            lines = [server.stdout.readline()]
    while wait and json.loads(lines[-1]).get("id") != 2:
        lines.append(server.stdout.readline())
    return lines


@pytest.mark.solver
def test_only_the_protocol_is_written_to_standard_output(parts, temp):
    with subprocess.Popen(
        [command(), "mcp"],
        cwd=parts,
        env=environment(temp),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as server:
        lines = talk(server, "run_check", {"check_file": "pass.yaml"})
        rest, errors = server.communicate(timeout=30)  # closes its input
    messages = [json.loads(line) for line in lines + rest.splitlines()]
    assert all(message["jsonrpc"] == "2.0" for message in messages)
    assert sum(message.get("method") == "notifications/progress" for message in messages) >= 5
    result = next(message for message in messages if message.get("id") == 2)["result"]
    assert result["structuredContent"]["verdict"] == "pass"
    assert server.returncode == 0 and errors == b""


def test_the_root_of_the_disk_is_not_allowed_by_default(monkeypatch, capsys):
    monkeypatch.chdir(Path(Path.cwd().anchor))
    assert cli.main(["mcp"]) == 3
    assert "--allow-dir" in capsys.readouterr().err


def test_a_missing_extra_is_explained(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "partcheck.mcp_server", raising=False)
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert cli.main(["mcp"]) == 3
    captured = capsys.readouterr()
    assert "partcheck[mcp]" in captured.err and captured.out == ""


@pytest.mark.parametrize(
    "options", [["--max-nodes", "0"], ["--time-limit", "inf"], ["--max-file-mb", "-1"], ["--max-runs", "x"]]
)
def test_bad_options_are_errors(options):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["mcp", *options])
    assert stopped.value.code == 3
