"""Strength-test CAD parts: a STEP file and a spec in, a verdict out."""

from typing import TYPE_CHECKING, Any

from .checkfile import CheckFile
from .errors import (
    GeometryError,
    MeshError,
    PartcheckError,
    SelectionError,
    SolverError,
    SpecError,
    ToolNotFoundError,
    UnknownMaterialError,
)
from .materials import BUILTIN_MATERIALS, Material, get_material
from .report import CheckResult, MeshLevel, Report, Verdict
from .settings import Settings
from .spec import FaceSelector, Fixture, ForceLoad, PressureLoad, Requirements, Spec

if TYPE_CHECKING:
    from .runner import check

__all__ = [
    "BUILTIN_MATERIALS",
    "CheckFile",
    "CheckResult",
    "FaceSelector",
    "Fixture",
    "ForceLoad",
    "GeometryError",
    "Material",
    "MeshError",
    "MeshLevel",
    "PartcheckError",
    "PressureLoad",
    "Report",
    "Requirements",
    "SelectionError",
    "Settings",
    "SolverError",
    "Spec",
    "SpecError",
    "ToolNotFoundError",
    "UnknownMaterialError",
    "Verdict",
    "check",
    "get_material",
]


def __getattr__(name: str) -> Any:
    """Import ``check`` on first use.

    It needs the CAD kernel, which takes seconds to load. Every pytest run in
    an environment with partcheck installed imports this package for its plugin.
    """
    if name == "check":
        from .runner import check

        return check
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
