"""Reading the STEP file and picking faces, using build123d."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

import build123d as bd

from .errors import GeometryError, SelectionError
from .spec import FaceSelector

_KINDS = {
    "plane": bd.GeomType.PLANE,
    "cylinder": bd.GeomType.CYLINDER,
    "cone": bd.GeomType.CONE,
    "sphere": bd.GeomType.SPHERE,
    "torus": bd.GeomType.TORUS,
}
_ANGLE_TOL_DEG = 1.0
# Relative to the part's bounding-box diagonal: looser than CAD kernel noise,
# far tighter than any real feature.
_POSITION_TOL = 1e-5
_RADIUS_TOL = 1e-4


@dataclass(frozen=True)
class Part:
    """One solid. ``faces`` is in a fixed order; code refers to faces by index."""

    solid: bd.Solid
    faces: tuple[bd.Face, ...]
    lower: tuple[float, float, float]
    upper: tuple[float, float, float]
    volume: float
    area: float

    @property
    def diagonal(self) -> float:
        return math.dist(self.lower, self.upper)


def load_step(path: str | PathLike[str]) -> Part:
    """Read a STEP file that contains exactly one solid. Lengths become mm."""
    path = Path(path)
    if not path.is_file():
        raise GeometryError(f"STEP file not found: {path}")
    try:
        shape = bd.import_step(path)
    except Exception as error:  # the kernel raises many unrelated types
        raise GeometryError(f"cannot read {path.name} as STEP: {error}") from error

    solids = shape.solids()
    if len(solids) != 1:
        # A file that is not STEP at all also arrives here, as an empty shape.
        detail = "no solid" if not solids else f"{len(solids)} solids; assemblies are not supported"
        raise GeometryError(f"{path.name} must contain exactly one solid, found {detail}")
    solid = solids[0]
    if len(shape.faces()) != len(solid.faces()):
        raise GeometryError(f"{path.name} contains loose surfaces as well as the solid")
    if not solid.is_valid or solid.volume <= 0:
        raise GeometryError(f"{path.name} contains an invalid solid; repair it in your CAD tool")

    box = solid.bounding_box()
    return Part(
        solid=solid,
        faces=tuple(solid.faces()),
        lower=(box.min.X, box.min.Y, box.min.Z),
        upper=(box.max.X, box.max.Y, box.max.Z),
        volume=solid.volume,
        area=solid.area,
    )


def select_faces(part: Part, selector: FaceSelector) -> list[int]:
    """Return the indices of the faces that match. Matching nothing is an error."""
    matches = [i for i, face in enumerate(part.faces) if _matches(part, face, selector)]
    if selector.nearest_mm is not None and matches:
        matches = [_nearest(part, matches, selector.nearest_mm)]

    described = ", ".join(f"{name}={value}" for name, value in selector.criteria().items())
    if not matches:
        raise SelectionError(f"no face matches {described}. The part's faces are:\n{describe_faces(part)}")
    if selector.count is not None and len(matches) != selector.count:
        raise SelectionError(
            f"expected {selector.count} face(s) for {described}, found {len(matches)}: {matches}. "
            f"The part's faces are:\n{describe_faces(part)}"
        )
    return matches


def singular_edges(part: Part, fixture_faces: Iterable[int]) -> list[bd.Edge]:
    """Edges where linear elasticity predicts an infinite stress.

    These are the sharp concave edges, and the outlines of fixtures that end in
    the middle of a smooth surface. The mesh has to be fine there from the
    start. A coarse one smooths the peak away, and a few coarse meshes can then
    agree with each other while all of them miss it.

    The convex outline of a clamped face is left out. It is singular too, but
    only because no real clamp is perfectly rigid: see docs/method.md.
    """
    fixed = set(fixture_faces)
    faces_at: dict[bd.Edge, set[int]] = {}
    for index, face in enumerate(part.faces):
        for edge in face.edges():
            faces_at.setdefault(edge, set()).add(index)

    found = []
    for edge in part.solid.edges():
        if edge.length <= 0:
            continue
        try:
            convexity = edge.convexity
        except ValueError:
            # It cannot be classified, so take the cautious view.
            found.append(edge)
            continue
        neighbours = faces_at.get(edge, set())
        outlines_fixture = len(neighbours) == 2 and len(neighbours & fixed) == 1
        if convexity in (bd.Convexity.CONCAVE, bd.Convexity.SADDLE) or (
            convexity == bd.Convexity.SMOOTH and outlines_fixture
        ):
            found.append(edge)
    return found


def describe_faces(part: Part) -> str:
    """One line per face, to help write a selector."""
    lines = []
    for i, face in enumerate(part.faces):
        centre = face.center(bd.CenterOf.MASS)
        text = f"  {i}: {face.geom_type.name.lower()}"
        if face.geom_type == bd.GeomType.PLANE:
            n = face.normal_at()
            text += f" normal=({n.X:.3g}, {n.Y:.3g}, {n.Z:.3g})"
        elif face.radius is not None:
            text += f" radius={face.radius:.6g}"
        text += f" centre=({centre.X:.5g}, {centre.Y:.5g}, {centre.Z:.5g}) area={face.area:.5g}"
        lines.append(text)
    return "\n".join(lines)


def _matches(part: Part, face: bd.Face, selector: FaceSelector) -> bool:
    if selector.kind is not None and face.geom_type != _KINDS[selector.kind]:
        return False
    if selector.normal is not None:
        if face.geom_type != bd.GeomType.PLANE:
            return False
        if face.normal_at().get_angle(bd.Vector(*selector.normal)) > _ANGLE_TOL_DEG:
            return False
    if selector.radius_mm is not None:
        if face.geom_type not in (bd.GeomType.CYLINDER, bd.GeomType.SPHERE) or face.radius is None:
            return False
        if abs(face.radius - selector.radius_mm) > _RADIUS_TOL * selector.radius_mm:
            return False
    return selector.at is None or _lies_on_side(part, face, selector.at)


def _lies_on_side(part: Part, face: bd.Face, side: str) -> bool:
    axis = "xyz".index(side[0])
    limit = (part.lower if side.endswith("min") else part.upper)[axis]
    box = face.bounding_box()
    tolerance = _POSITION_TOL * part.diagonal
    return all(abs(tuple(corner)[axis] - limit) <= tolerance for corner in (box.min, box.max))


def _nearest(part: Part, candidates: list[int], point: tuple[float, float, float]) -> int:
    ranked = sorted((part.faces[i].distance_to(bd.Vector(*point)), i) for i in candidates)
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] <= _POSITION_TOL * part.diagonal:
        raise SelectionError(
            f"faces {ranked[0][1]} and {ranked[1][1]} are equally close to {point}; "
            f"move the point or add a criterion. The part's faces are:\n{describe_faces(part)}"
        )
    return ranked[0][1]
