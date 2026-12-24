import build123d as bd
from harness import CORNER, Case, Compared, E, Result, rollers, steel

from partcheck import FaceSelector, PressureLoad, Requirements, Settings, Spec

INNER, OUTER, PRESSURE, NU = 10.0, 20.0, 30.0, 0.3


def compare(result: Result) -> list[Compared]:
    a, b = INNER**3, OUTER**3
    peak = 1.5 * PRESSURE * b / (b - a)  # hoop less radial stress, at the bore
    outward = PRESSURE * INNER / (E * (b - a)) * ((1 - 2 * NU) * a + (1 + NU) * b / 2)
    level = result.finest
    x, y, z = level.peak_location_mm
    return [
        Compared("peak von Mises stress", level.peak_von_mises_mpa, peak, 0.99, 1.01),
        Compared("displacement", level.max_displacement_mm, outward, 0.998, 1.002),
        Compared("peak's distance from the centre", (x * x + y * y + z * z) ** 0.5, INNER, 0.999, 1.001),
    ]


def cases() -> list[Case]:
    shell = bd.Solid.make_sphere(OUTER, angle1=-90) - bd.Solid.make_sphere(INNER, angle1=-90)
    eighth = (shell & bd.Box(50, 50, 50, align=CORNER)).solids()[0]
    spec = Spec(
        material=steel(NU),
        fixtures=rollers("xmin", "ymin", "zmin"),
        loads=(PressureLoad(faces=FaceSelector(kind="sphere", radius_mm=INNER), pressure_mpa=PRESSURE),),
        requirements=Requirements(min_safety_factor=1, max_displacement_mm=1),
    )
    return [
        Case("shell", eighth, spec, compare, Settings(stress_tolerance=0.01, displacement_tolerance=0.002))
    ]
