"""Verdicts and the numbers behind them."""

import dataclasses
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .materials import Material


class Verdict(Enum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class CheckResult:
    """One requirement compared with the result from the finest mesh.

    ``uncertainty`` is the spread of the results from the last three meshes, in
    the same unit as ``value``. It is infinite if there were fewer than three.
    """

    requirement: str
    verdict: Verdict
    value: float
    limit: float
    unit: str
    uncertainty: float
    reason: str


@dataclass(frozen=True)
class MeshLevel:
    """Results from one mesh. Quantities that were not needed are None."""

    size_mm: float
    nodes: int
    elements: int
    peak_von_mises_mpa: float | None = None
    peak_location_mm: tuple[float, float, float] | None = None
    peak_is_on_clamp: bool | None = None
    max_displacement_mm: float | None = None
    frequencies_hz: tuple[float, ...] = ()


@dataclass(frozen=True)
class Report:
    verdict: Verdict
    checks: tuple[CheckResult, ...]
    levels: tuple[MeshLevel, ...]
    material: Material
    safety_factor: float | None
    applied_force_n: tuple[float, float, float] | None
    reaction_force_n: tuple[float, float, float] | None
    stopped_because: str
    warnings: tuple[str, ...]
    tool_versions: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        """Plain data, ready for ``json.dumps``. Infinite values become None."""
        return _plain(dataclasses.asdict(self))  # type: ignore[no-any-return]

    def __str__(self) -> str:
        lines = [f"{self.verdict.value.upper()} ({self.material.name})"]
        for check in self.checks:
            lines.append(
                f"  {check.requirement}: {check.verdict.value}: {check.value:.4g} {check.unit} "
                f"(+/- {check.uncertainty:.2g}), limit {check.limit:.4g} {check.unit}. {check.reason}"
            )
        if self.safety_factor is not None:
            lines.append(f"  safety factor: {self.safety_factor:.3g}")
        lines.append(f"  meshes: {len(self.levels)}, stopped because {self.stopped_because}")
        for level in self.levels:
            text = f"    {level.size_mm:.3g} mm, {level.nodes} nodes:"
            if level.peak_von_mises_mpa is not None:
                text += f" peak stress {level.peak_von_mises_mpa:.4g} MPa,"
                text += f" displacement {level.max_displacement_mm:.4g} mm,"
            if level.frequencies_hz:
                text += f" first frequency {level.frequencies_hz[0]:.5g} Hz,"
            lines.append(text.rstrip(","))
        lines += [f"  warning: {warning}" for warning in self.warnings]
        return "\n".join(lines)


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, float) and value in (float("inf"), float("-inf")):
        return None
    return value
