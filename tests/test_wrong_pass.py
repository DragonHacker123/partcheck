"""Ways that a weak part could once have passed, or could if a check were lost.

In each, the answer must be a fail, inconclusive or a clear error.
"""

import dataclasses
import re
import sys
import threading

import build123d as bd
import numpy as np
import pytest
from helpers import STEEL, at, box, clamped, save

from partcheck import (
    FaceSelector,
    Fixture,
    ForceLoad,
    PressureLoad,
    Requirements,
    SelectionError,
    Settings,
    Spec,
    SpecError,
    Verdict,
    check,
    cli,
    runner,
)
from partcheck.errors import CoarseMeshError, MeshError, PartcheckError, SolverError
from partcheck.tools import Tool

DOWN = (0, 0, -20)
FEW = Settings(max_nodes=20_000)
# Stands in for CalculiX. It writes results in the right format, made from the
# loads that it was given: STRESS and MOVE say what, and BREAK damages them.
FAKE_CCX = r"""
import re, sys
from pathlib import Path
job = sys.argv[-1]
if job == "-v":
    sys.exit(print("Version 0.0"))
model = Path("model.inp").read_text()
nodes = len(re.findall(r"^\d+,[^,]+,[^,]+,[^,]+$", model.split("*ELEMENT")[0], re.M))
total = [0.0, 0.0, 0.0]
held = set(re.findall(r"^(\d+)$", model.split("NSET=FIXED")[1].split("*MATERIAL")[0], re.M))
for node, axis, force in re.findall(r"^(\d+),(\d),(\S+)$", Path("static.inp").read_text(), re.M):
    total[int(axis) - 1] -= 0 if node in held else float(force)
STRESS, MOVE, SHIFT = 100.0, 0.1, 0
BREAK
def block(name, columns, value):
    rows = [f" -4  {name}        {columns}    1"]
    for node in range(1, nodes + 1 + SHIFT):
        rows.append(f" -1{node:10d}" + "".join(f"{v:12.5E}" for v in [value] + [0.0] * (columns - 1)))
    return rows + [" -3"]
Path("static.frd").write_text("\n".join(block("DISP", 3, MOVE) + block("STRESS", 6, STRESS)))
Path("static.dat").write_text(" total force\n\n" + " ".join(f"{t:.6E}" for t in total) + "\n")
print("Job finished")
"""


