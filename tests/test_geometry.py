import re
import subprocess
import sys

import build123d as bd
import pytest
from helpers import CORNER, box, bracket, save

from partcheck import FaceSelector, GeometryError, SelectionError
from partcheck.geometry import load_step, select_faces, singular_edges


@pytest.fixture
def plate(tmp_path):
    """A 40 x 20 x 5 plate with a 6 mm hole through it at (10, 10)."""
    shape = bd.Box(40, 20, 5, align=CORNER) - bd.Pos(10, 10, 0) * bd.Cylinder(3, 20)
    return load_step(save(shape.solids()[0], tmp_path))


def centre(part, index):
    return tuple(round(c, 6) for c in part.faces[index].center(bd.CenterOf.MASS))


def test_load_step_measures_the_part(plate):
    assert plate.volume == pytest.approx(40 * 20 * 5 - 3.141592653589793 * 9 * 5)
    assert plate.lower == pytest.approx((0, 0, 0), abs=1e-6)
    assert plate.upper == pytest.approx((40, 20, 5))


@pytest.mark.parametrize("unit", [bd.Unit.MM, bd.Unit.IN, bd.Unit.M])
def test_step_files_in_other_units_become_millimetres(tmp_path, unit):
    size = {bd.Unit.MM: 1.0, bd.Unit.IN: 25.4, bd.Unit.M: 1000.0}[unit]
    part = load_step(save(box(4, 2, 1), tmp_path, unit=unit))
    assert part.volume == pytest.approx(8 * size**3)


def test_assemblies_and_files_without_a_solid_are_errors(tmp_path):
    two = bd.Compound(children=[box(1, 1, 1), bd.Pos(5, 0, 0) * box(1, 1, 1)])
    with pytest.raises(GeometryError, match="2 solids"):
        load_step(save(two, tmp_path))
    with pytest.raises(GeometryError, match="no solid"):
        load_step(save(bd.Face.make_rect(1, 1), tmp_path))
    with pytest.raises(GeometryError, match="loose surfaces"):
        load_step(
            save(bd.Compound(children=[box(1, 1, 1), bd.Pos(0, 0, 5) * bd.Face.make_rect(1, 1)]), tmp_path)
        )
    (tmp_path / "junk.step").write_text("this is not a STEP file")
    with pytest.raises(GeometryError, match=r"cannot read junk\.step as STEP: it is damaged"):
        load_step(tmp_path / "junk.step")
    with pytest.raises(GeometryError, match="not found"):
        load_step(tmp_path / "missing.step")


def test_select_by_side_normal_kind_and_radius(plate):
    (left,) = select_faces(plate, FaceSelector(at="xmin"))
    assert centre(plate, left) == (0, 10, 2.5)
    (top,) = select_faces(plate, FaceSelector(normal=(0, 0, 3)))
    assert centre(plate, top)[2] == 5
    (hole,) = select_faces(plate, FaceSelector(kind="cylinder", radius_mm=3))
    assert centre(plate, hole) == (10, 10, 2.5)
    assert len(select_faces(plate, FaceSelector(kind="plane"))) == 6


def test_normal_is_the_outward_one(plate):
    (bottom,) = select_faces(plate, FaceSelector(normal=(0, 0, -1)))
    assert centre(plate, bottom)[2] == 0


def test_select_nearest_works_on_what_the_other_criteria_leave(plate):
    beside_the_hole = (13.5, 10, 2.5)
    (nearest,) = select_faces(plate, FaceSelector(nearest_mm=beside_the_hole))
    assert plate.faces[nearest].geom_type == bd.GeomType.CYLINDER
    (flat,) = select_faces(plate, FaceSelector(kind="plane", normal=(0, 1, 0), nearest_mm=beside_the_hole))
    assert centre(plate, flat) == (20, 20, 2.5)


def test_selecting_nothing_or_ambiguously_is_an_error(plate):
    with pytest.raises(SelectionError, match="no face matches kind=sphere"):
        select_faces(plate, FaceSelector(kind="sphere"))
    with pytest.raises(SelectionError, match="no face matches"):
        select_faces(plate, FaceSelector(kind="cylinder", radius_mm=3.01))
    with pytest.raises(SelectionError, match="equally close"):
        select_faces(plate, FaceSelector(kind="plane", nearest_mm=(30, 10, 2.5)))
    with pytest.raises(SelectionError, match="expected 2"):
        select_faces(plate, FaceSelector(at="xmin", count=2))


def test_singular_edges_are_sharp_concave_ones(tmp_path):
    sharp = load_step(save(bracket(None), tmp_path))
    (edge,) = singular_edges(sharp, [])
    assert tuple(edge.center()) == pytest.approx((6, 7.5, 6))
    assert singular_edges(load_step(save(bracket(4), tmp_path)), []) == []


