"""The whole pipeline on real parts, and the meshing and loading inside it."""

import dataclasses
import itertools
import json
import math

import build123d as bd
import numpy as np
import pytest
from helpers import STEEL, at, box, bracket, clamped, mesh_all_faces, save

from partcheck import (
    FaceSelector,
    Fixture,
    ForceLoad,
    MeshError,
    PressureLoad,
    Requirements,
    SelectionError,
    Settings,
    Spec,
    SpecError,
    Verdict,
    ccx,
    check,
    loads,
)
from partcheck.geometry import load_step
from partcheck.loads import pressure_forces
from partcheck.tools import find_ccx, find_gmsh

pytestmark = pytest.mark.solver

DOWN = (0.0, 0.0, -20.0)


@pytest.fixture(scope="module")
def bar(tmp_path_factory):
    """100 x 10 x 5 mm. Clamped and loaded with DOWN, it bends 0.303 mm at 47 MPa."""
    return save(box(100, 10, 5), tmp_path_factory.mktemp("bar"))


def test_pass_with_the_numbers_behind_it(bar, tmp_path):
    spec = clamped("xmin", "xmax", DOWN, min_safety_factor=2, max_displacement_mm=0.5, min_frequency_hz=300)
    report = check(bar, spec, work_dir=tmp_path / "work")
    assert report.verdict is Verdict.PASS
    assert [c.verdict for c in report.checks] == [Verdict.PASS] * 3
    assert report.safety_factor == pytest.approx(235 / report.checks[0].value)
    assert report.applied_force_n == pytest.approx(DOWN)
    assert report.reaction_force_n == pytest.approx((0, 0, 20), abs=1e-3)
    assert report.tool_versions.keys() == {"gmsh", "ccx"} and "unknown" not in report.tool_versions.values()
    nodes = [level.nodes for level in report.levels]
    assert len(nodes) >= 3 and all(b > 1.4 * a for a, b in itertools.pairwise(nodes))
    assert json.loads(json.dumps(report.to_dict(), allow_nan=False))["verdict"] == "pass"
    assert str(report).startswith("PASS")
    assert (tmp_path / "work" / "mesh-1" / "static.inp").is_file()


@pytest.mark.parametrize(
    ("requirement", "expected"),
    [
        ({"min_safety_factor": 10}, Verdict.FAIL),
        ({"max_displacement_mm": 0.1}, Verdict.FAIL),
        ({"min_frequency_hz": 1000}, Verdict.FAIL),
        ({"max_displacement_mm": 0.303}, Verdict.INCONCLUSIVE),  # too close to call
    ],
)
def test_requirements_that_are_not_met(bar, requirement, expected):
    assert check(bar, clamped("xmin", "xmax", DOWN, **requirement)).verdict is expected


def test_a_sharp_corner_is_inconclusive_and_its_fillet_is_not(tmp_path):
    """The stress at a sharp internal corner has no true value to settle to."""
    spec = clamped("zmax", "xmax", (0, 0, -100), min_safety_factor=1.5)
    sharp = check(save(bracket(None), tmp_path), spec, Settings(max_nodes=15_000))
    assert sharp.verdict is Verdict.INCONCLUSIVE
    peaks = [level.peak_von_mises_mpa for level in sharp.levels]
    assert len(peaks) >= 4 and peaks == sorted(peaks)
    assert "fillet" in sharp.checks[0].reason

    filleted = check(save(bracket(4), tmp_path), spec, Settings(max_nodes=60_000))
    assert filleted.verdict is Verdict.PASS


def test_coarse_meshes_cannot_agree_to_miss_a_sharp_corner(tmp_path):
    """A bracket that once passed by mistake.

    With elements of one size throughout, its first three meshes give 85.4, 86.0
    and 86.0 MPa. They look settled, but only because all of them miss the corner.
    """
    spec = clamped("zmax", "xmax", (0, 0, -100), min_safety_factor=1.01)
    shape = bracket(None, length=42, width=18, thickness=4, height=55)
    report = check(save(shape, tmp_path), spec, Settings(max_nodes=10_000))
    assert report.verdict is Verdict.INCONCLUSIVE


def test_a_definite_failure_outweighs_a_stress_that_does_not_settle(tmp_path):
    spec = clamped("zmax", "xmax", (0, 0, -100), min_safety_factor=1.5, max_displacement_mm=0.001)
    report = check(save(bracket(None), tmp_path), spec, Settings(max_nodes=5_000))
    assert [c.verdict for c in report.checks] == [Verdict.INCONCLUSIVE, Verdict.FAIL]
    assert report.verdict is Verdict.FAIL


def test_too_few_meshes_is_inconclusive(bar):
    report = check(bar, clamped("xmin", "xmax", DOWN, min_safety_factor=1), Settings(max_nodes=1_000))
    assert report.verdict is Verdict.INCONCLUSIVE
    assert len(report.levels) < 3
    assert report.checks[0].uncertainty == math.inf
    json.dumps(report.to_dict(), allow_nan=False)
    with pytest.raises(MeshError, match="even the first mesh"):
        check(bar, clamped("xmin", "xmax", DOWN, min_safety_factor=1), Settings(max_nodes=100))