@pytest.fixture(scope="module")
def bar(tmp_path_factory):
    return save(box(100, 10, 5), tmp_path_factory.mktemp("bar"))


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Solve with FAKE_CCX, so that these run without CalculiX. Needs Gmsh."""

    def use(damage=""):
        script = tmp_path / "fake_ccx.py"
        script.write_text(FAKE_CCX.replace("BREAK", damage))
        monkeypatch.setattr(runner, "find_ccx", lambda: Tool("ccx", (sys.executable, str(script))))

    return use


STRONG = clamped("xmin", "xmax", DOWN, min_safety_factor=2, max_displacement_mm=1)


@pytest.mark.gmsh
def test_the_stand_in_solver_can_give_a_pass(bar, fake):
    """Without this, the tests below could be passing for the wrong reason."""
    fake()
    assert check(bar, STRONG, FEW).verdict is Verdict.PASS


@pytest.mark.gmsh
@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("STRESS = 0.0", "no stress or no movement"),
        ("MOVE = 0.0", "no stress or no movement"),
        ("STRESS = float('nan')", "cannot read CalculiX's STRESS result"),
        ("STRESS = float('inf')", "cannot read CalculiX's STRESS result"),
        ("SHIFT = -1", "missing or non-finite"),  # results for a smaller mesh
        ("SHIFT = 1", "cannot read CalculiX's DISP result"),  # and for a larger one
        ("total = [t / 2 for t in total]", "do not balance"),  # half of the load is lost
        ("total = [float('nan')] * 3", "wrote no reaction force"),
        ("import os; os.abort()", "exited with code"),  # crashes
        ("sys.exit(0)", "did not write static.frd"),
    ],
)
def test_solver_results_that_make_no_sense_are_errors(bar, fake, damage, message):
    fake(damage)
    with pytest.raises(SolverError, match=message):
        check(bar, STRONG, FEW)


@pytest.mark.gmsh
def test_a_solver_that_hangs_is_an_error(bar, fake):
    fake("import time; time.sleep(120)")
    with pytest.raises(SolverError, match="did not finish within 5 s"):
        check(bar, STRONG, dataclasses.replace(FEW, timeout_s=5))


@pytest.mark.gmsh
def test_a_displacement_beyond_yield_is_not_a_pass(bar, fake):
    """The part gives way, so it moves further than a linear analysis says."""
    fake("STRESS = 300.0")
    report = check(bar, clamped("xmin", "xmax", DOWN, max_displacement_mm=1), FEW)
    assert report.verdict is Verdict.INCONCLUSIVE
    assert "above yield" in report.checks[0].reason
    too_far = check(bar, clamped("xmin", "xmax", DOWN, max_displacement_mm=0.01), FEW)
    assert too_far.verdict is Verdict.FAIL


@pytest.mark.gmsh
@pytest.mark.parametrize(
    ("load", "axes"),
    [
        (ForceLoad(faces=FaceSelector(kind="plane"), force_n=DOWN), "xyz"),  # a sixth is on the clamp
        (ForceLoad(faces=at("xmin"), force_n=(0, 100, -1)), "xy"),  # nearly all of it
        (PressureLoad(faces=FaceSelector(kind="plane"), pressure_mpa=1), "x"),
    ],
)
def test_a_load_that_a_support_would_take_is_an_error(bar, fake, load, axes):
    """Less than the whole load would reach the part, with nothing to show for it."""
    fake()
    rest = Fixture(faces=at("ymin"), axes=("y", "z"))
    spec = Spec(
        material=STEEL,
        fixtures=(Fixture(faces=at("xmin"), axes=tuple(axes)), rest),
        loads=(load,),
        requirements=Requirements(min_safety_factor=1),
    )
    with pytest.raises(SpecError, match=r"loads\[0\] pushes along . on a face that is held along"):
        check(bar, spec, FEW)


@pytest.mark.gmsh
def test_a_load_along_a_smooth_support_is_fine(bar, fake):
    """It is held along x only, so a push along z does reach the part."""
    fake()
    spec = Spec(
        material=STEEL,
        fixtures=(Fixture(faces=at("xmin"), axes=("x",)), Fixture(faces=at("xmax"))),
        loads=(ForceLoad(faces=at("xmin"), force_n=DOWN),),
        requirements=Requirements(min_safety_factor=2),
    )
    assert check(bar, spec, FEW).verdict is Verdict.PASS


@pytest.mark.gmsh
def test_a_clamp_made_of_several_fixtures_is_still_a_clamp(bar, fake):
    fake()  # its peak is at node 1, a corner of the part
    split = tuple(Fixture(faces=at("xmin"), axes=(axis,)) for axis in "xyz")
    report = check(bar, dataclasses.replace(STRONG, fixtures=split), FEW)
    whole = check(bar, STRONG, FEW)
    assert [level.peak_is_on_clamp for level in report.levels] == [
        level.peak_is_on_clamp for level in whole.levels
    ]


@pytest.mark.gmsh
def test_two_checks_cannot_share_a_folder(bar, fake, tmp_path):
    """Each could read the other's results. In folders of their own, both run."""
    fake()
    started, go_on, found = threading.Event(), threading.Event(), []

    def wait(message):
        started.set()
        assert go_on.wait(60)

    first = threading.Thread(
        target=lambda: found.append(check(bar, STRONG, FEW, work_dir=tmp_path / "work", on_progress=wait))
    )
    first.start()
    try:
        assert started.wait(60)
        with pytest.raises(PartcheckError, match="another check is using"):
            check(bar, STRONG, FEW, work_dir=tmp_path / "work")
        assert check(bar, STRONG, FEW, work_dir=tmp_path / "other").verdict is Verdict.PASS
    finally:
        go_on.set()
        first.join()
    assert found[0].verdict is Verdict.PASS
    assert check(bar, STRONG, FEW, work_dir=tmp_path / "work").verdict is Verdict.PASS  # free again


@pytest.mark.gmsh
def test_gmsh_that_hangs_or_crashes_is_an_error(bar, fake, tmp_path, monkeypatch):
    fake()
    for code, message in (
        ("import time; time.sleep(60)", "did not finish"),
        ("raise SystemExit(3)", "code 3"),
    ):
        (tmp_path / "gmsh.py").write_text(code)
        tool = Tool("gmsh", (sys.executable, str(tmp_path / "gmsh.py")))
        monkeypatch.setattr(runner, "find_gmsh", lambda tool=tool: tool)
        with pytest.raises(MeshError, match=message):
            check(bar, STRONG, dataclasses.replace(FEW, timeout_s=3))


