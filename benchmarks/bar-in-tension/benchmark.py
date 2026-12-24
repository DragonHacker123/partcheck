import math

import build123d as bd
from harness import Case, Compared, E, Result, at, rollers, steel

from partcheck import ForceLoad, Requirements, Spec

LENGTH, WIDTH, HEIGHT, STRESS, NU = 40.0, 20.0, 10.0, 20.0, 0.3


def compare(result: Result) -> list[Compared]:
    strain = STRESS / E
    far_corner = strain * math.hypot(LENGTH, NU * WIDTH, NU * HEIGHT)
    found = []
    for number, level in enumerate(result.report.levels, start=1):
        found += [
            Compared(f"stress, mesh {number}", level.peak_von_mises_mpa, STRESS, 0.99995, 1.00005),
            Compared(f"displacement, mesh {number}", level.max_displacement_mm, far_corner, 0.99995, 1.00005),
        ]
    return found


def cases() -> list[Case]:
    spec = Spec(
        material=steel(NU),
        fixtures=rollers("xmin", "ymin", "zmin"),
        loads=(ForceLoad(faces=at("xmax"), force_n=(STRESS * WIDTH * HEIGHT, 0, 0)),),
        requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
    )
    return [Case("bar", bd.Solid.make_box(LENGTH, WIDTH, HEIGHT), spec, compare)]
