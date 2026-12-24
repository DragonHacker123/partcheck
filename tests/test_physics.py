"""Rules that any correct answer obeys, whatever the part.

The meshes of a part and of the same part turned round differ, so those results
agree only as closely as each has settled. Where the mesh is the same, they must
agree to the digits that CalculiX writes.
"""

import dataclasses
import math

import build123d as bd
import pytest
from helpers import CORNER, STEEL, at, bracket, save

from partcheck import FaceSelector, Fixture, ForceLoad, PressureLoad, Requirements, Settings, Spec, check

pytestmark = pytest.mark.solver
SAME_MESH = 1e-4
# Enough for at least three meshes of each part. What holds on the same mesh holds on any.
SMALL = Settings(max_nodes=15_000)
ALL = Requirements(min_safety_factor=1, max_displacement_mm=1e9, min_frequency_hz=1e-9)


def rib() -> bd.Solid:
    """A tapered block with a slanting hole: nothing about it is symmetric."""
    block = bd.Solid.make_box(60, 20, 12) - bd.Pos(35, 8, 0) * bd.Rot(20, 0, 0) * bd.Cylinder(4, 60)
    return (block - bd.Pos(60, 0, 12) * bd.Rot(0, 12, 0) * bd.Box(80, 60, 10)).solids()[0]


def tube() -> bd.Solid:
    return (bd.Cylinder(12, 50, align=CORNER) - bd.Cylinder(8, 50, align=CORNER)).solids()[0]


PARTS = {"bracket": lambda: bracket(5), "rib": rib, "tube": tube}
FIXED = {"bracket": "zmax", "rib": "xmin", "tube": "zmin"}
LOADED = {"bracket": "xmax", "rib": "xmax", "tube": "zmax"}
FORCE = (30.0, 50.0, -100.0)


def spec(name: str, factor: float = 1.0, material=STEEL) -> Spec:
    return Spec(
        material=material,
        fixtures=(Fixture(faces=at(FIXED[name])),),
        loads=(ForceLoad(faces=at(LOADED[name]), force_n=tuple(factor * f for f in FORCE)),),
        requirements=ALL,
    )


@pytest.fixture(scope="module", params=PARTS)
def solved(request, tmp_path_factory):
    path = save(PARTS[request.param](), tmp_path_factory.mktemp(request.param))
    return request.param, path, check(path, spec(request.param), SMALL)


def assert_levels_scale(one, other, stress=1.0, displacement=1.0, frequency=1.0):
    pairs = list(zip(one.levels, other.levels, strict=False))
    assert len(pairs) >= 3
    for a, b in pairs:
        assert a.nodes == b.nodes
        assert b.peak_von_mises_mpa == pytest.approx(stress * a.peak_von_mises_mpa, rel=SAME_MESH)
        assert b.max_displacement_mm == pytest.approx(displacement * a.max_displacement_mm, rel=SAME_MESH)
        assert b.frequencies_hz[0] == pytest.approx(frequency * a.frequencies_hz[0], rel=SAME_MESH)


def test_twice_the_load_gives_twice_the_stress_and_displacement(solved):
    name, path, once = solved
    twice = check(path, spec(name, 2), SMALL)
    assert_levels_scale(once, twice, stress=2, displacement=2)


def test_a_stiffer_material_bends_less(solved):
    name, path, soft = solved
    material = dataclasses.replace(STEEL, youngs_modulus_mpa=3 * STEEL.youngs_modulus_mpa)
    stiff = check(path, spec(name, material=material), SMALL)
    assert_levels_scale(soft, stiff, displacement=1 / 3, frequency=math.sqrt(3))


def test_the_supports_push_back_as_hard_as_the_loads_push(solved):
    _, _, report = solved
    assert report.applied_force_n == pytest.approx(FORCE, rel=1e-9)
    assert report.reaction_force_n == pytest.approx([-f for f in FORCE], rel=1e-3)


