"""The strength test: mesh, solve, refine until the answer settles, judge."""

import contextlib
import dataclasses
import math
import sys
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

import numpy as np

from . import ccx, loads
from .errors import CoarseMeshError, MeshError, PartcheckError, SelectionError, SolverError, SpecError
from .geometry import Part, distance_off, face_info, held_sideways, load_step, select_faces, singular_edges
from .mesh import Floats, Ints, Mesh, mesh_part
from .report import CheckResult, FacesUsed, MeshLevel, Report, Verdict
from .settings import MIN_LEVELS, Settings
from .spec import Axis, FaceSelector, ForceLoad, PressureLoad, Spec
from .tools import Tool, find_ccx, find_gmsh

# A mesh only counts if it has this many times the nodes of the one before.
# Small features can fix the element size, and two meshes that are nearly the
# same agree without proving anything. Refining by 1.5 multiplies the nodes by
# 3.4 in a chunky part, 2.3 in a thin plate and 1.5 in a slender bar.
_MIN_GROWTH = 1.4
# Second-order tetrahedra per 360 degrees of arc on the first mesh. Each spans
# 30 degrees, and the count goes up with every refinement.
_FIRST_PER_CIRCLE = 12
# How many meshes in a row may turn out unusable before giving up.
_MOST_UNUSABLE = 3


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
    on_progress: Callable[[str], None] | None = None,
) -> Report:
    """Strength-test the part in ``step_file`` against ``spec``.

    Raises a :class:`~partcheck.errors.PartcheckError` if the check cannot be
    carried out. A result that cannot be trusted is ``Verdict.INCONCLUSIVE``.

    ``work_dir`` keeps the meshes, solver input and logs for inspection. By
    default they go in a temporary folder and are deleted. Two checks cannot use
    the same folder at once.

    ``on_progress`` is called with a line of text before each slow step.
    """
    settings = settings or Settings()
    part = load_step(step_file)
    run = _Run(part, spec, settings, find_gmsh(), find_ccx(), on_progress or _ignore)
    if work_dir is not None:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
        with _sole_use(Path(work_dir).resolve()) as chosen:
            return run.execute(chosen)
    with tempfile.TemporaryDirectory(prefix="partcheck-", ignore_cleanup_errors=True) as folder:
        return run.execute(Path(folder).resolve())


def _ignore(message: str) -> None:
    pass


@contextlib.contextmanager
def _sole_use(folder: Path) -> Iterator[Path]:
    """Keep a second check out of the folder, or each could read the other's results.

    The system drops the lock when the process ends, however it ends.
    """
    with (folder / "partcheck.lock").open("a") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise PartcheckError(f"another check is using {folder}. Give each its own work_dir") from error
        yield folder


