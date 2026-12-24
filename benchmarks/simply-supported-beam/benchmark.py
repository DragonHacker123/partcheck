import build123d as bd
from harness import Case, Compared, E, Result, at, rollers, steel

from partcheck import Fixture, PressureLoad, Requirements, Settings, Spec

# Half of the beam, from the support at x = 0 to the middle at x = HALF.
HALF, WIDTH, DEPTH, PRESSURE = 50.0, 5.0, 10.0, 1.0


def compare(result: Result) -> list[Compared]:
    c = DEPTH / 2
    inertia = 2 * c**3 / 3  # for each mm of width, as is the pressure
    stress = PRESSURE / (2 * inertia) * (HALF**2 * c + (2 / 3 - 2 / 5) * c**3)
    slender = 5 / 24 * PRESSURE * HALF**4 / (E * inertia)
    deflection = slender * (1 + 12 / 5 * (c / HALF) ** 2 * 4 / 5)  # nu = 0
    level = result.finest
    return [
        Compared("peak stress", level.peak_von_mises_mpa, stress, 0.99, 1.01),
        Compared("position of the peak along the beam", level.peak_location_mm[0], HALF, 0.98, 1.0001),
        Compared("deflection in the middle", level.max_displacement_mm, deflection, 0.9978, 1.0013),
    ]


def cases() -> list[Case]:
    spec = Spec(
        material=steel(0.0),
        # Held up at its end section, which is still free to turn.
        fixtures=(Fixture(faces=at("xmin"), axes=("z",)), *rollers("xmax", "ymin")),
        loads=(PressureLoad(faces=at("zmax"), pressure_mpa=PRESSURE),),
        requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
    )
    part = bd.Solid.make_box(HALF, WIDTH, DEPTH)
    return [Case("beam", part, spec, compare, Settings(stress_tolerance=0.01))]