@pytest.mark.parametrize("name", PARTS)
def test_moving_and_turning_everything_changes_nothing(tmp_path, name):
    """Turned about a slanting axis and moved, with its supports and loads."""
    turn = bd.Rot(35, -20, 50)
    part = PARTS[name]()
    moved = (bd.Pos(300, -200, 1000) * turn * part).solids()[0]
    normals = {"xmax": (1, 0, 0), "xmin": (-1, 0, 0), "zmax": (0, 0, 1), "zmin": (0, 0, -1)}

    def turned(vector):
        end = (turn * bd.Pos(*vector)).position
        return (end.X, end.Y, end.Z)

    def face(side):
        # The bracket has other faces that look this way, so give a point as well.
        found = max(part.faces(), key=lambda f: f.center().dot(bd.Vector(*normals[side])))
        inside = (bd.Pos(300, -200, 1000) * turn * found).position_at(0.4, 0.3)
        return FaceSelector(kind="plane", normal=turned(normals[side]), nearest_mm=tuple(inside), count=1)

    settings = Settings(max_nodes=40_000, stress_tolerance=0.03)
    here = check(save(part, tmp_path), spec(name), settings)
    there_spec = Spec(
        material=STEEL,
        fixtures=(Fixture(faces=face(FIXED[name])),),
        loads=(ForceLoad(faces=face(LOADED[name]), force_n=turned(FORCE)),),
        requirements=ALL,
    )
    there = check(save(moved, tmp_path), there_spec, settings)
    a, b = here.levels[-1], there.levels[-1]
    assert b.max_displacement_mm == pytest.approx(a.max_displacement_mm, rel=0.02)
    assert b.frequencies_hz[0] == pytest.approx(a.frequencies_hz[0], rel=0.01)
    if here.safety_factor and there.safety_factor:  # the peak settled in both
        assert b.peak_von_mises_mpa == pytest.approx(a.peak_von_mises_mpa, rel=0.06)


def scaled_plate(folder, factor):
    """The finest level of a plate with a hole, at a scale, with force to match."""
    plate = (bd.Box(40, 20, 4) - bd.Cylinder(4, 10)).solids()[0]
    force = ForceLoad(faces=at("xmax"), force_n=(500 * factor**2, 0, 100 * factor**2))
    setup = Spec(material=STEEL, fixtures=(Fixture(faces=at("xmin")),), loads=(force,), requirements=ALL)
    return check(save(bd.scale(plate, factor), folder), setup, Settings(max_nodes=25_000)).levels[-1]


@pytest.fixture(scope="module")
def normal_size(tmp_path_factory):
    return scaled_plate(tmp_path_factory.mktemp("plate"), 1)


@pytest.mark.parametrize("scale", [1e-3, 1e-1, 1e3])
def test_tiny_and_huge_parts_behave_like_any_other(tmp_path, normal_size, scale):
    """The same shape at another scale, with force to match, has the same stress."""
    scaled = scaled_plate(tmp_path, scale)
    assert scaled.peak_von_mises_mpa == pytest.approx(normal_size.peak_von_mises_mpa, rel=0.06)
    assert scaled.max_displacement_mm == pytest.approx(scale * normal_size.max_displacement_mm, rel=0.02)
    assert scaled.frequencies_hz[0] == pytest.approx(normal_size.frequencies_hz[0] / scale, rel=0.01)


@pytest.mark.parametrize("nu", [0.45, 0.49, 0.499])
def test_nearly_incompressible_materials_do_not_lock(tmp_path, nu):
    """Some elements turn far too stiff here, which would let a weak part pass. Lame's solution again."""
    inner, outer, pressure = 10.0, 20.0, 30.0
    ring = bd.Solid.make_cylinder(outer, 10) - bd.Solid.make_cylinder(inner, 10)
    quarter = (ring & bd.Box(50, 50, 50, align=CORNER)).solids()[0]
    material = dataclasses.replace(STEEL, poissons_ratio=nu, yield_strength_mpa=1000)
    setup = Spec(
        material=material,
        fixtures=tuple(Fixture(faces=at(f"{axis}min"), axes=(axis,)) for axis in "xyz"),
        loads=(PressureLoad(faces=FaceSelector(kind="cylinder", radius_mm=inner), pressure_mpa=pressure),),
        requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
    )
    level = check(save(quarter, tmp_path), setup).levels[-1]
    ratio = (outer**2 + inner**2) / (outer**2 - inner**2)
    hoop = pressure * ratio
    outward = pressure * inner / material.youngs_modulus_mpa * (ratio + nu)
    axial = nu * (hoop - pressure) / material.youngs_modulus_mpa * 10
    peak = math.sqrt(hoop**2 + hoop * pressure + pressure**2)
    assert level.max_displacement_mm == pytest.approx(math.hypot(outward, axial), rel=0.01)
    assert level.peak_von_mises_mpa == pytest.approx(peak, rel=0.05)
