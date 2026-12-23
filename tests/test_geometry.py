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
    with pytest.raises(GeometryError, match="no solid"):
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
