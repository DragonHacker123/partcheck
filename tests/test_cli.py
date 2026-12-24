"""The command line: its exit codes, its output, and real runs behind both."""

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import build123d as bd
import pytest
from helpers import box, bracket, save

from partcheck import BUILTIN_MATERIALS, cli, tools
from partcheck.checkfile import CheckFile
from partcheck.geometry import distance_off, load_step, select_faces, suggest_selectors

EXAMPLE = Path(__file__).parent.parent / "examples" / "bracket.partcheck.yaml"
SPEC = """\
part: part-under-test.step
material: steel-s235
fix: {fix}
load: {{faces: right, force: [0, 0, {force}]}}
require: {{{require}}}
settings: {{max_nodes: 6000}}
"""


@pytest.fixture
def specs(tmp_path):
    """Four check files, one for each outcome."""
    for name, shape, values in (
        ("pass", box(100, 10, 5), {"fix": "left", "force": -20, "require": 'max_displacement: "<= 0.5 mm"'}),
        ("fail", box(100, 10, 5), {"fix": "left", "force": -20, "require": 'max_displacement: "<= 0.1 mm"'}),
        # The stress at a sharp internal corner has no true value to settle to.
        ("inconclusive", bracket(None), {"fix": "top", "force": -100, "require": 'safety_factor: ">= 1.5"'}),
        ("error", box(100, 10, 5), {"fix": "{radius: 3}", "force": -20, "require": 'safety_factor: ">= 2"'}),
    ):
        (tmp_path / name).mkdir()
        save(shape, tmp_path / name)
        (tmp_path / name / "a.partcheck.yaml").write_text(SPEC.format(**values))
    return {name: str(tmp_path / name / "a.partcheck.yaml") for name in cli.EXIT_CODES}


def test_the_documented_exit_codes():
    assert cli.EXIT_CODES == {"pass": 0, "fail": 1, "inconclusive": 2, "error": 3}


@pytest.mark.solver
def test_every_exit_code_from_real_runs(specs, capsys):
    for outcome, spec in specs.items():
        assert cli.main(["run", spec]) == cli.EXIT_CODES[outcome]
        assert capsys.readouterr().out.startswith(f"{spec}: {outcome.upper()}")


@pytest.mark.solver
def test_run_json_goes_on_after_an_error(specs, capsys):
    order = ["error", "fail", "pass"]
    assert cli.main(["run", "--json", *(specs[name] for name in order)]) == 3
    output = json.loads(capsys.readouterr().out)
    assert output["verdict"] == "error"
    assert [result["verdict"] for result in output["results"]] == order
    error, _, passed = output["results"]
    assert error["report"] is None and error["error"]["type"] == "SelectionError"
    assert "a.partcheck.yaml: fix[0]: no face matches radius_mm=3" in error["error"]["message"]
    assert passed["error"] is None and passed["report"]["checks"][0]["verdict"] == "pass"
    assert Path(passed["part"]).name == "part-under-test.step"


