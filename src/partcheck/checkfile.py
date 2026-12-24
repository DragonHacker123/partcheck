"""Check files: a part and its spec in one YAML file.

This is the format people write by hand, documented in docs/check-files.md and
in the JSON Schema next to this module. It is turned into a
:class:`~partcheck.spec.Spec`, which does the engineering checks.

Every problem is a :class:`SpecError` that names the field and says how to fix
it. The file is data: nothing in it is ever evaluated.
"""

import dataclasses
import difflib
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Any, get_args

import yaml

from .errors import PartcheckError, SpecError
from .materials import Material, get_material
from .report import Report
from .settings import Settings
from .spec import (
    Axis,
    FaceSelector,
    Fixture,
    ForceLoad,
    Load,
    PressureLoad,
    Requirements,
    Side,
    Spec,
    SurfaceKind,
)
from .units import DENSITY, FORCE, FREQUENCY, LENGTH, PLAIN, PRESSURE, TIME, Dimension, quantity

FORMAT_VERSION = 1

# STEP files have no "up", so these follow the usual convention that Z is up
# and the front view looks along +Y.
SIDE_NAMES: dict[str, Side] = {
    **{side: side for side in get_args(Side)},
    "top": "zmax",
    "bottom": "zmin",
    "left": "xmin",
    "right": "xmax",
    "front": "ymin",
    "back": "ymax",
}

_TOP_KEYS = ("version", "part", "material", "fix", "load", "require", "settings")
_SELECTOR_KEYS = ("at", "kind", "normal", "radius", "nearest", "count")
_MATERIAL_UNITS = {
    "youngs_modulus": ("youngs_modulus_mpa", PRESSURE),
    "poissons_ratio": ("poissons_ratio", PLAIN),
    "density": ("density_kg_m3", DENSITY),
    "yield_strength": ("yield_strength_mpa", PRESSURE),
}
# Key in the file: field of Requirements, comparison, dimension.
_REQUIREMENTS: dict[str, tuple[str, str, Dimension]] = {
    "safety_factor": ("min_safety_factor", ">=", PLAIN),
    "max_displacement": ("max_displacement_mm", "<=", LENGTH),
    "first_frequency": ("min_frequency_hz", ">=", FREQUENCY),
}
_EXAMPLES = {
    "part": "part: bracket.step",
    "material": "material: aluminium-6061-t6",
    "fix": "fix: bottom",
    "load": "load: {faces: top, force: [0, 0, -500]}",
    "require": 'require: {safety_factor: ">= 2"}',
    "faces": "faces: top",
    "youngs_modulus": "youngs_modulus: 70 GPa",
    "poissons_ratio": "poissons_ratio: 0.33",
    "density": "density: 2700 kg/m3",
    "yield_strength": "yield_strength: 240 MPa",
    "name": "name: supplier batch 12",
}


