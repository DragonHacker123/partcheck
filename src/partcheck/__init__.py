"""Strength-test CAD parts: a STEP file and a spec in, a verdict out."""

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
from .runner import Settings, check
from .spec import FaceSelector, Fixture, ForceLoad, PressureLoad, Requirements, Spec

__all__ = [
    "BUILTIN_MATERIALS",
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
