"""The strength test: mesh, solve, refine until the answer settles, judge."""

import dataclasses
import math
import tempfile
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

import numpy as np

from . import ccx, loads
from ._validate import positive
from .errors import MeshError, SpecError
from .geometry import Part, load_step, select_faces, singular_edges
from .mesh import Floats, Ints, Mesh, mesh_part
from .report import CheckResult, MeshLevel, Report, Verdict
from .spec import ForceLoad, Spec
from .tools import Tool, find_ccx, find_gmsh

# This many meshes in a row must agree. With only two, a stress that is still
# growing can look settled by luck, because meshes differ in detail.
MIN_LEVELS = 3
# A mesh only counts if it has this many times the nodes of the one before.
# Small features can fix the element size, and two meshes that are nearly the
# same agree without proving anything. Refining by 1.5 multiplies the nodes by
# 3.4 in a chunky part, 2.3 in a thin plate and 1.5 in a slender bar.
_MIN_GROWTH = 1.4
# Second-order tetrahedra per 360 degrees of arc on the first mesh. Each spans
# 30 degrees, and the count goes up with every refinement.
_FIRST_PER_CIRCLE = 12


@dataclass(frozen=True, kw_only=True)
class Settings:
    """How hard to try, and how settled is settled.

    The tolerances are the largest relative change allowed between meshes. With
    a refinement ratio of 1.5, the peak stress at a sharp right-angled internal
    corner grows by about 20% per mesh, and at a clamped edge by about 12%, so
    a 5% tolerance tells both apart from a stress that is settling.
    """

    first_size_mm: float | None = None
    refinement_ratio: float = 1.5
    max_levels: int = 6
    max_nodes: int = 100_000
    stress_tolerance: float = 0.05
    displacement_tolerance: float = 0.02
    frequency_tolerance: float = 0.01
    timeout_s: float = 1800.0

    def __post_init__(self) -> None:
        if self.first_size_mm is not None:
            positive(self.first_size_mm, "first_size_mm")
        positive(self.timeout_s, "timeout_s")
        # Meshes that are nearly the same would agree without having converged.
        if not 1.3 <= positive(self.refinement_ratio, "refinement_ratio") <= 3:
            raise SpecError(f"refinement_ratio must be from 1.3 to 3, got {self.refinement_ratio}")
        if type(self.max_levels) is not int or self.max_levels < MIN_LEVELS:
            raise SpecError(f"max_levels must be a whole number of at least {MIN_LEVELS}")
        if type(self.max_nodes) is not int or self.max_nodes < 1:
            raise SpecError("max_nodes must be a whole number of at least 1")
        for name in ("stress_tolerance", "displacement_tolerance", "frequency_tolerance"):
            if positive(getattr(self, name), name) > 0.1:
                raise SpecError(f"{name} must not be above 0.1 (10%)")


@dataclass
class _Quantity:
    """One result followed from mesh to mesh."""

    tolerance: float
    values: list[float] = field(default_factory=list)

    @property
    def uncertainty(self) -> float:
        if len(self.values) < MIN_LEVELS:
            return math.inf
        recent = self.values[-MIN_LEVELS:]
        return max(recent) - min(recent)

    @property
    def settled(self) -> bool:
        return self.uncertainty <= self.tolerance * abs(self.values[-1])


def check(
    step_file: str | PathLike[str],
    spec: Spec,
    settings: Settings | None = None,
    *,
    work_dir: str | PathLike[str] | None = None,
) -> Report:
    """Strength-test the part in ``step_file`` against ``spec``.

    Raises a :class:`~partcheck.errors.PartcheckError` if the check cannot be
    carried out. A result that cannot be trusted is ``Verdict.INCONCLUSIVE``.

    ``work_dir`` keeps the meshes, solver input and logs for inspection. By
    default they go in a temporary folder and are deleted.
    """
    settings = settings or Settings()
    part = load_step(step_file)
    run = _Run(part, spec, settings, find_gmsh(), find_ccx())
    if work_dir is not None:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
        return run.execute(Path(work_dir).resolve())
    with tempfile.TemporaryDirectory(prefix="partcheck-", ignore_cleanup_errors=True) as folder:
        return run.execute(Path(folder).resolve())


