"""Test parts, and shorthand for the specs that go with them."""

from pathlib import Path

import build123d as bd

from partcheck import FaceSelector, Fixture, ForceLoad, Requirements, Spec, get_material
from partcheck.mesh import Mesh, mesh_part

CORNER = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
STEEL = get_material("steel-s235")


def box(length: float, width: float, height: float) -> bd.Solid:
    """A box with one corner at the origin."""
    return bd.Solid.make_box(length, width, height)


def bracket(
    fillet_radius: float | None,
    length: float = 50,
    width: float = 15,
    thickness: float = 6,
    height: float = 50,
) -> bd.Solid:
    """An L-shaped bracket whose inner corner is filleted, or left sharp."""
    shape = bd.Box(length, width, thickness, align=CORNER) + bd.Box(thickness, width, height, align=CORNER)
    if fillet_radius is not None:
        inner = [edge for edge in shape.edges() if edge.convexity == bd.Convexity.CONCAVE]
        shape = bd.fillet(inner, fillet_radius)
    return shape.solids()[0]


def save(shape: bd.Shape, folder: Path, unit: bd.Unit = bd.Unit.MM) -> Path:
    path = folder / "part-under-test.step"
    assert bd.export_step(shape, path, unit=unit)
    return path


def at(side: str) -> FaceSelector:
    return FaceSelector(at=side)  # type: ignore[arg-type]


def clamped(fixed: str, loaded: str, force: tuple[float, float, float], **requirements: float) -> Spec:
    """A steel part clamped on one side of its bounding box and pushed on another."""
    return Spec(
        material=STEEL,
        fixtures=(Fixture(faces=at(fixed)),),
        loads=(ForceLoad(faces=at(loaded), force_n=force),),
        requirements=Requirements(**requirements),
    )


def mesh_all_faces(part, gmsh, folder: Path, size: float, per_circle: int = 12) -> Mesh:
    return mesh_part(part, range(len(part.faces)), [], size, per_circle, gmsh, folder, 60)
