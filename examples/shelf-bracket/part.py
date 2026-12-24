"""A shelf bracket with a cut-out, drawn from the side and extruded. Needs build123d.

python part.py writes shelf-bracket.step next to this file.
"""

from pathlib import Path

import build123d as bd

REACH, HEIGHT, WIDTH, WALL = 120.0, 90.0, 25.0, 8.0


def make() -> bd.Part:
    with bd.BuildPart() as bracket:
        with bd.BuildSketch(bd.Plane.XZ):
            bd.Polygon((0, 0), (0, -HEIGHT), (WALL, -HEIGHT), (REACH, -WALL), (REACH, 0), align=None)
            # The window leaves a wall all round. Its corners are rounded, because
            # a sharp internal corner has no finite stress in theory.
            with bd.BuildSketch(mode=bd.Mode.PRIVATE) as window:
                bd.Polygon((2 * WALL, -WALL), (2 * WALL, -58), (81, -WALL), align=None)
                bd.fillet(window.vertices(), 6)
            bd.insert(window.sketch, mode=bd.Mode.SUBTRACT)
        bd.extrude(amount=WIDTH)
    return bracket.part


if __name__ == "__main__":
    bd.export_step(make(), Path(__file__).with_name("shelf-bracket.step"))
