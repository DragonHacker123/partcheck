"""Small validators shared by the input dataclasses."""

import math
from typing import Any

from .errors import SpecError

Vector3 = tuple[float, float, float]


def number(value: Any, name: str) -> float:
    """Return ``value`` as a finite float. Strings and booleans are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SpecError(f"{name} must be a number, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise SpecError(f"{name} must be finite, got {value!r}")
    return result


def positive(value: Any, name: str) -> float:
    result = number(value, name)
    if result <= 0:
        raise SpecError(f"{name} must be greater than zero, got {value!r}")
    return result


def vector(value: Any, name: str, *, nonzero: bool = False) -> Vector3:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SpecError(f"{name} must be a list of three numbers, got {value!r}")
    x, y, z = (number(component, f"{name}[{i}]") for i, component in enumerate(value))
    if nonzero and x == y == z == 0:
        raise SpecError(f"{name} must not be the zero vector")
    return (x, y, z)