def test_a_fixture_that_ends_on_a_smooth_surface_is_singular_at_its_outline(tmp_path):
    # A shaft whose curved surface is divided into two faces of equal radius.
    lower = bd.Cylinder(5, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    with bd.SkipClean():
        shaft = (lower + bd.Pos(0, 0, 10) * lower).solids()[0]
    part = load_step(save(shaft, tmp_path))
    halves = select_faces(part, FaceSelector(kind="cylinder", count=2))
    assert singular_edges(part, []) == []
    (outline,) = singular_edges(part, halves[:1])
    assert pytest.approx(10) == outline.center(bd.CenterOf.MASS).Z
    assert singular_edges(part, halves) == []


def test_a_point_off_a_flat_face_needs_another_criterion(plate):
    """There is always a nearest face, so a point in the wrong unit would choose one."""
    with pytest.raises(SelectionError, match=r"\(0.03, 0.01, 0.0025\) mm is not on a face.*Check the point"):
        select_faces(plate, FaceSelector(nearest_mm=(0.03, 0.01, 0.0025)))
    select_faces(plate, FaceSelector(nearest_mm=(10, 10, 2.5)))  # on the axis of the hole


def test_a_side_of_a_thin_sheet_is_one_face(tmp_path):
    """The tolerance follows the part's size, which here is far larger than its thickness."""
    sheet = load_step(save(box(1000, 1000, 0.01), tmp_path))
    assert len(select_faces(sheet, FaceSelector(at="zmax"))) == 1


@pytest.fixture(scope="module")
def two_solids(tmp_path_factory):
    both = bd.Compound(children=[box(10, 10, 10), bd.Pos(30, 0, 0) * box(10, 10, 10)])
    return save(both, tmp_path_factory.mktemp("two")).read_text()


def without(text: str, kind: str, number: int) -> str:
    """The file without one of its entities of this kind, as a bad export or transfer leaves it."""
    lines = text.splitlines(keepends=True)
    found = [i for i, line in enumerate(lines) if re.match(rf"#\d+ = {kind}\(", line)]
    return "".join(lines[: found[number]] + lines[found[number] + 1 :])


@pytest.mark.parametrize(
    ("kind", "number"),
    [("MANIFOLD_SOLID_BREP", 0), ("CLOSED_SHELL", 1), ("VERTEX_POINT", 0), ("VERTEX_POINT", -1)],
)
def test_a_solid_that_cannot_be_read_is_not_dropped(two_solids, tmp_path, kind, number):
    """The CAD kernel reads the other one and says nothing."""
    path = tmp_path / "damaged.step"
    path.write_text(without(two_solids, kind, number))
    with pytest.raises(GeometryError, match=r"damaged\.step is damaged: .* missing or wrong"):
        load_step(path)


def test_a_solid_that_the_file_does_not_place_is_not_dropped(two_solids, tmp_path):
    path = tmp_path / "unplaced.step"
    path.write_text(without(two_solids, "CONTEXT_DEPENDENT_SHAPE_REPRESENTATION", 0))
    with pytest.raises(GeometryError, match="found 2 solids"):
        load_step(path)


@pytest.mark.parametrize("kind", ["VECTOR", "DIRECTION", "CARTESIAN_POINT", "CLOSED_SHELL"])
def test_a_missing_line_is_an_error_not_a_crash(tmp_path, kind):
    """Without a VECTOR, the CAD kernel ends the whole process with a segmentation fault."""
    text = save(box(10, 10, 10), tmp_path).read_text()
    path = tmp_path / "damaged.step"
    path.write_text(without(text, kind, 3 if kind != "CLOSED_SHELL" else 0))
    code = f"from partcheck.geometry import load_step; load_step({str(path)!r})"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "GeometryError" in done.stderr


def test_a_file_cut_short_never_gives_a_part(tmp_path):
    text = save(box(10, 10, 10), tmp_path).read_text()
    path = tmp_path / "cut.step"
    for tenths in range(10):
        path.write_text(text[: len(text) * tenths // 10])
        with pytest.raises(GeometryError, match=r"cannot read cut\.step as STEP"):
            load_step(path)


def test_shapes_that_enclose_nothing_are_errors(tmp_path):
    # The halves of a bow tie cancel. The kernel calls the solid valid, and whether its volume is
    # exactly zero or a little more depends on the points and the processor.
    for corners in ([(0, 0), (10, 10), (10, 0), (0, 10)], [(0, 0), (30, 10), (10, 0), (0, 10)]):
        bow_tie = bd.Face(bd.Wire.make_polygon(corners))
        crossed = bd.Solid.extrude(bow_tie, bd.Vector(0, 0, 5))
        with pytest.raises(GeometryError, match="invalid solid"):
            load_step(save(crossed, tmp_path))
    five_sides = bd.Shell(box(10, 10, 10).faces()[:5])
    with pytest.raises(GeometryError, match="no solid"):
        load_step(save(five_sides, tmp_path))


@pytest.mark.parametrize("size", [1e-4, 1e-2, 1e4, 1e6])
def test_parts_of_any_size_can_be_read(tmp_path, size):
    part = load_step(save(box(size, 2 * size, 3 * size), tmp_path))
    assert part.volume == pytest.approx(6 * size**3) and len(part.faces) == 6
    assert len(select_faces(part, FaceSelector(at="zmax"))) == 1


def test_paths_with_spaces_and_accents(tmp_path):
    folder = tmp_path / "pièces à tester (été)"
    folder.mkdir()
    assert load_step(save(box(1, 1, 1), folder)).volume == pytest.approx(1)