def test_size_requests_reach_gmsh(bar, tmp_path):
    """Gmsh ignores large sizes unless told twice, which makes meshes identical."""
    part, gmsh = load_step(bar), find_gmsh()
    counts = [len(mesh_all_faces(part, gmsh, tmp_path, size).nodes) for size in (20, 10, 5)]
    assert counts[0] < counts[1] < counts[2]


def test_meshes_that_are_nearly_the_same_do_not_count(bar):
    """Sizes far larger than the part all give the coarsest mesh there is."""
    spec = clamped("xmin", "xmax", DOWN, max_displacement_mm=0.5)
    report = check(bar, spec, Settings(first_size_mm=1000))
    nodes = [level.nodes for level in report.levels]
    assert len(nodes) >= 3 and all(b >= 1.4 * a for a, b in itertools.pairwise(nodes))


def test_the_result_does_not_depend_on_step_units(tmp_path, bar):
    spec = clamped("xmin", "xmax", DOWN, max_displacement_mm=0.5)
    inches = check(save(box(100, 10, 5), tmp_path, unit=bd.Unit.IN), spec)
    # The same numbers in inches: 25.4 times the size, so 1/25.4 of the deflection.
    millimetres = check(bar, spec)
    ratio = millimetres.levels[-1].max_displacement_mm / inches.levels[-1].max_displacement_mm
    assert ratio == pytest.approx(25.4, rel=0.001)


def test_problems_with_no_solution_are_errors(bar):
    rollers = Spec(
        material=STEEL,
        fixtures=(Fixture(faces=at("xmin"), axes=("x",)),),
        loads=(ForceLoad(faces=at("xmax"), force_n=DOWN),),
        requirements=Requirements(max_displacement_mm=1),
    )
    with pytest.raises(SpecError, match="free to move in 3 way"):
        check(bar, rollers)
    with pytest.raises(SpecError, match=r"loads\[0\] acts only on fixed faces"):
        check(bar, clamped("xmin", "xmin", DOWN, max_displacement_mm=1))


def test_warnings(bar):
    yielding = check(bar, clamped("xmin", "xmax", (0, 0, -200), max_displacement_mm=100))
    assert any("above yield" in warning for warning in yielding.warnings)
    assert yielding.verdict is Verdict.INCONCLUSIVE  # it used to pass
    assert not any("clamp" in warning for warning in yielding.warnings)
    unused = check(bar, clamped("xmin", "xmax", DOWN, min_frequency_hz=1))
    assert any("not used" in warning for warning in unused.warnings)


def test_a_stress_that_did_not_settle_gives_no_safety_factor(tmp_path):
    """Even in a pass, when only the displacement was asked about."""
    part = save(bracket(None), tmp_path)
    report = check(
        part, clamped("zmax", "xmax", (0, 0, -100), max_displacement_mm=5), Settings(max_nodes=20_000)
    )
    assert report.verdict is Verdict.PASS and report.levels[-1].peak_von_mises_mpa > 0
    assert report.safety_factor is None and report.to_dict()["safety_factor"] is None
    assert "safety factor: unknown" in str(report)


def test_the_report_names_the_faces_and_doubts_a_point_that_is_not_on_one(bar):
    def run(point):
        load = ForceLoad(faces=FaceSelector(nearest_mm=point), force_n=DOWN)
        spec = clamped("xmin", "xmax", DOWN, max_displacement_mm=5)
        return check(bar, dataclasses.replace(spec, loads=(load,)), Settings(max_nodes=20_000))

    right = run((100, 5, 2.5))
    assert "held along x, y, z: plane at (0, 5, 2.5)" in str(right)
    assert "force of (0, 0, -20) N: plane at (100, 5, 2.5)" in str(right)
    assert right.to_dict()["loads"][0]["faces"][0]["centre_mm"] == pytest.approx([100, 5, 2.5])
    assert not any("not on a face" in warning for warning in right.warnings)

    # In metres instead of mm. It used to be only a warning, on the face at (50, 5, 0).
    with pytest.raises(SelectionError, match=r"\(0.1, 0.005, 0.0025\) mm is not on a face"):
        run((0.1, 0.005, 0.0025))


def test_a_peak_on_a_clamp_is_pointed_out(tmp_path):
    """A stubby block in tension is stressed most along the edge of its clamp."""
    spec = clamped("xmin", "xmax", (1000, 0, 0), min_safety_factor=1)
    report = check(save(box(10, 10, 10), tmp_path), spec, Settings(max_nodes=8_000))
    assert report.levels[-1].peak_is_on_clamp
    assert any("clamp" in text for text in (*report.warnings, report.checks[0].reason))


