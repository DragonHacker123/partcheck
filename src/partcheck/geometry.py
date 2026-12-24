"""Reading the STEP file and picking faces, using build123d."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import get_args

import build123d as bd
from nanocct.IFSelect import IFSelect_ReturnStatus
from nanocct.STEPConstruct import STEPConstruct_ExternRefs
from nanocct.STEPControl import STEPControl_Reader

from .errors import GeometryError, SelectionError
from .spec import FaceSelector, Side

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
# A side of the bounding box is never thicker than this share of the part, or the
# top of a very thin sheet would include its bottom.
_SIDE_TOL = 1e-2
# Parts of a STEP file that describe how it looks, or notes on it. CAD programs
# often write these badly, and the shape does not depend on them.
_NOT_SHAPE = ("StepVisual_", "StepDimTol_", "StepAP", "StepKinematics_", "StepFEA_", "StepElement_")
_NO_VOLUME = 1e-10  # relative to the area times the diagonal
_SOLID_KINDS = ("StepShape_ManifoldSolidBrep", "StepShape_BrepWithVoids", "StepShape_FacetedBrep")
# suggest_selectors rounds points to 0.001 mm, which moves them by less than this.
_ROUNDING_MM = 1e-3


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
    _refuse_damage(path)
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
    box = solid.bounding_box()
    # Rounding can turn a volume of nothing into a tiny one.
    least = _NO_VOLUME * solid.area * math.dist(_xyz(box.min), _xyz(box.max))
    if not solid.is_valid or solid.volume <= least:
        raise GeometryError(f"{path.name} contains an invalid solid; repair it in your CAD tool")

    return Part(
        solid=solid,
        faces=tuple(solid.faces()),
        lower=(box.min.X, box.min.Y, box.min.Z),
        upper=(box.max.X, box.max.Y, box.max.Z),
        volume=solid.volume,
        area=solid.area,
    )


def _refuse_damage(path: Path) -> None:
    """Raise an error if part of the file is missing or cannot be understood.

    The CAD kernel carries on without whatever it could not read. That can lose
    a solid without a word, or crash the whole process, so look before asking it
    to build any shapes.
    """
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise GeometryError(f"cannot read {path.name} as STEP: it is damaged, cut short or not a STEP file")
    model = reader.WS().Model()
    solids = 0
    for number in range(1, model.NbEntities() + 1):
        kind = model.Value(number).DynamicType().Name()
        if model.IsErrorEntity(number) and not kind.startswith(_NOT_SHAPE):
            raise GeometryError(
                f"{path.name} is damaged: its {kind.split('_', 1)[-1]} refers to something that is "
                "missing or wrong. Export the part again"
            )
        solids += kind in _SOLID_KINDS
    if solids > 1:
        raise GeometryError(
            f"{path.name} must contain exactly one solid, found {solids} solids; assemblies are not supported"
        )


def refuse_external_files(path: str | PathLike[str]) -> None:
    """Raise an error if the STEP file takes geometry from other files.

    ``load_step`` follows such references wherever they point. That is fine for
    a person's own part, but not for a program that may only read some folders.
    This asks the CAD kernel, because STEP can write a reference in several ways.
    """
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        # Asking an empty reader for references would crash the process.
        raise GeometryError(f"cannot read {Path(path).name} as STEP")
    references = STEPConstruct_ExternRefs(reader.WS())
    references.LoadExternRefs()
    if references.NbExternRefs():
        raise GeometryError(
            f"{Path(path).name} takes geometry from other files, which is not allowed here. "
            "Export the part as one STEP file"
        )


def select_faces(part: Part, selector: FaceSelector) -> list[int]:
    """Return the indices of the faces that match. Matching nothing is an error."""
    matches = [i for i, face in enumerate(part.faces) if _matches(part, face, selector)]
    if selector.nearest_mm is not None and matches:
        matches = [_nearest(part, matches, selector.nearest_mm)]
        if selector.criteria().keys() == {"nearest_mm"}:  # nothing else says which face is meant
            _refuse_point_off_plane(part, matches[0], selector.nearest_mm)

    described = ", ".join(f"{name}={value}" for name, value in selector.criteria().items())
    if not matches:
        raise SelectionError(f"no face matches {described}. The part's faces are:\n{describe_faces(part)}")
    if selector.count is not None and len(matches) != selector.count:
        raise SelectionError(
            f"expected {selector.count} face(s) for {described}, found {len(matches)}: {matches}. "
            f"The part's faces are:\n{describe_faces(part)}"
        )
    return matches


def distance_off(part: Part, index: int, point: tuple[float, float, float]) -> float:
    """How far a point is from a face, or 0 if it is on it to within a rounded coordinate."""
    distance = part.faces[index].distance_to(bd.Vector(*point))
    return distance if distance > _ROUNDING_MM + _POSITION_TOL * part.diagonal else 0.0


def _refuse_point_off_plane(part: Part, index: int, point: tuple[float, float, float]) -> None:
    """Raise if the point is above or below the flat face that it chose.

    Such a point is a slip, often in its unit, and there is always some face
    that is nearest. A point in the plane may be in a hole in the face, and one
    off a curved face may be on its axis: those are sensible ways to point.
    """
    face = part.faces[index]
    if face.geom_type != bd.GeomType.PLANE:
        return
    height = abs((bd.Vector(*point) - face.center(bd.CenterOf.MASS)).dot(face.normal_at()))
    if height > _ROUNDING_MM + _POSITION_TOL * part.diagonal:
        raise SelectionError(
            "the point ({:g}, {:g}, {:g}) mm is not on a face. ".format(*point)
            + f"The nearest, number {index}, is flat and {height:.3g} mm away. Check the point and its unit. "
            f"The part's faces are:\n{describe_faces(part)}"
        )


def held_sideways(part: Part, index: int, axes: Iterable[str]) -> bool:
    """Whether holding a face along these axes stops it from sliding or shrinking.

    That is true of anything but a flat face held along its own normal, which is
    a frictionless support or a symmetry plane.
    """
    face = part.faces[index]
    if face.geom_type != bd.GeomType.PLANE:
        return True
    normal = _xyz(face.normal_at())
    return any(abs(normal["xyz".index(axis)]) < math.cos(math.radians(_ANGLE_TOL_DEG)) for axis in axes)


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


@dataclass(frozen=True)
class FaceInfo:
    """What a person needs to know to pick this face. ``centre`` is the centroid."""

    index: int
    kind: str
    area_mm2: float
    centre_mm: tuple[float, float, float]
    normal: tuple[float, float, float] | None
    radius_mm: float | None


def face_info(part: Part) -> list[FaceInfo]:
    found = []
    for i, face in enumerate(part.faces):
        flat = face.geom_type == bd.GeomType.PLANE
        centre = face.center(bd.CenterOf.MASS)
        found.append(
            FaceInfo(
                index=i,
                kind=face.geom_type.name.lower(),
                area_mm2=face.area,
                centre_mm=(centre.X, centre.Y, centre.Z),
                normal=_xyz(face.normal_at()) if flat else None,
                radius_mm=None if flat else face.radius,
            )
        )
    return found


def describe_faces(part: Part) -> str:
    """One line per face, to help write a selector."""
    lines = []
    for face in face_info(part):
        text = f"  {face.index}: {face.kind}"
        if face.normal is not None:
            text += " normal=({:.3g}, {:.3g}, {:.3g})".format(*face.normal)
        elif face.radius_mm is not None:
            text += f" radius={face.radius_mm:.6g}"
        text += " centre=({:.5g}, {:.5g}, {:.5g})".format(*face.centre_mm) + f" area={face.area_mm2:.5g}"
        lines.append(text)
    return "\n".join(lines)


def suggest_selectors(part: Part) -> list[FaceSelector | None]:
    """For each face, a selector that picks it and nothing else.

    A side of the bounding box if the face is the only one there, otherwise a
    point on the face. None if no point tried is clearly closest to the face.
    """
    alone: dict[int, FaceSelector] = {}
    for side in get_args(Side):
        there = [i for i, face in enumerate(part.faces) if _lies_on_side(part, face, side)]
        if len(there) == 1:
            alone[there[0]] = FaceSelector(at=side)
    boxes = [face.bounding_box() for face in part.faces]
    return [alone.get(i) or _nearest_selector(part, i, boxes) for i in range(len(part.faces))]


def _nearest_selector(part: Part, index: int, boxes: list[bd.BoundBox]) -> FaceSelector | None:
    # The centroid is no use here: that of a round hole is in the air, and may
    # be closer to another face. So may the middle of a face with a hole in it.
    for u, v in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.75), (0.25, 0.75), (0.75, 0.25), (0.05, 0.05)):
        x, y, z = (round(value, 3) + 0.0 for value in _xyz(part.faces[index].position_at(u, v)))
        point = (x, y, z)
        # Only a face whose bounding box is this close can be as close itself.
        reach = part.faces[index].distance_to(bd.Vector(*point)) + 2 * _POSITION_TOL * part.diagonal
        near = [i for i, box in enumerate(boxes) if i == index or _box_distance(box, point) <= reach]
        try:
            if _nearest(part, near, point) == index:
                return FaceSelector(nearest_mm=point)
        except SelectionError:
            continue
    return None


def _box_distance(box: bd.BoundBox, point: tuple[float, float, float]) -> float:
    low, high = _xyz(box.min), _xyz(box.max)
    return math.hypot(*(max(a - p, 0.0, p - b) for a, p, b in zip(low, point, high, strict=True)))


def _xyz(vector: bd.Vector) -> tuple[float, float, float]:
    return (vector.X, vector.Y, vector.Z)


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
    thickness = part.upper[axis] - part.lower[axis]
    tolerance = min(_POSITION_TOL * part.diagonal, _SIDE_TOL * thickness)
    return all(abs(tuple(corner)[axis] - limit) <= tolerance for corner in (box.min, box.max))


def _nearest(part: Part, candidates: list[int], point: tuple[float, float, float]) -> int:
    ranked = sorted((part.faces[i].distance_to(bd.Vector(*point)), i) for i in candidates)
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] <= _POSITION_TOL * part.diagonal:
        raise SelectionError(
            f"faces {ranked[0][1]} and {ranked[1][1]} are equally close to {point}; "
            f"move the point or add a criterion. The part's faces are:\n{describe_faces(part)}"
        )
    return ranked[0][1]
