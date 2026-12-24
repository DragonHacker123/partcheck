"""What a benchmark is made of. See "Adding a benchmark" in CONTRIBUTING.md.

Each folder here has a ``benchmark.py`` with a function ``cases()`` that returns
a list of :class:`Case`. ``tests/test_benchmarks.py`` finds and runs them all.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import build123d as bd
import numpy as np

from partcheck import FaceSelector, Fixture, Material, MeshLevel, Report, Settings, Spec
from partcheck.ccx import read_frd_block

CORNER = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
E = 210_000.0  # MPa
DENSITY = 7850.0  # kg/m3


@dataclass(frozen=True)
class Compared:
    """One result next to its reference. ``got / reference`` must be from ``low`` to ``high``."""

    what: str
    got: float
    reference: float
    low: float
    high: float

    @property
    def ratio(self) -> float:
        return self.got / self.reference


@dataclass(frozen=True)
class Result:
    """The report of a finished check, and the solver's files behind it."""

    report: Report
    folder: Path

    @property
    def finest(self) -> MeshLevel:
        return self.report.levels[-1]

    def stress_at(self, point: tuple[float, float, float]) -> np.ndarray:
        """Stress at the node on this point, in MPa: xx, yy, zz, xy, yz, zx.

        The point must be a corner of the part, because only there is there
        sure to be a node.
        """
        folder = self.folder / f"mesh-{len(self.report.levels)}"
        lines = (folder / "model.inp").read_text(encoding="ascii").splitlines()
        rows = [line.split(",") for line in lines[1 : 1 + self.finest.nodes]]
        nodes = np.array([row[1:] for row in rows], dtype=float)
        away = np.linalg.norm(nodes - point, axis=1)
        nearest = int(away.argmin())
        assert away[nearest] < 1e-6 * np.abs(nodes).max(), f"no node at {point}"
        text = (folder / "static.frd").read_text(encoding="utf-8", errors="replace")
        return np.asarray(read_frd_block(text, "STRESS", 6, len(nodes))[nearest])


@dataclass(frozen=True)
class Case:
    """One check to run. ``compare`` sets its result beside the reference solution."""

    name: str
    part: bd.Shape
    spec: Spec
    compare: Callable[[Result], list[Compared]]
    settings: Settings = field(default_factory=Settings)


def steel(poissons_ratio: float) -> Material:
    return Material(
        name="benchmark steel",
        youngs_modulus_mpa=E,
        poissons_ratio=poissons_ratio,
        density_kg_m3=DENSITY,
        yield_strength_mpa=1000,
    )


def at(side: str) -> FaceSelector:
    return FaceSelector(at=side)  # type: ignore[arg-type]


def rollers(*sides: str) -> tuple[Fixture, ...]:
    """Each of these sides cannot move along its own normal: a symmetry plane, or a smooth support."""
    return tuple(Fixture(faces=at(side), axes=(side[0],)) for side in sides)  # type: ignore[arg-type]


def clamp_effect(poissons_ratio: float, width: float, length: float) -> float:
    """The most by which a rigid clamp can stiffen a cantilever, as a fraction.

    Beam theory lets the clamped section shrink sideways; a real clamp does not.
    That can raise the bending stiffness by at most 1 / (1 - nu^2), and only
    within about one width of the clamp (Saint-Venant). That stretch supplies
    1 - (1 - width / length)^3 of the tip deflection.
    """
    return poissons_ratio**2 * (1 - (1 - width / length) ** 3)


def distance_from_z_axis(level: MeshLevel) -> float:
    assert level.peak_location_mm is not None
    return math.hypot(*level.peak_location_mm[:2])
