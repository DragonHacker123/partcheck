import math

import build123d as bd
from harness import CORNER, Case, Compared, Result, rollers, steel

from partcheck import FaceSelector, PressureLoad, Requirements, Settings, Spec

# A quarter of the membrane, in mm. The hole reaches point D at (2000, 0).
HOLE, OUTSIDE = (2000.0, 1000.0), (3250.0, 2750.0)
# NAFEMS uses 100 mm in all, but that makes no difference in plane stress: see README.md.
HALF_THICKNESS = 100.0
TARGET = 92.7  # MPa, along y at D


def compare(result: Result) -> list[Compared]:
    middle = result.stress_at((HOLE[0], 0, 0))[1]
    surface = result.stress_at((HOLE[0], 0, HALF_THICKNESS))[1]
    return [
        Compared("stress along the edge at D", (middle + surface) / 2, TARGET, 0.97, 1.03),
        Compared("the same, middle over surface", middle, surface, 0.97, 1.03),
    ]


def cases() -> list[Case]:
    ring = bd.extrude(bd.Ellipse(*OUTSIDE) - bd.Ellipse(*HOLE), HALF_THICKNESS)
    quarter = (ring & bd.Box(4000, 4000, 4000, align=CORNER)).solids()[0]
    slant = math.sqrt(0.5)
    outside = FaceSelector(nearest_mm=(OUTSIDE[0] * slant, OUTSIDE[1] * slant, HALF_THICKNESS / 2))
    spec = Spec(
        material=steel(0.3),
        fixtures=rollers("xmin", "ymin", "zmin"),
        loads=(PressureLoad(faces=outside, pressure_mpa=-10),),
        requirements=Requirements(min_safety_factor=1),
    )
    return [Case("membrane", quarter, spec, compare, Settings(stress_tolerance=0.02, first_size_mm=95))]
