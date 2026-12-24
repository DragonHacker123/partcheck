"""A quarter of a round cap that closes a pressurised pipe, with four bolts. Needs build123d.

The other quarters are the same, and so is their load, so one is enough: it needs a quarter of
the elements. The check file holds the two cut faces as symmetry planes.

python part.py writes pressure-cap.step next to this file.
"""

from pathlib import Path

import build123d as bd

FLANGE, FLANGE_THICKNESS = 50.0, 10.0  # radius, thickness
OUTSIDE, INSIDE, HEIGHT, TOP = 32.0, 25.0, 30.0, 8.0
BOLT_CIRCLE, BOLT_HOLE = 41.0, 4.5  # radii


def make() -> bd.Part:
    with bd.BuildPart() as cap:
        with bd.BuildSketch():
            bd.Circle(FLANGE)
        bd.extrude(amount=FLANGE_THICKNESS)
        with bd.BuildSketch():
            bd.Circle(OUTSIDE)
        bd.extrude(amount=HEIGHT)
        with bd.BuildSketch():
            bd.Circle(INSIDE)
        bd.extrude(amount=HEIGHT - TOP, mode=bd.Mode.SUBTRACT)
        circles = cap.edges().filter_by(bd.GeomType.CIRCLE)
        inner = [e for e in circles if e.convexity == bd.Convexity.CONCAVE]
        bd.fillet(inner, 4)
        with bd.BuildSketch(), bd.PolarLocations(BOLT_CIRCLE, 4, start_angle=45):
            bd.Circle(BOLT_HOLE)
        bd.extrude(amount=FLANGE_THICKNESS, mode=bd.Mode.SUBTRACT)
        with bd.Locations((0, 0, 0)):
            bd.Box(FLANGE, FLANGE, HEIGHT, align=(bd.Align.MIN,) * 3, mode=bd.Mode.INTERSECT)
    return cap.part


if __name__ == "__main__":
    bd.export_step(make(), Path(__file__).with_name("pressure-cap.step"))