@dataclass(frozen=True, kw_only=True)
class CheckFile:
    """A loaded check file. ``part`` is resolved relative to the file's folder."""

    path: Path
    part: Path
    spec: Spec
    settings: Settings

    @classmethod
    def load(cls, path: str | PathLike[str]) -> "CheckFile":
        """Read a ``.yaml`` file. A mistake in it is a :class:`SpecError`."""
        path = Path(path)
        with _naming(path.name):
            text = _read_text(path)
        return cls.parse(text, path)

    @classmethod
    def parse(
        cls, text: str, path: str | PathLike[str], find_part: Callable[[Path], Path] | None = None
    ) -> "CheckFile":
        """Read the text of a check file that belongs at ``path``.

        ``find_part`` is given the path of the part and returns the file to use
        for it, or raises a :class:`SpecError`. By default the file must exist.
        """
        path = Path(path)
        with _naming(path.name):
            return _parse(_parse_yaml(text), path, find_part or _existing_part)

    def run(
        self,
        *,
        work_dir: str | PathLike[str] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> Report:
        """Check the part. See :func:`partcheck.check`."""
        from .runner import check  # loads the CAD kernel, which takes seconds

        try:
            return check(self.part, self.spec, self.settings, work_dir=work_dir, on_progress=on_progress)
        except PartcheckError as error:
            # The runner knows these by the names of the Python API.
            message = re.sub(r"^fixtures(?=\[)", "fix", re.sub(r"^loads(?=\[)", "load", str(error)))
            raise type(error)(f"{self.path.name}: {message}") from error


def _parse(data: Any, path: Path, find_part: Callable[[Path], Path]) -> CheckFile:
    if not isinstance(data, Mapping):
        raise SpecError(f"the file must hold keys and values, such as '{_EXAMPLES['part']}'")
    if "version" in data:
        # First, because in another version any other key may be different.
        version = data["version"]
        if type(version) is not int or version != FORMAT_VERSION:
            raise SpecError(
                f"version: this partcheck reads format version {FORMAT_VERSION}, got {version!r}. "
                f"Write 'version: {FORMAT_VERSION}', or install a partcheck that supports the newer format"
            )
    _check_keys(data, _TOP_KEYS, ("part", "material", "fix", "require"), "")

    requirements = _requirements(data["require"])
    fixtures = [_fixture(item, where) for item, where in _items(data["fix"], "fix")]
    if requirements.need_static and "load" not in data:
        raise SpecError(
            "load: missing. safety_factor and max_displacement need at least one load. "
            f"Add for example '{_EXAMPLES['load']}'"
        )
    loads = [_load(item, where) for item, where in _items(data["load"], "load")] if "load" in data else []
    return CheckFile(
        path=path,
        part=_part(data["part"], path, find_part),
        spec=Spec(
            material=_material(data["material"]),
            fixtures=tuple(fixtures),
            loads=tuple(loads),
            requirements=requirements,
        ),
        settings=_settings(data.get("settings", {})),
    )


def _part(value: Any, path: Path, find_part: Callable[[Path], Path]) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise SpecError(f"part: expected the path of a STEP file, got {value!r}")
    return find_part(path.parent / value)


def _existing_part(part: Path) -> Path:
    if not part.is_file():
        raise SpecError(
            f"part: file not found: {part}. A relative path starts from the folder that holds this file"
        )
    return part


def _material(value: Any) -> Material:
    if not isinstance(value, Mapping):
        with _naming("material"):
            return get_material(value)
    keys = ("name", *_MATERIAL_UNITS)
    _check_keys(value, keys, keys, "material")
    values: dict[str, Any] = {
        field: quantity(value[key], dimension, f"material.{key}")
        for key, (field, dimension) in _MATERIAL_UNITS.items()
    }
    with _naming("material"):
        return Material(name=value["name"], **values)


def _fixture(value: Any, where: str) -> Fixture:
    faces, rest = _faces(value, ("axes",), where)
    if "axes" not in rest:
        return Fixture(faces=faces)
    axes = rest["axes"]
    if (
        not isinstance(axes, list)
        or not axes
        or any(axis not in get_args(Axis) for axis in axes)
        or len(set(axes)) != len(axes)
    ):
        raise SpecError(f"{where}.axes: expected a list of different axes, such as [x, y, z], got {axes!r}")
    return Fixture(faces=faces, axes=tuple(axes))


def _load(value: Any, where: str) -> Load:
    if not isinstance(value, Mapping):
        raise SpecError(f"{where}: expected faces and a force or pressure, such as '{_EXAMPLES['load']}'")
    faces, rest = _faces(value, ("force", "pressure"), where)
    if len(rest) != 1:
        problem = "has both force and pressure" if rest else "has no force or pressure"
        raise SpecError(f"{where}: {problem}. Give exactly one; for both, write two loads")
    if "force" in rest:
        force = _vector(rest["force"], FORCE, f"{where}.force")
        if not any(force):
            raise SpecError(f"{where}.force: must not be zero. Remove the load if there is none")
        return ForceLoad(faces=faces, force_n=force)
    pressure = quantity(rest["pressure"], PRESSURE, f"{where}.pressure")
    if pressure == 0:
        raise SpecError(f"{where}.pressure: must not be zero. Remove the load if there is none")
    return PressureLoad(faces=faces, pressure_mpa=pressure)


def _faces(value: Any, others: tuple[str, ...], where: str) -> tuple[FaceSelector, dict[str, Any]]:
    """Split a fixture or load into its faces and its other keys.

    The selector is either under ``faces`` or written straight into the item.
    """
    if not isinstance(value, Mapping):
        return _selector(value, where), {}
    rest = {key: value[key] for key in others if key in value}
    if "faces" in value:
        extra = [key for key in value if key in _SELECTOR_KEYS]
        if extra:
            raise SpecError(f"{where}.{extra[0]}: move this inside faces, next to what is already there")
        _check_keys(value, ("faces", *others), (), where)
        return _selector(value["faces"], f"{where}.faces"), rest
    _check_keys(value, ("faces", *_SELECTOR_KEYS, *others), (), where)
    inline = {key: item for key, item in value.items() if key not in others}
    if not inline:
        raise SpecError(f"{where}: does not say which faces. Add for example '{_EXAMPLES['faces']}'")
    return _selector(inline, where), rest


def parse_selector(value: Any, where: str = "selector") -> FaceSelector:
    """Read a selector as it would be written in a check file.

    That is a side, a mapping, or the text of a mapping: ``"{radius: 4 mm}"``.
    """
    if isinstance(value, str) and value.lstrip().startswith("{"):
        with _naming(where):
            value = _parse_yaml(value)
    return _selector(value, where)


def selector_data(selector: FaceSelector) -> str | dict[str, Any]:
    """The opposite: what to write in a check file to get this selector."""
    given = selector.criteria()
    if selector.count is not None:
        given["count"] = selector.count
    # The names in the Python API carry their units; those in a check file do not.
    data = {name.removesuffix("_mm"): list(v) if isinstance(v, tuple) else v for name, v in given.items()}
    if selector.at is None:
        return data
    side = next(name for name, side in reversed(SIDE_NAMES.items()) if side == selector.at)
    return side if data.keys() == {"at"} else {**data, "at": side}


def _selector(value: Any, where: str) -> FaceSelector:
    if not isinstance(value, Mapping):
        return FaceSelector(at=_side(value, where))
    _check_keys(value, _SELECTOR_KEYS, (), where)
    if not set(value) - {"count"}:
        raise SpecError(
            f"{where}: needs at least one of {', '.join(k for k in _SELECTOR_KEYS if k != 'count')}"
        )
    given: dict[str, Any] = {}
    if "at" in value:
        given["at"] = _side(value["at"], f"{where}.at")
    if "kind" in value:
        if value["kind"] not in get_args(SurfaceKind):
            raise SpecError(
                f"{where}.kind: expected one of {', '.join(get_args(SurfaceKind))}, got {value['kind']!r}"
            )
        given["kind"] = value["kind"]
    if "normal" in value:
        given["normal"] = _vector(value["normal"], PLAIN, f"{where}.normal")
        if not any(given["normal"]):
            raise SpecError(f"{where}.normal: must not be zero. Use for example [0, 0, 1]")
    if "radius" in value:
        given["radius_mm"] = _positive(value["radius"], LENGTH, f"{where}.radius")
    if "nearest" in value:
        given["nearest_mm"] = _vector(value["nearest"], LENGTH, f"{where}.nearest")
    if "count" in value:
        given["count"] = _whole(value["count"], f"{where}.count")
    return FaceSelector(**given)


def _side(value: Any, where: str) -> Side:
    if isinstance(value, str) and value in SIDE_NAMES:
        return SIDE_NAMES[value]
    raise SpecError(
        f"{where}: expected a side ({', '.join(SIDE_NAMES)}), got {value!r}."
        f"{_did_you_mean(value, SIDE_NAMES)} To choose faces another way, use for example "
        "{nearest: [0, 0, 2.5]} or {radius: 4}"
    )


def _requirements(value: Any) -> Requirements:
    if not isinstance(value, Mapping) or not value:
        raise SpecError(f"require: expected at least one of {', '.join(_REQUIREMENTS)}, got {value!r}")
    _check_keys(value, tuple(_REQUIREMENTS), (), "require")
    limits = {}
    for key, text in value.items():
        field, comparison, dimension = _REQUIREMENTS[key]
        limits[field] = _limit(text, comparison, dimension, f"require.{key}")
    if limits.get("min_safety_factor", 1) < 1:
        raise SpecError(
            "require.safety_factor: must be at least 1. Below that the part yields, "
            "and a linear analysis no longer applies"
        )
    return Requirements(**limits)


def _limit(value: Any, comparison: str, dimension: Dimension, where: str) -> float:
    """Parse a comparison such as ``"<= 0.5 mm"`` and return its limit."""
    unit = f" {dimension.default}" if dimension.default else ""
    match = re.fullmatch(r"\s*([<>=!]*)(.*)", value, re.DOTALL) if isinstance(value, str) else None
    given, rest = (match[1], match[2]) if match else ("", value)
    if given != comparison:
        what = "a minimum" if comparison == ">=" else "a maximum"
        example = f'"{comparison} 2{unit}"'
        if not isinstance(value, (Mapping, list)) and value is not None and str(rest).strip():
            example = f'"{comparison} {str(rest).strip()}"'
        raise SpecError(f"{where}: this is {what}, so write it as {example}, got {value!r}")
    return _positive(rest, dimension, where)


def _settings(value: Any) -> Settings:
    if not isinstance(value, Mapping):
        raise SpecError(f"settings: expected keys and values, such as 'max_nodes: 50000', got {value!r}")
    _check_keys(value, ("max_nodes", "timeout"), (), "settings")
    settings = Settings()
    if "max_nodes" in value:
        nodes = _whole(value["max_nodes"], "settings.max_nodes")
        settings = dataclasses.replace(settings, max_nodes=nodes)
    if "timeout" in value:
        timeout = _positive(value["timeout"], TIME, "settings.timeout")
        settings = dataclasses.replace(settings, timeout_s=timeout)
    return settings


def _items(value: Any, where: str) -> list[tuple[Any, str]]:
    """One item, or a list of them, each with the name to use in errors."""
    if value is None or value == []:
        raise SpecError(f"{where}: is empty. Add for example '{_EXAMPLES[where]}'")
    if isinstance(value, list):
        return [(item, f"{where}[{i}]") for i, item in enumerate(value)]
    return [(value, where)]


def _vector(value: Any, dimension: Dimension, where: str) -> tuple[float, float, float]:
    if not isinstance(value, list) or len(value) != 3:
        raise SpecError(f"{where}: expected three numbers [x, y, z], got {value!r}")
    x, y, z = (quantity(item, dimension, f"{where}[{i}]") for i, item in enumerate(value))
    return (x, y, z)


def _positive(value: Any, dimension: Dimension, where: str) -> float:
    result = quantity(value, dimension, where)
    if result <= 0:
        raise SpecError(f"{where}: must be greater than zero, got {value!r}")
    return result


def _whole(value: Any, where: str) -> int:
    if type(value) is not int or value < 1:
        raise SpecError(f"{where}: expected a whole number of at least 1, got {value!r}")
    return value


def _check_keys(
    data: Mapping[Any, Any], allowed: Collection[str], needed: Collection[str], where: str
) -> None:
    prefix = f"{where}." if where else ""
    for key in data:
        if key in allowed:
            continue
        if key == "index" and "nearest" in allowed:
            raise SpecError(
                f"{prefix}index: faces cannot be chosen by number, because the numbers change when the "
                "part does. Use the selector that 'partcheck inspect' prints for the face"
            )
        raise SpecError(
            f"{prefix}{key}: unknown key.{_did_you_mean(key, allowed)} Allowed here: {', '.join(allowed)}"
        )
    for key in needed:
        if key not in data:
            raise SpecError(f"{prefix}{key}: missing. Add for example '{_EXAMPLES[key]}'")


def _did_you_mean(value: Any, known: Collection[str]) -> str:
    close = difflib.get_close_matches(str(value).lower(), known, n=1, cutoff=0.5)
    return f" Did you mean {close[0]!r}?" if close else ""


@contextmanager
def _naming(where: str) -> Iterator[None]:
    """Put the name of the field in front of an error from the core library."""
    try:
        yield
    except SpecError as error:
        raise type(error)(f"{where}: {error}") from error


class _Loader(yaml.SafeLoader):
    """Reads only what a check file needs, so that nothing is misread quietly.

    PyYAML follows YAML 1.1, where 010 is eight, 1:30 is ninety, "on" is true
    and a repeated key replaces the first. Here 010 is ten, the next two are
    plain text and a repeated key is an error. Aliases are refused, because a
    few of them can expand into an error message of any size.
    """

    yaml_implicit_resolvers: dict[Any, Any] = {}  # noqa: RUF012  (drops PyYAML's own)

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node:
        if self.check_event(yaml.AliasEvent):
            mark = self.peek_event().start_mark  # type: ignore[no-untyped-call]
            raise yaml.constructor.ConstructorError(None, None, "aliases (*name) are not supported", mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag != "tag:yaml.org,2002:str":
                raise yaml.constructor.ConstructorError(None, None, "keys must be words", key_node.start_mark)
            if key_node.value in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key_node.value!r} is given twice", key_node.start_mark
                )
            seen.add(key_node.value)
        return super().construct_mapping(node, deep)


