"""Results compared with textbook solutions.

Every tolerance is a sum of effects that can be named and bounded, not a number
picked to make the test pass. docs/benchmarks.md gives the derivations. If a
test here fails, find out why; do not widen the tolerance.
"""

import math

import build123d as bd
import pytest
from helpers import CORNER, at, box, save

from partcheck import (
    FaceSelector,
    Fixture,
    ForceLoad,
    Material,
    PressureLoad,
    Requirements,
    Settings,
    Spec,
    check,
)

pytestmark = pytest.mark.solver

E = 210_000.0  # MPa
DENSITY = 7850.0  # kg/m3
# Rollers on the three faces that meet at the origin: symmetry planes, or a
# support that lets the part stretch and shrink freely.
ROLLERS = tuple(Fixture(faces=at(f"{axis}min"), axes=(axis,)) for axis in "xyz")


def steel(poissons_ratio: float) -> Material:
    return Material(
        name="benchmark steel",
        youngs_modulus_mpa=E,
        poissons_ratio=poissons_ratio,
        density_kg_m3=DENSITY,
        yield_strength_mpa=1000,
    )


def clamp_effect(poissons_ratio: float, width: float, length: float) -> float:
    """The most by which a rigid clamp can stiffen a cantilever, as a fraction.

    Beam theory lets the clamped section shrink sideways; a real clamp does not.
    That can raise the bending stiffness by at most 1 / (1 - nu^2), and only
    within about one width of the clamp (Saint-Venant). That stretch supplies
    1 - (1 - width / length)^3 of the tip deflection.
    """
    return poissons_ratio**2 * (1 - (1 - width / length) ** 3)


def test_patch_uniform_tension(tmp_path):
    """Uniform stress is exact on any mesh, but only with consistent loads."""
    length, width, height, stress = 40.0, 20.0, 10.0, 20.0
    nu = 0.3
    report = check(
        save(box(length, width, height), tmp_path),
        Spec(
            material=steel(nu),
            fixtures=ROLLERS,
            loads=(ForceLoad(faces=at("xmax"), force_n=(stress * width * height, 0, 0)),),
            requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
        ),
    )
    strain = stress / E
    far_corner = strain * math.hypot(length, nu * width, nu * height)
    for level in report.levels:
        # CalculiX writes six significant digits, so allow a few units in the last.
        assert level.peak_von_mises_mpa == pytest.approx(stress, rel=5e-5)
        assert level.max_displacement_mm == pytest.approx(far_corner, rel=5e-5)


@pytest.mark.parametrize("nu", [0.0, 0.3])
def test_cantilever_tip_deflection(tmp_path, nu):
    length, width, height, force = 100.0, 10.0, 5.0, 20.0
    report = check(
        save(box(length, width, height), tmp_path),
        Spec(
            material=steel(nu),
            fixtures=(Fixture(faces=at("xmin")),),
            loads=(ForceLoad(faces=at("xmax"), force_n=(0, 0, -force)),),
            requirements=Requirements(max_displacement_mm=1),
        ),
    )
    inertia = width * height**3 / 12
    shear_modulus = E / (2 * (1 + nu))
    shear_factor = 10 * (1 + nu) / (12 + 11 * nu)  # Cowper, rectangular section
    bending = force * length**3 / (3 * E * inertia)
    shear = force * length / (shear_factor * shear_modulus * width * height)
    # The largest displacement is at a corner of the tip, which also moves
    # along the beam as the end section turns.
    turning = force * length**2 / (2 * E * inertia) * height / 2
    theory = math.hypot(bending + shear, turning)

    ratio = report.levels[-1].max_displacement_mm / theory
    # 0.1% covers the mesh and the detail of how the load enters at the tip.
    assert 1 - clamp_effect(nu, width, length) - 0.001 <= ratio <= 1.001