@pytest.fixture(scope="module")
def ball(tmp_path_factory):
    """A block with a spherical cavity and a round hole: normals of every kind."""
    folder = tmp_path_factory.mktemp("ball")
    block = bd.Box(40, 40, 40) - bd.Sphere(10) - bd.Pos(14, 14, 0) * bd.Cylinder(3, 100)
    part = load_step(save(block.solids()[0], folder))
    return part, mesh_all_faces(part, find_gmsh(), folder, 8)


def test_c3d10_mid_side_nodes_are_where_calculix_expects_them(ball):
    _, mesh = ball
    corners = mesh.nodes[mesh.tets[:, :4]]
    for position, (i, j) in enumerate([(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)], start=4):
        straight = (corners[:, i] + corners[:, j]) / 2
        length = np.linalg.norm(corners[:, i] - corners[:, j], axis=1)
        offset = np.linalg.norm(mesh.nodes[mesh.tets[:, position]] - straight, axis=1) / length
        # Most edges are straight. In the wrong order the median would be about 0.5.
        assert np.median(offset) < 0.01


def test_pressure_follows_the_local_normal(ball):
    """Check direction at every node, not only the total, which could cancel."""
    part, mesh = ball
    for index, face in enumerate(part.faces):
        triangles = mesh.face_triangles[index]
        forces = pressure_forces(mesh, triangles, 2.0)
        if face.geom_type == bd.GeomType.PLANE:
            normal = np.array(tuple(face.normal_at()))
            assert forces.sum(axis=0) == pytest.approx(-2.0 * face.area * normal, rel=1e-3, abs=0.5)
            continue
        assert forces.sum(axis=0) == pytest.approx(np.zeros(3), abs=1e-3 * face.area)
        # Pushing into the material means away from the centre of a cavity.
        nodes = np.unique(triangles[:, 3:])
        away = mesh.nodes[nodes].copy()
        if face.geom_type == bd.GeomType.CYLINDER:
            away -= [14, 14, 0]
            away[:, 2] = 0
        at_nodes = forces[nodes]
        cosine = (
            (at_nodes * away).sum(axis=1) / np.linalg.norm(at_nodes, axis=1) / np.linalg.norm(away, axis=1)
        )
        assert cosine.min() > 0.97


def test_pressure_loads_agree_with_calculix_own(ball, tmp_path, monkeypatch):
    """Solve twice: with partcheck's nodal loads, and with CalculiX's *DLOAD.

    CalculiX integrates over a face with three points, which is not exact when
    the face is curved. Using its rule here leaves nothing but rounding, so any
    difference in direction, sign, node order or shape functions would show.
    """
    monkeypatch.setattr(loads, "_BARYCENTRIC", (np.eye(3) + 1 / 3) / 2)
    monkeypatch.setattr(loads, "_WEIGHTS", np.full(3, 1 / 6))
    part, mesh = ball
    cavity = next(i for i, face in enumerate(part.faces) if face.geom_type == bd.GeomType.SPHERE)
    base = next(i for i, face in enumerate(part.faces) if tuple(face.normal_at()) == (0, 0, -1))
    fixed = np.array([(n, axis) for n in np.unique(mesh.face_triangles[base]).tolist() for axis in range(3)])
    tool = find_ccx()
    ccx.write_mesh(mesh, STEEL, fixed, tmp_path)
    ours = ccx.solve_static(
        mesh, pressure_forces(mesh, mesh.face_triangles[cavity], 2.0), fixed, tool, tmp_path, 60
    )

    face_nodes = {"P1": (0, 1, 2), "P2": (0, 1, 3), "P3": (1, 2, 3), "P4": (0, 2, 3)}
    loaded = {tuple(sorted(t[:3])) for t in mesh.face_triangles[cavity].tolist()}
    dload = [
        f"{element},{label},2.0"
        for element, tet in enumerate(mesh.tets.tolist(), start=1)
        for label, corners in face_nodes.items()
        if tuple(sorted(tet[c] for c in corners)) in loaded
    ]
    assert len(dload) == len(loaded)
    lines = [
        "*INCLUDE, INPUT=model.inp",
        "*STEP",
        "*STATIC",
        "*DLOAD",
        *dload,
        "*NODE FILE",
        "U",
        "*END STEP",
    ]
    (tmp_path / "native.inp").write_text("\n".join(lines) + "\n")
    ccx._run_ccx(tool, "native", tmp_path, 60, ["native.frd"])
    native = ccx.read_frd_block((tmp_path / "native.frd").read_text(), "DISP", 3, len(mesh.nodes))
    assert ours.displacements == pytest.approx(native, abs=1e-5 * np.abs(native).max())


def test_two_loads_add_up(bar):
    one = clamped("xmin", "xmax", DOWN, max_displacement_mm=1)
    top = FaceSelector(normal=(0, 0, 1))
    both = dataclasses.replace(one, loads=(*one.loads, PressureLoad(faces=top, pressure_mpa=0.02)))
    assert check(bar, both).applied_force_n == pytest.approx((0, 0, -20 - 0.02 * 100 * 10), rel=1e-6)
