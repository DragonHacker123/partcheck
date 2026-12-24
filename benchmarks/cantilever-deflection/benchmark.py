import math
from functools import partial

import build123d as bd
from harness import Case, Compared, E, Result, at, clamp_effect, steel

from partcheck import Fixture, ForceLoad, Requirements, Spec

LENGTH, WIDTH, HEIGHT, FORCE = 100.0, 10.0, 5.0, 20.0


def compare(nu: float, result: Result) -> list[Compared]:
    inertia = WIDTH * HEIGHT**3 / 12
    shear_modulus = E / (2 * (1 + nu))
    shear_factor = 10 * (1 + nu) / (12 + 11 * nu)  # Cowper, rectangular section
    bending = FORCE * LENGTH**3 / (3 * E * inertia)
    shear = FORCE * LENGTH / (shear_factor * shear_modulus * WIDTH * HEIGHT)
    # The largest displacement is at a corner of the tip, which also moves
    # along the beam as the end section turns.
    turning = FORCE * LENGTH**2 / (2 * E * inertia) * HEIGHT / 2
    theory = math.hypot(bending + shear, turning)
    low = 1 - clamp_effect(nu, WIDTH, LENGTH) - 0.001
    return [Compared("tip deflection", result.finest.max_displacement_mm, theory, low, 1.001)]


def cases() -> list[Case]:
    return [
        Case(
            f"nu={nu}",
            bd.Solid.make_box(LENGTH, WIDTH, HEIGHT),
            Spec(
                material=steel(nu),
                fixtures=(Fixture(faces=at("xmin")),),
                loads=(ForceLoad(faces=at("xmax"), force_n=(0, 0, -FORCE)),),
                requirements=Requirements(max_displacement_mm=1),
            ),
            partial(compare, nu),
        )
        for nu in (0.0, 0.3)
    ]