class _Run:
    def __init__(self, part: Part, spec: Spec, settings: Settings, gmsh: Tool, ccx_tool: Tool) -> None:
        self.part, self.spec, self.settings = part, spec, settings
        self.gmsh, self.ccx = gmsh, ccx_tool
        self.fixture_faces = [select_faces(part, fixture.faces) for fixture in spec.fixtures]
        self.load_faces = [select_faces(part, load.faces) for load in spec.loads]
        fixed_faces = [face for faces in self.fixture_faces for face in faces]
        self.singular_edges = singular_edges(part, fixed_faces)
        self.stress = _Quantity(settings.stress_tolerance)
        self.displacement = _Quantity(settings.displacement_tolerance)
        self.frequency = _Quantity(settings.frequency_tolerance)
        self.levels: list[MeshLevel] = []
        self.static: ccx.StaticResult | None = None

    def execute(self, folder: Path) -> Report:
        size = self.settings.first_size_mm or _first_size(self.part, self.settings)
        ratio = self.settings.refinement_ratio
        per_circle = float(_FIRST_PER_CIRCLE)
        while True:
            level_folder = folder / f"mesh-{len(self.levels) + 1}"
            level_folder.mkdir(exist_ok=True)
            mesh = self._mesh(size, round(per_circle), level_folder)
            if self._counts(mesh):
                self._solve(mesh, size, level_folder)
                if self._settled():
                    return self._report("the results settled")
                if len(self.levels) == self.settings.max_levels:
                    return self._report(f"the limit of {len(self.levels)} meshes was reached")
            expected = max(len(mesh.nodes), self.levels[-1].nodes * self._last_growth())
            if expected > self.settings.max_nodes:
                return self._report(
                    f"the next mesh would need about {expected:.2g} nodes, "
                    f"over the limit of {self.settings.max_nodes}"
                )
            size /= ratio
            per_circle *= ratio

    def _counts(self, mesh: Mesh) -> bool:
        """Whether to solve this mesh: finer than the last, and within the limit."""
        nodes, limit = len(mesh.nodes), self.settings.max_nodes
        if not self.levels:
            if nodes > limit:
                raise MeshError(f"even the first mesh has {nodes} nodes, over the limit of {limit}")
            return True
        return _MIN_GROWTH * self.levels[-1].nodes <= nodes <= limit

    def _last_growth(self) -> float:
        if len(self.levels) < 2:
            return _MIN_GROWTH
        return self.levels[-1].nodes / self.levels[-2].nodes

    def _mesh(self, size: float, per_circle: int, folder: Path) -> Mesh:
        needed = {face for faces in self.fixture_faces + self.load_faces for face in faces}
        return mesh_part(
            self.part,
            needed,
            self.singular_edges,
            size,
            per_circle,
            self.gmsh,
            folder,
            self.settings.timeout_s,
        )

    def _solve(self, mesh: Mesh, size: float, folder: Path) -> None:
        fixed = self._fixed(mesh)
        loads.require_supported(mesh, fixed)
        ccx.write_mesh(mesh, self.spec.material, fixed, folder)

        level = MeshLevel(size_mm=size, nodes=len(mesh.nodes), elements=len(mesh.tets))
        if self.spec.requirements.need_static:
            forces = self._forces(mesh, fixed)
            result = ccx.solve_static(mesh, forces, fixed, self.ccx, folder, self.settings.timeout_s)
            peak = int(result.von_mises.argmax())
            peak_stress = float(result.von_mises[peak])
            displacement = float(np.linalg.norm(result.displacements, axis=1).max())
            level = dataclasses.replace(
                level,
                peak_von_mises_mpa=peak_stress,
                peak_location_mm=_triple(mesh.nodes[peak]),
                peak_is_on_clamp=self._on_clamp(mesh, peak),
                max_displacement_mm=displacement,
            )
            self.stress.values.append(peak_stress)
            self.displacement.values.append(displacement)
            self.static = result
        if self.spec.requirements.need_modal:
            frequencies = ccx.solve_modal(self.ccx, folder, self.settings.timeout_s)
            level = dataclasses.replace(level, frequencies_hz=tuple(frequencies))
            self.frequency.values.append(frequencies[0])
        self.levels.append(level)

    def _fixed(self, mesh: Mesh) -> Ints:
        """The restrained (node, axis) pairs, without repeats."""
        pairs: set[tuple[int, int]] = set()
        for fixture, faces in zip(self.spec.fixtures, self.fixture_faces, strict=True):
            for face in faces:
                for node in np.unique(mesh.face_triangles[face]).tolist():
                    pairs.update((node, "xyz".index(axis)) for axis in fixture.axes)
        return np.array(sorted(pairs), dtype=np.int64)

    def _on_clamp(self, mesh: Mesh, node: int) -> bool:
        """Whether the node is on a face held in all three directions."""
        return any(
            len(fixture.axes) == 3 and any((mesh.face_triangles[face] == node).any() for face in faces)
            for fixture, faces in zip(self.spec.fixtures, self.fixture_faces, strict=True)
        )

    def _forces(self, mesh: Mesh, fixed: Ints) -> Floats:
        total = np.zeros_like(mesh.nodes)
        for number, (load, faces) in enumerate(zip(self.spec.loads, self.load_faces, strict=True)):
            triangles = np.vstack([mesh.face_triangles[face] for face in faces])
            if isinstance(load, ForceLoad):
                forces = loads.total_force_forces(mesh, triangles, load.force_n)
            else:
                forces = loads.pressure_forces(mesh, triangles, load.pressure_mpa)
            carried = forces.copy()
            carried[fixed[:, 0], fixed[:, 1]] = 0
            if np.abs(carried).sum() < 1e-9 * np.abs(forces).sum():
                raise SpecError(f"loads[{number}] acts only on fixed faces, so it does not load the part")
            total += forces
        return total

    def _settled(self) -> bool:
        needs = self.spec.requirements
        return (
            (needs.min_safety_factor is None or self.stress.settled)
            and (needs.max_displacement_mm is None or self.displacement.settled)
            and (needs.min_frequency_hz is None or self.frequency.settled)
        )

    def _report(self, stopped_because: str) -> Report:
        needs, material = self.spec.requirements, self.spec.material
        checks = []
        if needs.min_safety_factor is not None:
            limit = material.yield_strength_mpa / needs.min_safety_factor
            name = f"safety factor of at least {needs.min_safety_factor:g} (peak von Mises stress)"
            checks.append(judge(name, self.stress, limit, "MPa", hint=self._stress_hint()))
        if needs.max_displacement_mm is not None:
            checks.append(judge("maximum displacement", self.displacement, needs.max_displacement_mm, "mm"))
        if needs.min_frequency_hz is not None:
            checks.append(
                judge("first natural frequency", self.frequency, needs.min_frequency_hz, "Hz", at_least=True)
            )
        last, static = self.levels[-1], self.static
        return Report(
            verdict=overall([c.verdict for c in checks]),
            checks=tuple(checks),
            levels=tuple(self.levels),
            material=material,
            safety_factor=(
                material.yield_strength_mpa / last.peak_von_mises_mpa if last.peak_von_mises_mpa else None
            ),
            applied_force_n=_triple(static.applied_force) if static else None,
            reaction_force_n=_triple(static.reaction_force) if static else None,
            stopped_because=stopped_because,
            warnings=tuple(self._warnings()),
            tool_versions={"gmsh": self.gmsh.version(), "ccx": self.ccx.version()},
        )

    def _stress_hint(self) -> str:
        last = self.levels[-1]
        assert last.peak_location_mm is not None
        where = "({:.4g}, {:.4g}, {:.4g})".format(*last.peak_location_mm)
        if last.peak_is_on_clamp:
            return (
                f"The peak is at {where}, on a clamp. A perfectly rigid clamp has an infinite "
                "stress at its edge in theory, so no mesh is fine enough."
            )
        return f"The peak is at {where}. A sharp internal corner has this effect: model its fillet."

    def _warnings(self) -> list[str]:
        warnings = []
        last = self.levels[-1]
        if self.spec.loads and not self.spec.requirements.need_static:
            warnings.append("the loads were not used: no requirement depends on them")
        if last.peak_is_on_clamp and self.stress.settled:
            warnings.append(
                "the peak stress is on a rigid clamp, where its value depends on the mesh; "
                "treat it as an estimate"
            )
        if last.peak_von_mises_mpa is not None and last.max_displacement_mm is not None:
            if (
                last.peak_von_mises_mpa > self.spec.material.yield_strength_mpa
                and self.spec.requirements.min_safety_factor is None
            ):
                warnings.append(
                    f"the peak stress of {last.peak_von_mises_mpa:.4g} MPa is above yield, "
                    "so the part may deform permanently and move further than calculated"
                )
            if last.max_displacement_mm > 0.05 * self.part.diagonal:
                warnings.append(
                    "the displacement is over 5% of the part's size, so a linear analysis may not be accurate"
                )
        return warnings


