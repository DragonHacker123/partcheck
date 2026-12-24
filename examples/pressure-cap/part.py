"""A round cap that closes a pressurised pipe, with six bolts. Needs build123d.

python part.py writes pressure-cap.step next to this file.
"""

from pathlib import Path

import build123d as bd

FLANGE, FLANGE_THICKNESS = 50.0, 10.0  # radius, thickness
OUTSIDE, INSIDE, HEIGHT, TOP = 32.0, 25.0, 30.0, 8.0
BOLT_CIRCLE, BOLT_HOLE = 41.0, 3.3  # radii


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
        with bd.BuildSketch(), bd.PolarLocations(BOLT_CIRCLE, 6):
            bd.Circle(BOLT_HOLE)
        bd.extrude(amount=FLANGE_THICKNESS, mode=bd.Mode.SUBTRACT)
    return cap.part


if __name__ == "__main__":
    bd.export_step(make(), Path(__file__).with_name("pressure-cap.step"))
