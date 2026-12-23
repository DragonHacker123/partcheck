"""Numbers with units, as written in a check file.

A bare number is in the default unit of its field. A string may give a unit,
which must measure the right thing: "0.5 in" is a length and "0.5 N" is not.
"""

import math
import re
from dataclasses import dataclass
from typing import Any

from .errors import SpecError

_POUND_FORCE = 4.4482216152605  # newtons, exact by definition
_SQUARE_INCH = 645.16  # mm2


@dataclass(frozen=True)
class Dimension:
    """What a field measures. ``units`` maps each unit to its size in the default."""

    name: str
    default: str
    units: dict[str, float]


LENGTH = Dimension("length", "mm", {"mm": 1, "um": 1e-3, "cm": 10, "m": 1000, "in": 25.4})
FORCE = Dimension("force", "N", {"N": 1, "kN": 1e3, "MN": 1e6, "kgf": 9.80665, "lbf": _POUND_FORCE})
PRESSURE = Dimension(
    "pressure",
    "MPa",
    {
        "MPa": 1,
        "Pa": 1e-6,
        "kPa": 1e-3,
        "GPa": 1e3,
        "N/mm2": 1,
        "N/mm^2": 1,
        "bar": 0.1,
        "psi": _POUND_FORCE / _SQUARE_INCH,
        "ksi": 1000 * _POUND_FORCE / _SQUARE_INCH,
    },
)
FREQUENCY = Dimension("frequency", "Hz", {"Hz": 1, "kHz": 1e3})
DENSITY = Dimension("density", "kg/m3", {"kg/m3": 1, "kg/m^3": 1, "g/cm3": 1000, "g/cm^3": 1000})
TIME = Dimension("time", "s", {"s": 1, "min": 60, "h": 3600})
PLAIN = Dimension("plain number", "", {})

DIMENSIONS = (LENGTH, FORCE, PRESSURE, FREQUENCY, DENSITY, TIME, PLAIN)

# Matched against stripped text. The length limit bounds the time that a
# hostile value can take: patterns like this slow down on long near-matches.
_QUANTITY = re.compile(r"([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*(.*)")
_MAX_LENGTH = 100


def quantity(value: Any, dimension: Dimension, where: str) -> float:
    """Return ``value`` in the default unit of ``dimension``."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise SpecError(f"{where}: expected {_expected(dimension)}, got {value!r}")
    unit = ""
    if isinstance(value, str):
        if len(value) > _MAX_LENGTH:
            raise SpecError(f"{where}: expected {_expected(dimension)}, got {len(value)} characters of text")
        match = _QUANTITY.fullmatch(value.strip())
        if match is None:
            raise SpecError(f"{where}: expected {_expected(dimension)}, got {value!r}")
        number, unit = float(match[1]), match[2]
    else:
        try:
            number = float(value)
        except OverflowError:
            number = math.inf
    if unit:
        number *= _factor(unit, dimension, where)
    if not math.isfinite(number):
        raise SpecError(f"{where}: {value!r} is not a finite number")
    return number


def _factor(unit: str, dimension: Dimension, where: str) -> float:
    if unit in dimension.units:
        return dimension.units[unit]
    if dimension is PLAIN:
        raise SpecError(f"{where}: this has no unit, so remove {unit!r}")
    for other in DIMENSIONS:
        if unit in other.units:
            raise SpecError(
                f"{where}: {unit!r} is a unit of {other.name}, but this is a {dimension.name}. "
                f"Use one of {_units(dimension)}"
            )
    close = [known for known in dimension.units if known.lower() == unit.lower()]
    hint = f"Did you mean {close[0]!r}? " if close else ""
    raise SpecError(f"{where}: unknown unit {unit!r}. {hint}Use one of {_units(dimension)}")


def _expected(dimension: Dimension) -> str:
    if dimension is PLAIN:
        return "a number"
    return f"a {dimension.name} such as 5 (in {dimension.default}) or '5 {dimension.default}'"


def _units(dimension: Dimension) -> str:
    return ", ".join(dimension.units)
