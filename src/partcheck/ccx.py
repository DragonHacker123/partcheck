"""Writing CalculiX input, running it and reading its results.

Consistent units: mm, N, MPa, tonne, second. Frequencies then come out in Hz.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .errors import SolverError
from .materials import Material
from .mesh import Floats, Ints, Mesh
from .tools import Tool, run, tail

_KG_M3_TO_TONNE_MM3 = 1e-12
_FLOAT = r"[-+]?\d+\.\d+E[-+]\d+"
_BALANCE_TOL = 1e-3
MODE_COUNT = 5


@dataclass(frozen=True)
class StaticResult:
    displacements: Floats  # (nodes, 3), mm
    von_mises: Floats  # (nodes,), MPa
    applied_force: Floats  # (3,), N
    reaction_force: Floats  # (3,), N


def write_mesh(mesh: Mesh, material: Material, fixed: Ints, folder: Path) -> None:
    """Write everything the static and modal analyses share."""
    lines = ["*NODE, NSET=ALL"]
    lines += [f"{i},{x:.12e},{y:.12e},{z:.12e}" for i, (x, y, z) in enumerate(mesh.nodes.tolist(), start=1)]
    lines += ["*ELEMENT, TYPE=C3D10, ELSET=PART"]
    lines += [",".join(map(str, [i, *tet])) for i, tet in enumerate((mesh.tets + 1).tolist(), start=1)]
    lines += ["*NSET, NSET=FIXED"]
    lines += [str(node + 1) for node in np.unique(fixed[:, 0]).tolist()]
    lines += [
        "*MATERIAL, NAME=MATERIAL",
        "*ELASTIC",
        f"{material.youngs_modulus_mpa:.12e},{material.poissons_ratio:.12e}",
        "*DENSITY",
        f"{material.density_kg_m3 * _KG_M3_TO_TONNE_MM3:.12e}",
        "*SOLID SECTION, ELSET=PART, MATERIAL=MATERIAL",
        "*BOUNDARY",
    ]
    lines += [f"{node + 1},{axis + 1},{axis + 1}" for node, axis in fixed.tolist()]
    _write(folder / "model.inp", lines)


def solve_static(
    mesh: Mesh, forces: Floats, fixed: Ints, ccx: Tool, folder: Path, timeout_s: float
) -> StaticResult:
    lines = ["*INCLUDE, INPUT=model.inp", "*STEP", "*STATIC", "*CLOAD"]
    for node, axis in np.argwhere(forces != 0).tolist():
        lines.append(f"{node + 1},{axis + 1},{forces[node, axis]:.12e}")
    lines += [
        "*NODE FILE",
        "U",
        "*EL FILE",
        "S",
        "*NODE PRINT, NSET=FIXED, TOTALS=ONLY",
        "RF",
        "*END STEP",
    ]
    _write(folder / "static.inp", lines)
    _run_ccx(ccx, "static", folder, timeout_s, ["static.frd", "static.dat"])

    frd = _read(folder / "static.frd")
    displacements = read_frd_block(frd, "DISP", 3, len(mesh.nodes))
    stress = read_frd_block(frd, "STRESS", 6, len(mesh.nodes))
    at_fixtures = read_total_force(_read(folder / "static.dat"))

    # CalculiX's total at the fixed nodes includes any load applied to them.
    on_fixed_nodes = forces[np.unique(fixed[:, 0])].sum(axis=0)
    applied = forces.sum(axis=0)
    reaction = at_fixtures - on_fixed_nodes
    # Compare with the sum of magnitudes: balanced loads can have no net force.
    # Written so that a NaN fails too.
    if not np.abs(applied + reaction).max() <= _BALANCE_TOL * np.abs(forces).sum():
        raise SolverError(f"reactions {reaction} do not balance the applied force {applied}")
    return StaticResult(displacements, von_mises(stress), applied, reaction)


def solve_modal(ccx: Tool, folder: Path, timeout_s: float) -> list[float]:
    """The lowest natural frequencies in Hz, in ascending order."""
    _write(
        folder / "modal.inp",
        ["*INCLUDE, INPUT=model.inp", "*STEP", "*FREQUENCY", str(MODE_COUNT), "*END STEP"],
    )
    _run_ccx(ccx, "modal", folder, timeout_s, ["modal.dat"])
    return read_frequencies(_read(folder / "modal.dat"))


def von_mises(stress: Floats) -> Floats:
    """From CalculiX's component order: xx, yy, zz, xy, yz, zx."""
    xx, yy, zz, xy, yz, zx = stress.T
    direct = ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) / 2
    return np.asarray(np.sqrt(direct + 3 * (xy**2 + yz**2 + zx**2)))


