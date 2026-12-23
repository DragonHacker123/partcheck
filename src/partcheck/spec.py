"""The spec: what the part is made of, how it is held and loaded, what it must do.

Units are fixed and appear in the field names: millimetres, newtons,
megapascals, hertz and kg/m3.

A spec is plain data. Faces are described by :class:`FaceSelector`, never by an
expression, so loading a spec cannot run code from it.
"""

import dataclasses
import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Any, Literal, get_args

from ._validate import Vector3, number, positive, vector
from .errors import SpecError
from .materials import Material, get_material

SurfaceKind = Literal["plane", "cylinder", "cone", "sphere", "torus"]
Side = Literal["xmin", "xmax", "ymin", "ymax", "zmin", "zmax"]
Axis = Literal["x", "y", "z"]


@dataclass(frozen=True, kw_only=True)
class FaceSelector:
    """Picks faces of the part. A face must satisfy every criterion given.

    kind
        Type of the underlying surface.
    normal
        Outward direction of a flat face, to within one degree. Any length.
    radius_mm
        Radius of a cylindrical or spherical face.
    at
        Faces lying flat on that side of the part's bounding box.
    nearest_mm
        Of the faces that are left, the one closest to this point.
    count
        Not a criterion but a guard: the number of faces that must match.
    """

    kind: SurfaceKind | None = None
    normal: Vector3 | None = None
    radius_mm: float | None = None
    at: Side | None = None
    nearest_mm: Vector3 | None = None
    count: int | None = None

    def __post_init__(self) -> None:
        if self.kind is not None and self.kind not in get_args(SurfaceKind):
            raise SpecError(f"kind must be one of {get_args(SurfaceKind)}, got {self.kind!r}")
        if self.at is not None and self.at not in get_args(Side):
            raise SpecError(f"at must be one of {get_args(Side)}, got {self.at!r}")
        if self.normal is not None:
            object.__setattr__(self, "normal", vector(self.normal, "normal", nonzero=True))
        if self.radius_mm is not None:
            object.__setattr__(self, "radius_mm", positive(self.radius_mm, "radius_mm"))
        if self.nearest_mm is not None:
            object.__setattr__(self, "nearest_mm", vector(self.nearest_mm, "nearest_mm"))
        if self.count is not None and (type(self.count) is not int or self.count < 1):
            raise SpecError(f"count must be a whole number of at least 1, got {self.count!r}")
        if not self.criteria():
            raise SpecError("a face selector needs at least one of kind, normal, radius_mm, at, nearest_mm")

    def criteria(self) -> dict[str, Any]:
        """The criteria that were given, for error messages and reports."""
        given = {f.name: getattr(self, f.name) for f in dataclasses.fields(self) if f.name != "count"}
        return {name: value for name, value in given.items() if value is not None}


@dataclass(frozen=True, kw_only=True)
class Fixture:
    """Faces held at zero displacement along the listed global axes.

    All three axes make a rigid clamp. One axis makes a frictionless support or
    a symmetry plane, if the face is perpendicular to that axis.
    """

    faces: FaceSelector
    axes: tuple[Axis, ...] = ("x", "y", "z")

    def __post_init__(self) -> None:
        _require_selector(self.faces)
        if not isinstance(self.axes, (list, tuple)) or not self.axes:
            raise SpecError(f"axes must be a non-empty list, got {self.axes!r}")
        axes = tuple(self.axes)
        if any(axis not in get_args(Axis) for axis in axes) or len(set(axes)) != len(axes):
            raise SpecError(f"axes must be distinct values from {get_args(Axis)}, got {self.axes!r}")
        object.__setattr__(self, "axes", axes)


@dataclass(frozen=True, kw_only=True)
class ForceLoad:
    """A total force in newtons, spread evenly over the area of the faces."""

    faces: FaceSelector
    force_n: Vector3

    def __post_init__(self) -> None:
        _require_selector(self.faces)
        object.__setattr__(self, "force_n", vector(self.force_n, "force_n", nonzero=True))


@dataclass(frozen=True, kw_only=True)
class PressureLoad:
    """A pressure in MPa, acting at each point along the local face normal.

    Positive pressure pushes into the material; negative pressure pulls on it.
    """

    faces: FaceSelector
    pressure_mpa: float

    def __post_init__(self) -> None:
        _require_selector(self.faces)
        value = number(self.pressure_mpa, "pressure_mpa")
        if value == 0:
            raise SpecError("pressure_mpa must not be zero")
        object.__setattr__(self, "pressure_mpa", value)


Load = ForceLoad | PressureLoad


@dataclass(frozen=True, kw_only=True)
class Requirements:
    """What the part must achieve. At least one is needed.

    min_safety_factor
        Yield strength divided by the peak von Mises stress.
    max_displacement_mm
        Largest displacement magnitude anywhere in the part.
    min_frequency_hz
        First natural frequency of the unloaded part, held by its fixtures.
    """

    min_safety_factor: float | None = None
    max_displacement_mm: float | None = None
    min_frequency_hz: float | None = None

    def __post_init__(self) -> None:
        given = False
        for field in dataclasses.fields(self):
            value = getattr(self, field.name)
            if value is not None:
                given = True
                object.__setattr__(self, field.name, positive(value, field.name))
        if not given:
            raise SpecError("requirements must include at least one requirement")
        if self.min_safety_factor is not None and self.min_safety_factor < 1:
            raise SpecError(
                "min_safety_factor must be at least 1: below that the part yields, "
                "and a linear analysis no longer applies"
            )

    @property
    def need_static(self) -> bool:
        return self.min_safety_factor is not None or self.max_displacement_mm is not None

    @property
    def need_modal(self) -> bool:
        return self.min_frequency_hz is not None


