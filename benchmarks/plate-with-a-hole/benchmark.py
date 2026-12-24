import build123d as bd
from harness import CORNER, Case, Compared, Result, at, distance_from_z_axis, rollers, steel

from partcheck import ForceLoad, Requirements, Settings, Spec

# A quarter of the plate. The hole is a tenth of the plate's width.
HALF_WIDTH, HALF_LENGTH, RADIUS, THICKNESS, STRESS = 50.0, 100.0, 5.0, 2.0, 100.0


def compare(result: Result) -> list[Compared]:
    solid = 1 - RADIUS / HALF_WIDTH
    factor = (2 + solid**3) / solid  # Heywood
    level = result.finest
    return [
        Compared("peak stress", level.peak_von_mises_mpa, factor * STRESS, 0.97, 1.03),
        # At the end of the diameter across the load.
        Compared("peak's distance from the axis", distance_from_z_axis(level), RADIUS, 0.99, 1.01),
        Compared("peak's distance across the load", level.peak_location_mm[1], RADIUS, 0.85, 1.01),
    ]


def cases() -> list[Case]:
    plate = bd.Box(HALF_LENGTH, HALF_WIDTH, THICKNESS, align=CORNER) - bd.Cylinder(RADIUS, 50)
    spec = Spec(
        material=steel(0.3),
        fixtures=rollers("xmin", "ymin", "zmin"),
        loads=(ForceLoad(faces=at("xmax"), force_n=(STRESS * HALF_WIDTH * THICKNESS, 0, 0)),),
        requirements=Requirements(min_safety_factor=1),
    )
    return [Case("plate", plate.solids()[0], spec, compare, Settings(stress_tolerance=0.02))]
