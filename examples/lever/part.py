"""A lever that turns a shaft. Needs CadQuery.

python part.py writes lever.step next to this file.
"""

from pathlib import Path

import cadquery as cq

LENGTH, THICKNESS = 100.0, 12.0
HUB, SHAFT = 18.0, 10.0  # radii at one end
EYE, PIN = 11.0, 5.0  # and at the other


def make() -> cq.Workplane:
    arm = cq.Workplane("XY").center(LENGTH / 2, 0).rect(LENGTH, 16).extrude(THICKNESS)
    hub = cq.Workplane("XY").circle(HUB).extrude(THICKNESS)
    eye = cq.Workplane("XY").center(LENGTH, 0).circle(EYE).extrude(THICKNESS)
    lever = arm.union(hub).union(eye)
    # Round the internal corners where the arm meets the hub and the eye.
    x_hub = (HUB**2 - 8**2) ** 0.5
    x_eye = LENGTH - (EYE**2 - 8**2) ** 0.5
    for x in (x_hub, x_eye):
        lever = (
            lever.edges(cq.selectors.BoxSelector((x - 1, -9, -1), (x + 1, 9, THICKNESS + 1)))
            .edges("|Z")
            .fillet(6)
        )
    return lever.cut(cq.Workplane("XY").circle(SHAFT).extrude(THICKNESS)).cut(
        cq.Workplane("XY").center(LENGTH, 0).circle(PIN).extrude(THICKNESS)
    )


if __name__ == "__main__":
    cq.exporters.export(make(), str(Path(__file__).with_name("lever.step")))