@dataclass(frozen=True, kw_only=True)
class Spec:
    material: Material
    fixtures: tuple[Fixture, ...]
    requirements: Requirements
    loads: tuple[Load, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.material, Material):
            raise SpecError(
                f"material must be a Material, got {self.material!r}. "
                "Use get_material(name) for a built-in one"
            )
        object.__setattr__(self, "fixtures", _typed_tuple(self.fixtures, (Fixture,), "fixtures"))
        object.__setattr__(self, "loads", _typed_tuple(self.loads, (ForceLoad, PressureLoad), "loads"))
        if not isinstance(self.requirements, Requirements):
            raise SpecError(f"requirements must be a Requirements, got {self.requirements!r}")
        if not self.fixtures:
            raise SpecError("the spec needs at least one fixture")
        if self.requirements.need_static and not self.loads:
            raise SpecError("a safety factor or displacement requirement needs at least one load")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Spec":
        """Build a spec from plain data. Unknown keys are errors, not ignored."""
        _check_keys(cls, data, "spec")
        values = dict(data)
        if isinstance(values["material"], Mapping):
            values["material"] = _build(Material, values["material"], "material")
        else:
            values["material"] = get_material(values["material"])
        values["fixtures"] = [
            _build_on_faces(Fixture, item, f"fixtures[{i}]")
            for i, item in enumerate(_as_list(values["fixtures"], "fixtures"))
        ]
        values["loads"] = [
            _build_load(item, f"loads[{i}]")
            for i, item in enumerate(_as_list(values.get("loads", []), "loads"))
        ]
        values["requirements"] = _build(Requirements, values["requirements"], "requirements")
        return cls(**values)

    @classmethod
    def from_file(cls, path: str | PathLike[str]) -> "Spec":
        """Read a spec from a ``.toml`` or ``.json`` file."""
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix not in (".toml", ".json"):
            hint = " Use CheckFile.load for YAML" if suffix in (".yaml", ".yml") else ""
            raise SpecError(f"spec file must be .toml or .json, got {path.name!r}.{hint}")
        text = path.read_text(encoding="utf-8")
        try:
            data = tomllib.loads(text) if suffix == ".toml" else json.loads(text)
        except ValueError as error:  # both parsers' errors derive from ValueError
            raise SpecError(f"{path.name} is not valid {suffix[1:].upper()}: {error}") from error
        return cls.from_dict(data)


_LOAD_TYPES: dict[str, type[ForceLoad] | type[PressureLoad]] = {
    "force": ForceLoad,
    "pressure": PressureLoad,
}


def _require_selector(faces: object) -> None:
    if not isinstance(faces, FaceSelector):
        raise SpecError(f"faces must be a FaceSelector, got {faces!r}")


def _typed_tuple(value: Any, types: tuple[type, ...], name: str) -> tuple[Any, ...]:
    items = tuple(_as_list(value, name))
    for item in items:
        if not isinstance(item, types):
            raise SpecError(f"{name} must hold {' or '.join(t.__name__ for t in types)}, got {item!r}")
    return items


def _as_list(value: Any, name: str) -> list[Any] | tuple[Any, ...]:
    if not isinstance(value, (list, tuple)):
        raise SpecError(f"{name} must be a list, got {value!r}")
    return value


def _check_keys(cls: Any, data: Any, where: str) -> None:
    if not isinstance(data, Mapping):
        raise SpecError(f"{where} must be a table of keys and values, got {data!r}")
    fields = {f.name: f for f in dataclasses.fields(cls)}
    unknown = [str(key) for key in data if key not in fields]
    if unknown:
        raise SpecError(f"{where}: unknown key(s) {', '.join(unknown)}. Allowed: {', '.join(fields)}")
    missing = [name for name, f in fields.items() if name not in data and f.default is dataclasses.MISSING]
    if missing:
        raise SpecError(f"{where}: missing key(s) {', '.join(missing)}")


def _build(cls: Any, data: Any, where: str) -> Any:
    _check_keys(cls, data, where)
    try:
        return cls(**data)
    except SpecError as error:
        raise type(error)(f"{where}: {error}") from error


def _build_on_faces(cls: Any, data: Any, where: str) -> Any:
    _check_keys(cls, data, where)
    return _build(cls, {**data, "faces": _build(FaceSelector, data["faces"], f"{where}.faces")}, where)


def _build_load(data: Any, where: str) -> Any:
    if not isinstance(data, Mapping):
        raise SpecError(f"{where} must be a table of keys and values, got {data!r}")
    rest = dict(data)
    kind = rest.pop("type", None)
    if not isinstance(kind, str) or kind not in _LOAD_TYPES:
        raise SpecError(f"{where}: type must be one of {', '.join(_LOAD_TYPES)}, got {kind!r}")
    return _build_on_faces(_LOAD_TYPES[kind], rest, where)
