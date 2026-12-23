"""Does partcheck's toolchain work? Finds each program and gives it a real job."""

import tempfile
from dataclasses import dataclass
from pathlib import Path

import build123d as bd
import numpy as np

from . import ccx, loads
from .errors import PartcheckError
from .geometry import load_step, select_faces
from .materials import Material
from .mesh import Mesh, mesh_part
from .spec import FaceSelector
from .tools import Tool, find_ccx, find_gmsh

_TIMEOUT_S = 120.0
_SIZE = (20.0, 5.0, 5.0)  # mm
_FORCE = 1000.0  # N
# With no sideways contraction, a clamped bar in tension stretches evenly. Any
# correct solver gives exactly F L / (E A), whatever the mesh.
_MATERIAL = Material(
    name="test", youngs_modulus_mpa=200_000, poissons_ratio=0, density_kg_m3=7850, yield_strength_mpa=250
)


@dataclass(frozen=True)
class Diagnosis:
    """What was found out about one program."""

    name: str
    ok: bool
    detail: str


def diagnose() -> list[Diagnosis]:
    with tempfile.TemporaryDirectory(prefix="partcheck-doctor-", ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        mesh, fixed, loaded = None, 0, 0
        try:
            gmsh = find_gmsh()
            bd.export_step(bd.Solid.make_box(*_SIZE), folder / "bar.step")
            part = load_step(folder / "bar.step")
            (fixed,) = select_faces(part, FaceSelector(at="xmin"))
            (loaded,) = select_faces(part, FaceSelector(at="xmax"))
            mesh = mesh_part(part, [fixed, loaded], [], 5, 12, gmsh, folder, _TIMEOUT_S)
            results = [Diagnosis("Gmsh", True, f"{_describe(gmsh)}; meshed a test bar")]
        except PartcheckError as error:
            results = [Diagnosis("Gmsh", False, str(error))]
        try:
            solver = find_ccx()
            if mesh is None:
                detail = f"{_describe(solver)}; not tested, because that needs a mesh from Gmsh"
                results.append(Diagnosis("CalculiX", False, detail))
            else:
                _solve(solver, mesh, fixed, loaded, folder)
                results.append(
                    Diagnosis("CalculiX", True, f"{_describe(solver)}; solved a test bar correctly")
                )
        except PartcheckError as error:
            results.append(Diagnosis("CalculiX", False, str(error)))
    return results


def _solve(solver: Tool, mesh: Mesh, fixed_face: int, loaded_face: int, folder: Path) -> None:
    nodes = np.unique(mesh.face_triangles[fixed_face]).tolist()
    fixed = np.array([(node, axis) for node in nodes for axis in range(3)], dtype=np.int64)
    forces = loads.total_force_forces(mesh, mesh.face_triangles[loaded_face], (_FORCE, 0.0, 0.0))
    ccx.write_mesh(mesh, _MATERIAL, fixed, folder)
    result = ccx.solve_static(mesh, forces, fixed, solver, folder, _TIMEOUT_S)
    ccx.solve_modal(solver, folder, _TIMEOUT_S)
    length, width, height = _SIZE
    expected = _FORCE * length / (_MATERIAL.youngs_modulus_mpa * width * height)
    found = float(result.displacements[:, 0].max())
    if abs(found - expected) > 0.001 * expected:
        raise PartcheckError(
            f"{solver.command[0]} gives wrong answers: "
            f"a test bar stretched {found:.6g} mm, not {expected:.6g} mm"
        )


def _describe(tool: Tool) -> str:
    return f"version {tool.version()}, {' '.join(tool.command)}"
