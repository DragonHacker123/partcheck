"""Turning loads and fixtures on faces into values at the mesh nodes."""

from collections.abc import Callable

import numpy as np

from .errors import SpecError
from .mesh import Floats, Ints, Mesh

# Seven-point rule on a triangle, exact up to degree 5. The integrand for a
# pressure on a curved six-node triangle has degree 4, so it is exact.
_A, _B = 0.470142064105115, 0.101286507323456
_BARYCENTRIC = np.array(
    [[1 / 3, 1 / 3, 1 / 3]]
    + [[1 - 2 * _A if i == j else _A for j in range(3)] for i in range(3)]
    + [[1 - 2 * _B if i == j else _B for j in range(3)] for i in range(3)]
)
_WEIGHTS = np.array([0.225] + [0.132394152788506] * 3 + [0.125939180544827] * 3) / 2


def pressure_forces(mesh: Mesh, triangles: Ints, pressure: float) -> Floats:
    """Nodal forces equivalent to a pressure along the local surface normal."""
    return _integrate(mesh, triangles, lambda normals: -pressure * normals)


def total_force_forces(mesh: Mesh, triangles: Ints, force: tuple[float, float, float]) -> Floats:
    """Nodal forces equivalent to a total force spread evenly over the area."""
    area = float(
        np.linalg.norm(_scaled_normals(mesh, triangles), axis=2) @ _WEIGHTS @ np.ones(len(triangles))
    )
    traction = np.array(force) / area
    return _integrate(mesh, triangles, lambda n: np.linalg.norm(n, axis=2, keepdims=True) * traction)


def _integrate(mesh: Mesh, triangles: Ints, traction: Callable[[Floats], Floats]) -> Floats:
    """Consistent nodal loads: the integral of (shape function x traction).

    On a flat six-node triangle an even load gives nothing to the corners and a
    third to each mid-side node. Splitting it equally between the nodes would
    have the right total but bend the surface locally and corrupt the stress.

    ``traction`` maps outward normals, scaled by the area element, to force.
    """
    values = traction(_scaled_normals(mesh, triangles))
    per_node = np.einsum("g,gn,egi->eni", _WEIGHTS, _shape_functions(), values)
    forces = np.zeros_like(mesh.nodes)
    np.add.at(forces, triangles, per_node)
    return forces


def _scaled_normals(mesh: Mesh, triangles: Ints) -> Floats:
    """Outward normal times area element, for each triangle and Gauss point."""
    along_u, along_v = _shape_gradients()
    corners = mesh.nodes[triangles]
    return np.cross(np.einsum("gn,eni->egi", along_u, corners), np.einsum("gn,eni->egi", along_v, corners))


def _shape_functions() -> Floats:
    l0, l1, l2 = _BARYCENTRIC.T
    return np.stack(
        [l0 * (2 * l0 - 1), l1 * (2 * l1 - 1), l2 * (2 * l2 - 1), 4 * l0 * l1, 4 * l1 * l2, 4 * l2 * l0],
        axis=1,
    )


def _shape_gradients() -> tuple[Floats, Floats]:
    """Derivatives along u = l1 and v = l2, where l0 = 1 - u - v."""
    l0, l1, l2 = _BARYCENTRIC.T
    zero = np.zeros_like(l0)
    along_u = [1 - 4 * l0, 4 * l1 - 1, zero, 4 * (l0 - l1), 4 * l2, -4 * l2]
    along_v = [1 - 4 * l0, zero, 4 * l2 - 1, -4 * l1, 4 * l1, 4 * (l0 - l2)]
    return np.stack(along_u, axis=1), np.stack(along_v, axis=1)


def require_supported(mesh: Mesh, fixed: Ints) -> None:
    """Raise if the part could still move freely as a rigid body.

    ``fixed`` is an (n, 2) array of node and axis. Without this, the solver may
    return huge or arbitrary displacements instead of failing.
    """
    centre = mesh.nodes.mean(axis=0)
    scale = np.abs(mesh.nodes - centre).max()
    # Each row is how far one restrained direction moves in the six rigid-body
    # motions: three translations, then three rotations (axis x position).
    position = (mesh.nodes[fixed[:, 0]] - centre) / scale
    along = np.eye(3)[fixed[:, 1]]
    motions = np.hstack([along, np.cross(position, along)])
    singular_values = np.linalg.svd(motions, compute_uv=False)
    free = 6 - int((singular_values > 1e-6 * singular_values[0]).sum())
    if free:
        raise SpecError(
            f"the fixtures leave the part free to move in {free} way(s) as a rigid body; "
            "add fixtures or restrain more axes"
        )