for _tag, _pattern, _first in (
    ("int", r"[-+]?(?:0|[1-9][0-9]*)", "-+0123456789"),
    ("float", r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?", "-+.0123456789"),
    ("bool", r"true|false", "tf"),
    ("null", r"~|null|", ["~", "n", ""]),
):
    _Loader.add_implicit_resolver(f"tag:yaml.org,2002:{_tag}", re.compile(rf"(?:{_pattern})\Z"), list(_first))


def _read_text(path: Path) -> str:
    if path.suffix.lower() not in (".yaml", ".yml"):
        raise SpecError("a check file must end in .yaml or .yml")
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise SpecError(f"file not found: {path}") from error
    except (OSError, UnicodeDecodeError) as error:
        raise SpecError(f"cannot read {path}: {error}") from error


def _parse_yaml(text: str) -> Any:
    try:
        return yaml.load(text, Loader=_Loader)  # a stricter SafeLoader
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark
        place = f"line {mark.line + 1}, column {mark.column + 1}: " if mark else ""
        # YAML gives an unquoted ">" a meaning of its own.
        line = text.split("\n")[mark.line] if mark else ""
        hint = '. Put quotes round a comparison: ">= 2"' if re.search(r":\s*>", line) else ""
        raise SpecError(f"not valid YAML: {place}{error.problem or error.context}{hint}") from error
    except RecursionError as error:
        raise SpecError("not valid YAML: nested too deeply") from error
    except (yaml.YAMLError, ValueError) as error:
        raise SpecError(f"not valid YAML: {error}") from error