@pytest.mark.parametrize("nu", [0.0, 0.3])
def test_cantilever_first_natural_frequency(tmp_path, nu):
    length, width, height = 200.0, 10.0, 5.0
    report = check(
        save(box(length, width, height), tmp_path),
        Spec(
            material=steel(nu),
            fixtures=(Fixture(faces=at("xmin")),),
            requirements=Requirements(min_frequency_hz=50),
        ),
    )
    inertia, area = width * height**3 / 12, width * height
    root = 1.8751040687  # first root of cos(x) cosh(x) = -1
    mass_per_length = DENSITY * 1e-12 * area
    theory = root**2 / (2 * math.pi) * math.sqrt(E * inertia / (mass_per_length * length**4))

    first, second = report.levels[-1].frequencies_hz[:2]
    # Frequency goes with the square root of stiffness: half the clamp's effect
    # upwards. Shear and rotary inertia, which this formula leaves out, lower a
    # beam this slender (40:1) by under 0.1%. Another 0.1% is for the mesh.
    assert 0.998 <= first / theory <= 1.001 + clamp_effect(nu, width, length) / 2
    # The next mode bends the stiff way: twice the depth, twice the frequency.
    assert second / first == pytest.approx(width / height, rel=0.01)


def test_thick_cylinder_under_internal_pressure(tmp_path):
    """Lame's solution for open ends. The pressure follows the curved bore."""
    inner, outer, length, pressure, nu = 10.0, 20.0, 10.0, 30.0, 0.3
    tube = bd.Solid.make_cylinder(outer, length) - bd.Solid.make_cylinder(inner, length)
    quarter = (tube & bd.Box(50, 50, 50, align=CORNER)).solids()[0]
    report = check(
        save(quarter, tmp_path),
        Spec(
            material=steel(nu),
            fixtures=ROLLERS,
            loads=(
                PressureLoad(faces=FaceSelector(kind="cylinder", radius_mm=inner), pressure_mpa=pressure),
            ),
            requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
        ),
        Settings(stress_tolerance=0.01),
    )
    ratio = (outer**2 + inner**2) / (outer**2 - inner**2)
    hoop, radial = pressure * ratio, -pressure
    peak = math.sqrt(hoop**2 - hoop * radial + radial**2)  # at the bore; no axial stress
    outward = pressure * inner / E * (ratio + nu)
    axial = nu * (hoop + radial) / E * length

    level = report.levels[-1]
    # The exact solution of the same problem, so only the mesh error is left:
    # the 1% it was asked to settle to, and much less for displacement.
    assert level.peak_von_mises_mpa == pytest.approx(peak, rel=0.01)
    assert level.max_displacement_mm == pytest.approx(math.hypot(outward, axial), rel=0.002)
    assert math.dist(level.peak_location_mm[:2], (0, 0)) == pytest.approx(inner, rel=1e-3)


def test_stress_concentration_at_a_hole(tmp_path):
    """A plate in tension with a hole a tenth of its width (quarter model)."""
    half_width, half_length, radius, thickness, stress = 50.0, 100.0, 5.0, 2.0, 100.0
    plate = bd.Box(half_length, half_width, thickness, align=CORNER) - bd.Cylinder(radius, 50)
    report = check(
        save(plate.solids()[0], tmp_path),
        Spec(
            material=steel(0.3),
            fixtures=ROLLERS,
            loads=(ForceLoad(faces=at("xmax"), force_n=(stress * half_width * thickness, 0, 0)),),
            requirements=Requirements(min_safety_factor=1),
        ),
        Settings(stress_tolerance=0.02),
    )
    # Heywood's formula for the stress at the hole over the stress far away.
    solid = 1 - radius / half_width
    factor = (2 + solid**3) / solid
    level = report.levels[-1]
    # 2% that the mesh was asked to settle to, plus 1% because the formula is a
    # fit to two-dimensional results and this plate has a thickness.
    assert level.peak_von_mises_mpa == pytest.approx(factor * stress, rel=0.03)
    # The peak is on the hole, at the end of the diameter across the load.
    assert level.peak_location_mm[:2] == pytest.approx((0, radius), abs=0.15 * radius)