def test_json_stays_json_when_the_cad_kernel_complains(tmp_path):
    """It writes to standard output itself. A process of its own shows all that it writes."""
    (tmp_path / "part-under-test.step").write_text("garbage")
    spec = tmp_path / "a.yaml"
    spec.write_text(SPEC.format(fix="left", force=-20, require='safety_factor: ">= 2"'))
    command = [sys.executable, "-c", "import sys; from partcheck.cli import main; sys.exit(main())"]
    # This variable also turns off C's buffering, and so would hide text that is written late.
    env = {name: value for name, value in os.environ.items() if name != "PYTHONUNBUFFERED"}
    done = subprocess.run(
        [*command, "run", "--json", str(spec)], env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 3
    assert json.loads(done.stdout)["results"][0]["error"]["type"] == "GeometryError"
    assert "StepFile" in done.stderr


@pytest.mark.parametrize(
    ("outcomes", "code"),
    [
        (["pass", "pass"], 0),
        (["pass", "inconclusive"], 2),
        (["inconclusive", "fail", "pass"], 1),
        (["fail", "error", "inconclusive"], 3),
    ],
)
def test_the_worst_outcome_decides(monkeypatch, capsys, outcomes, code):
    monkeypatch.setattr(cli, "_run_one", lambda name: ({"verdict": name}, name))
    assert cli.main(["run", *outcomes]) == code
    assert f"1 {outcomes[1]}" in capsys.readouterr().out or outcomes[0] == outcomes[1]


@pytest.mark.solver
def test_the_example_as_a_user_runs_it():
    """The installed command, in a process of its own."""
    command = shutil.which("partcheck", path=str(Path(sys.executable).parent)) or shutil.which("partcheck")
    assert command is not None
    done = subprocess.run([command, "run", str(EXAMPLE)], capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PASS (aluminium-6061-t6)" in done.stdout and "first natural frequency: pass" in done.stdout


@pytest.mark.parametrize(
    "args", [[], ["fly"], ["run"], ["run", "--jsn", "a"], ["inspect"], ["materials", "x"]]
)
def test_a_wrong_command_is_an_error_not_inconclusive(args, capsys):
    """argparse would exit with 2, which here means inconclusive."""
    with pytest.raises(SystemExit) as stopped:
        cli.main(args)
    assert stopped.value.code == 3
    assert "usage:" in capsys.readouterr().err


def test_a_crash_is_an_error_not_a_fail(monkeypatch, capsys):
    """Python would exit with 1, which here means fail."""

    def crash(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "_print_table", crash)
    assert cli.main(["materials"]) == 3
    monkeypatch.setattr(CheckFile, "load", crash)
    assert cli.main(["run", "--json", "a.yaml"]) == 3
    captured = capsys.readouterr()
    assert json.loads(captured.out)["results"][0]["error"]["type"] == "RuntimeError"
    assert "boom" in captured.err


@pytest.mark.parametrize("variable", [tools.CCX_ENV_VAR, tools.GMSH_ENV_VAR])
def test_a_missing_solver_is_an_error(monkeypatch, capsys, variable):
    monkeypatch.setenv(variable, "/nowhere/program")
    assert cli.main(["run", str(EXAMPLE)]) == 3
    assert variable in capsys.readouterr().out
    assert cli.main(["doctor"]) == 3
    output = capsys.readouterr().out
    assert "PROBLEM" in output and variable in output


@pytest.mark.solver
def test_doctor_with_working_solvers(capsys):
    assert cli.main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert output.count("ok ") == 2 and "PROBLEM" not in output


@pytest.mark.solver
def test_doctor_notices_a_solver_that_gives_wrong_answers(monkeypatch, capsys):
    doctor = importlib.import_module("partcheck.doctor")
    monkeypatch.setattr(doctor, "_FORCE", 2000.0)
    real = doctor.loads.total_force_forces
    monkeypatch.setattr(
        doctor.loads, "total_force_forces", lambda m, t, force: real(m, t, (1000.0, 0.0, 0.0))
    )
    assert cli.main(["doctor"]) == 3
    assert "gives wrong answers" in capsys.readouterr().out


def test_materials(capsys):
    assert cli.main(["materials"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[1:]] == list(BUILTIN_MATERIALS)
    assert "240" in next(line for line in lines if line.startswith("aluminium-6061-t6"))


def test_inspect_lists_every_face(capsys):
    assert cli.main(["inspect", str(EXAMPLE.parent / "bracket.step")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("50 x 20 x 50 mm, from (0 0 0) to (50 20 50), volume 11086 mm3")
    rows = [line for line in lines if line[:1].isdigit()]
    assert len(rows) == 10
    hole = next(row for row in rows if "radius 4" in row)
    assert hole.split()[:3] == ["9", "cylinder", "150.8"] and "(38, 10, 3)" in hole
    assert next(row for row in rows if "(0, 0, -1)" in row).endswith("bottom")


def test_inspect_of_a_bad_part_is_an_error(tmp_path, capsys):
    assert cli.main(["inspect", str(tmp_path / "missing.step")]) == 3
    assert "STEP file not found" in capsys.readouterr().err


def test_suggested_selectors_pick_exactly_their_own_face(tmp_path):
    """Including faces whose centroid is in a hole, or closer to another face."""
    plate = bd.Box(60, 40, 5) - bd.Cylinder(8, 5) - bd.Pos(20, 0, 0) * bd.Cylinder(2, 5)
    shape = plate + bd.Pos(-20, 0, 10) * bd.Sphere(9)
    part = load_step(save(shape.solids()[0], tmp_path))
    suggestions = suggest_selectors(part)
    assert len(suggestions) >= 9 and None not in suggestions
    assert [select_faces(part, selector) for selector in suggestions] == [[i] for i in range(len(part.faces))]
    # A run must not doubt the points that inspect prints.
    points = [(i, s.nearest_mm) for i, s in enumerate(suggestions) if s.nearest_mm is not None]
    assert points and all(distance_off(part, i, point) == 0 for i, point in points)