def test_a_cancelled_run_gives_no_verdict(monkeypatch, capsys):
    def cancel(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_one", cancel)
    for args in (["run", "x.yaml"], ["run", "--json", "x.yaml"]):
        assert cli.main(args) == cli.EXIT_CODES["error"]
        out, err = capsys.readouterr()
        assert out == "" and "cancelled, no verdict" in err


@pytest.mark.gmsh
def test_one_point_in_the_wrong_unit_is_an_error(bar, fake):
    """In metres instead of mm, it is closest to a face that was not meant."""
    fake()
    spec = clamped("xmin", "xmax", DOWN, max_displacement_mm=5)
    in_metres = ForceLoad(faces=FaceSelector(nearest_mm=(0.1, 0.005, 0.0025)), force_n=DOWN)
    with pytest.raises(SelectionError, match="not on a face"):
        check(bar, dataclasses.replace(spec, loads=(in_metres,)))


# From here on with the real CalculiX.


@pytest.mark.solver
def test_folders_with_spaces_and_accents(tmp_path):
    folder = tmp_path / "pièces à tester (été)"
    folder.mkdir()
    report = check(save(box(100, 10, 5), folder), STRONG, FEW, work_dir=folder / "résultats 1")
    assert report.levels[-1].max_displacement_mm == pytest.approx(0.303, rel=0.02)


@pytest.mark.solver
def test_checks_side_by_side_do_not_mix(tmp_path):
    """Four at once, each with a load of its own."""
    path, found = save(box(100, 10, 5), tmp_path), {}

    def run(force):
        found[force] = check(path, clamped("xmin", "xmax", (0, 0, -force), max_displacement_mm=9), FEW)

    threads = [threading.Thread(target=run, args=(force,)) for force in (10, 20, 30, 40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    per_newton = [found[force].levels[-1].max_displacement_mm / force for force in (10, 20, 30, 40)]
    assert np.ptp(per_newton) < 1e-4 * per_newton[0]
    assert per_newton[0] == pytest.approx(0.303 / 20, rel=0.02)


@pytest.mark.solver
@pytest.mark.parametrize("safety", [0.9, 0.97, 1.03, 1.1])
def test_no_pass_close_to_the_limit_unless_the_part_is_strong_enough(tmp_path, safety):
    """A bar in even tension, whose true safety factor is known exactly."""
    force = STEEL.yield_strength_mpa * 200 / safety
    spec = Spec(
        material=STEEL,
        fixtures=tuple(Fixture(faces=at(f"{axis}min"), axes=(axis,)) for axis in "xyz"),
        loads=(ForceLoad(faces=at("xmax"), force_n=(force, 0, 0)),),
        requirements=Requirements(min_safety_factor=1),
    )
    report = check(save(box(40, 20, 10), tmp_path), spec, FEW)
    assert report.verdict is (Verdict.PASS if safety > 1 else Verdict.FAIL)
    assert re.search(r"part: 40 x 20 x 10 mm", str(report))


@pytest.mark.gmsh
@pytest.mark.parametrize("bad", [1, 2, 3])
def test_a_mesh_too_coarse_to_use_is_left_out(bar, fake, monkeypatch, bad):
    """A finer one may be fine. An unusable mesh never counts as one of the three."""
    fake()
    sizes = []
    real = runner.mesh_part

    def mesh_part(part, faces, edges, size, *rest):
        sizes.append(size)
        if len(sizes) <= bad:
            raise CoarseMeshError("the mesh contains inverted elements")
        return real(part, faces, edges, size, *rest)

    monkeypatch.setattr(runner, "mesh_part", mesh_part)
    if bad == 3:
        with pytest.raises(MeshError, match="inverted"):
            check(bar, STRONG, FEW)
        assert len(sizes) == 3
    else:
        report = check(bar, STRONG)
        assert report.verdict is Verdict.PASS and len(report.levels) == 3
        assert [level.size_mm for level in report.levels] == sizes[bad:]


@pytest.mark.gmsh
def test_a_solid_that_crosses_itself_is_an_error(fake, tmp_path):
    """The CAD kernel calls this one valid, with a volume of 500. Gmsh cannot fill it."""
    fake()
    lopsided = bd.Face(bd.Wire.make_polygon([(0, 0), (10, 10), (10, 0), (0, 30)]))
    part = save(bd.Solid.extrude(lopsided, bd.Vector(0, 0, 5)), tmp_path)
    with pytest.raises(MeshError):
        check(part, clamped("zmin", "zmax", DOWN, min_safety_factor=1), FEW)