class _Run:
    def __init__(
        self,
        part: Part,
        spec: Spec,
        settings: Settings,
        gmsh: Tool,
        ccx_tool: Tool,
        on_progress: Callable[[str], None],
    ) -> None:
        self.on_progress = on_progress
        self.part, self.spec, self.settings = part, spec, settings
        self.gmsh, self.ccx = gmsh, ccx_tool
        self.fixture_faces = [
            _select(part, fixture.faces, f"fixtures[{i}]") for i, fixture in enumerate(spec.fixtures)
        ]
        self.load_faces = [_select(part, load.faces, f"loads[{i}]") for i, load in enumerate(spec.loads)]
        self.held: dict[int, set[Axis]] = {}
        for fixture, faces in zip(spec.fixtures, self.fixture_faces, strict=True):
            for face in faces:
                self.held.setdefault(face, set()).update(fixture.axes)
        self.clamped = {face for face, axes in self.held.items() if held_sideways(part, face, axes)}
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
        unusable = 0
        while True:
            level_folder = folder / f"mesh-{len(self.levels) + 1}"
            level_folder.mkdir(exist_ok=True)
            try:
                mesh = self._mesh(size, round(per_circle), level_folder)
            except CoarseMeshError:
                # Common in thin curved parts. It is left out as if it had not
                # been tried, so three good meshes must still agree.
                unusable += 1
                if unusable == _MOST_UNUSABLE:
                    raise
                size /= ratio
                per_circle *= ratio
                continue
            unusable = 0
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
        self.on_progress(f"mesh {len(self.levels) + 1}: meshing with elements of {size:.3g} mm")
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
            self.on_progress(f"mesh {len(self.levels) + 1}: solving {len(mesh.nodes)} nodes for stress")
            result = ccx.solve_static(mesh, forces, fixed, self.ccx, folder, self.settings.timeout_s)
            peak = int(result.von_mises.argmax())
            peak_stress = float(result.von_mises[peak])
            displacement = float(np.linalg.norm(result.displacements, axis=1).max())
            if not (peak_stress > 0 and displacement > 0):
                # Zero would meet any limit, and always looks settled.
                raise SolverError("CalculiX found no stress or no movement, though the part is loaded")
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
            self.on_progress(f"mesh {len(self.levels) + 1}: solving {len(mesh.nodes)} nodes for frequencies")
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
        """Whether the node is on a face that is held sideways, not just supported."""
        return any((mesh.face_triangles[face] == node).any() for face in self.clamped)

    def _forces(self, mesh: Mesh, fixed: Ints) -> Floats:
        total = np.zeros_like(mesh.nodes)
        for number, (load, faces) in enumerate(zip(self.spec.loads, self.load_faces, strict=True)):
            triangles = np.vstack([mesh.face_triangles[face] for face in faces])
            if isinstance(load, ForceLoad):
                forces = loads.total_force_forces(mesh, triangles, load.force_n)
            else:
                forces = loads.pressure_forces(mesh, triangles, load.pressure_mpa)
            self._refuse_held(mesh, number, faces, forces)
            carried = forces.copy()
            carried[fixed[:, 0], fixed[:, 1]] = 0
            if np.abs(carried).sum() < 1e-9 * np.abs(forces).sum():
                raise SpecError(f"loads[{number}] acts only on fixed faces, so it does not load the part")
            total += forces
        return total

    def _refuse_held(self, mesh: Mesh, number: int, faces: list[int], forces: Floats) -> None:
        """Raise if a loaded face is held against its load.

        The support would take that share of the load, and the part would look
        stronger than it is.
        """
        for face in faces:
            for axis in sorted(self.held.get(face, ())):
                pushes = np.abs(forces[np.unique(mesh.face_triangles[face]), "xyz".index(axis)]).sum()
                if pushes > 1e-6 * np.abs(forces).sum():
                    everything = len(faces) == 1 and self.held[face] == {"x", "y", "z"}
                    raise SpecError(
                        f"loads[{number}] acts only on fixed faces, so it does not load the part"
                        if everything
                        else f"loads[{number}] pushes along {axis} on a face that is held along {axis} "
                        f"(number {face} in the list of faces), so the support would take that load instead "
                        "of the part. Leave the face out of the load, or do not hold it"
                    )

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
            moved = judge("maximum displacement", self.displacement, needs.max_displacement_mm, "mm")
            if moved.verdict is Verdict.PASS and self._yields():
                # The part gives way, so it moves further than a linear analysis says.
                reason = "The stress is above yield, so the part would move further than this."
                moved = dataclasses.replace(moved, verdict=Verdict.INCONCLUSIVE, reason=reason)
            checks.append(moved)
        if needs.min_frequency_hz is not None:
            checks.append(
                judge("first natural frequency", self.frequency, needs.min_frequency_hz, "Hz", at_least=True)
            )
        last, static = self.levels[-1], self.static
        faces = face_info(self.part)
        return Report(
            verdict=overall([c.verdict for c in checks]),
            checks=tuple(checks),
            levels=tuple(self.levels),
            material=material,
            fixtures=tuple(
                FacesUsed(f"held along {', '.join(fixture.axes)}", tuple(faces[i] for i in chosen))
                for fixture, chosen in zip(self.spec.fixtures, self.fixture_faces, strict=True)
            ),
            loads=tuple(
                FacesUsed(_describe_load(load), tuple(faces[i] for i in chosen))
                for load, chosen in zip(self.spec.loads, self.load_faces, strict=True)
            ),
            safety_factor=(
                material.yield_strength_mpa / last.peak_von_mises_mpa
                if last.peak_von_mises_mpa and self.stress.settled
                else None
            ),
            applied_force_n=_triple(static.applied_force) if static else None,
            reaction_force_n=_triple(static.reaction_force) if static else None,
            stopped_because=stopped_because,
            warnings=tuple(self._warnings()),
            part_size_mm=_triple(np.subtract(self.part.upper, self.part.lower)),
            tool_versions={"gmsh": self.gmsh.version(), "ccx": self.ccx.version()},
        )

    def _yields(self) -> bool:
        """Whether the peak stress is above yield on each of the last meshes.

        Not only the finest: at a sharp corner, any load gets there in the end.
        """
        return min(self.stress.values[-MIN_LEVELS:]) > self.spec.material.yield_strength_mpa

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
        items = (*self.spec.fixtures, *self.spec.loads)
        for item, chosen in zip(items, self.fixture_faces + self.load_faces, strict=True):
            point = item.faces.nearest_mm
            if point is not None and (off := distance_off(self.part, chosen[0], point)):
                warnings.append(
                    "the point ({:g}, {:g}, {:g}) mm is not on a face; ".format(*point)
                    + f"the closest one that fits is {off:.3g} mm away. Check the point and its unit"
                )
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


def _select(part: Part, selector: FaceSelector, where: str) -> list[int]:
    try:
        return select_faces(part, selector)
    except SelectionError as error:
        raise SelectionError(f"{where}: {error}") from error


def _describe_load(load: ForceLoad | PressureLoad) -> str:
    if isinstance(load, ForceLoad):
        return "force of ({:g}, {:g}, {:g}) N".format(*load.force_n)
    return f"pressure of {load.pressure_mpa:g} MPa"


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