def judge(
    requirement: str,
    quantity: _Quantity,
    limit: float,
    unit: str,
    *,
    at_least: bool = False,
    hint: str = "",
) -> CheckResult:
    """Compare a quantity with its limit, allowing for discretisation error."""
    value, error = quantity.values[-1], quantity.uncertainty
    margin = value - limit if at_least else limit - value
    if not quantity.settled:
        verdict = Verdict.INCONCLUSIVE
        if len(quantity.values) < MIN_LEVELS:
            reason = f"Only {len(quantity.values)} mesh(es) fitted the node limit; {MIN_LEVELS} are needed."
        else:
            reason = (
                f"Still changing by {error / abs(value):.1%} between meshes; "
                f"{quantity.tolerance:.0%} is allowed."
            )
            reason += f" {hint}" if hint else ""
    elif abs(margin) <= error:
        verdict = Verdict.INCONCLUSIVE
        reason = "Settled, but too close to the limit to call."
    else:
        verdict = Verdict.PASS if margin > 0 else Verdict.FAIL
        reason = f"Settled to within {error / abs(value):.1%}."
    return CheckResult(requirement, verdict, value, limit, unit, error, reason)


def overall(verdicts: list[Verdict]) -> Verdict:
    """Fail if anything definitely fails; pass only if everything passes."""
    if Verdict.FAIL in verdicts:
        return Verdict.FAIL
    if Verdict.INCONCLUSIVE in verdicts:
        return Verdict.INCONCLUSIVE
    return Verdict.PASS


def _first_size(part: Part, settings: Settings) -> float:
    """A first mesh about as coarse as the part's typical thickness.

    Volume over area is a quarter of the thickness of a long square bar and half
    that of a plate. The size is raised if need be so that the minimum number of
    meshes should fit within the node limit.
    """
    thickness = 4 * part.volume / part.area
    # Second-order tetrahedral meshes have very roughly 15 nodes per size cubed.
    most_nodes = settings.max_nodes / settings.refinement_ratio ** (3 * (MIN_LEVELS - 1))
    return max(thickness, (15 * part.volume / most_nodes) ** (1 / 3))


def _triple(values: Floats) -> tuple[float, float, float]:
    x, y, z = values.tolist()
    return (x, y, z)