def read_frd_block(text: str, name: str, columns: int, node_count: int) -> Floats:
    """Read one nodal result, such as DISP, from a .frd file.

    Every node must have a finite value for every component: a missing or NaN
    value would otherwise vanish when the peak is taken.
    """
    # Data lines are fixed width with no separators: " -1", node, 12-wide values.
    lines = iter(text.splitlines())
    values = np.full((node_count, columns), np.nan)
    found = False
    for line in lines:
        if line.startswith(" -4") and line.split()[1] == name:
            if found:
                raise SolverError(f"CalculiX wrote more than one {name} result")
            found = True
            _read_rows(lines, name, values)
    if not found:
        raise SolverError(f"CalculiX wrote no {name} result")
    if not np.isfinite(values).all():
        raise SolverError(f"CalculiX's {name} result has missing or non-finite values")
    return values


def _read_rows(lines: Iterator[str], name: str, values: Floats) -> None:
    for line in lines:
        if line.startswith(" -3"):
            return
        if line.startswith(" -1"):
            row = [float(value) for value in re.findall(_FLOAT, line[13:])]
            node = int(line[3:13])
            if len(row) < values.shape[1] or not 1 <= node <= len(values):
                raise SolverError(f"cannot read CalculiX's {name} result: {line!r}")
            values[node - 1] = row[: values.shape[1]]
    raise SolverError(f"CalculiX's {name} result is cut short")


def read_total_force(text: str) -> Floats:
    """Read the total force on the fixed nodes from a .dat file."""
    found = re.search(rf"total force.*?\n\s*({_FLOAT})\s*({_FLOAT})\s*({_FLOAT})", text)
    if not found:
        raise SolverError("CalculiX wrote no reaction force")
    return np.array([float(value) for value in found.groups()])


def read_frequencies(text: str) -> list[float]:
    """Read natural frequencies in Hz from a .dat file."""
    _, heading, table = text.partition("E I G E N V A L U E   O U T P U T")
    if not heading:
        raise SolverError("CalculiX wrote no eigenvalues")
    table = table.split("P A R T I C I P A T I O N")[0]
    # mode number, eigenvalue, rad/s, Hz, imaginary part
    rows = re.findall(
        rf"^\s*(\d+)\s*({_FLOAT})\s*({_FLOAT})\s*({_FLOAT})\s*({_FLOAT})\s*$", table, re.MULTILINE
    )
    if not rows:
        raise SolverError("CalculiX wrote no eigenvalues")
    eigenvalues = [float(row[1]) for row in rows]
    if min(eigenvalues) <= 0:
        raise SolverError(f"CalculiX found an eigenvalue that is not positive: {eigenvalues}")
    return sorted(float(row[3]) for row in rows)


def _run_ccx(ccx: Tool, job: str, folder: Path, timeout_s: float, writes: Sequence[str]) -> None:
    output = run(ccx, ["-i", job], folder, timeout_s, SolverError, writes)
    # CalculiX can report an error and still exit normally.
    if "*ERROR" in output or "Job finished" not in output:
        errors = "\n".join(line for line in output.splitlines() if "*ERROR" in line)
        raise SolverError(f"CalculiX did not finish the {job} analysis:\n{errors or tail(output)}")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _write(path: Path, lines: Iterable[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
