import math

import build123d as bd
from harness import CORNER, Case, Compared, E, Result, distance_from_z_axis, rollers, steel

from partcheck import FaceSelector, PressureLoad, Requirements, Settings, Spec

INNER, OUTER, LENGTH, PRESSURE, NU = 10.0, 20.0, 10.0, 30.0, 0.3


def compare(result: Result) -> list[Compared]:
    ratio = (OUTER**2 + INNER**2) / (OUTER**2 - INNER**2)
    hoop, radial = PRESSURE * ratio, -PRESSURE
    peak = math.sqrt(hoop**2 - hoop * radial + radial**2)  # at the bore; no axial stress
    outward = PRESSURE * INNER / E * (ratio + NU)
    axial = NU * (hoop + radial) / E * LENGTH
    level = result.finest
    return [
        Compared("peak von Mises stress", level.peak_von_mises_mpa, peak, 0.99, 1.01),
        Compared("displacement", level.max_displacement_mm, math.hypot(outward, axial), 0.998, 1.002),
        Compared("peak's distance from the axis", distance_from_z_axis(level), INNER, 0.999, 1.001),
    ]


def cases() -> list[Case]:
    tube = bd.Solid.make_cylinder(OUTER, LENGTH) - bd.Solid.make_cylinder(INNER, LENGTH)
    quarter = (tube & bd.Box(50, 50, 50, align=CORNER)).solids()[0]
    bore = FaceSelector(kind="cylinder", radius_mm=INNER)
    spec = Spec(
        material=steel(NU),
        fixtures=rollers("xmin", "ymin", "zmin"),
        loads=(PressureLoad(faces=bore, pressure_mpa=PRESSURE),),
        requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
    )
    return [Case("tube", quarter, spec, compare, Settings(stress_tolerance=0.01))]
