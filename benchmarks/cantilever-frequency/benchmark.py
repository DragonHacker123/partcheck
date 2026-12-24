import math
from functools import partial

import build123d as bd
from harness import DENSITY, Case, Compared, E, Result, at, clamp_effect, steel

from partcheck import Fixture, Requirements, Spec

LENGTH, WIDTH, HEIGHT = 200.0, 10.0, 5.0


def compare(nu: float, result: Result) -> list[Compared]:
    inertia, area = WIDTH * HEIGHT**3 / 12, WIDTH * HEIGHT
    root = 1.8751040687  # first root of cos(x) cosh(x) = -1
    mass_per_length = DENSITY * 1e-12 * area
    theory = root**2 / (2 * math.pi) * math.sqrt(E * inertia / (mass_per_length * LENGTH**4))
    first, second = result.finest.frequencies_hz[:2]
    high = 1.001 + clamp_effect(nu, WIDTH, LENGTH) / 2
    return [
        Compared("first frequency", first, theory, 0.998, high),
        # The next mode bends the stiff way: twice the depth, twice the frequency.
        Compared("second frequency over first", second / first, WIDTH / HEIGHT, 0.99, 1.01),
    ]


def cases() -> list[Case]:
    return [
        Case(
            f"nu={nu}",
            bd.Solid.make_box(LENGTH, WIDTH, HEIGHT),
            Spec(
                material=steel(nu),
                fixtures=(Fixture(faces=at("xmin")),),
                requirements=Requirements(min_frequency_hz=50),
            ),
            partial(compare, nu),
        )
        for nu in (0.0, 0.3)
    ]
