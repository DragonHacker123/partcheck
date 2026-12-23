"""Consistent nodal loads, checked against integrals known in closed form."""

import math

import numpy as np
import pytest

from partcheck import MeshError, SpecError
from partcheck.loads import pressure_forces, require_supported, total_force_forces
from partcheck.mesh import Mesh, _orient_outward, mesh_volume

# One ten-node tetrahedron in C3D10 order, with legs of 2 along the axes.
CORNERS = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0], [0, 0, 2]], dtype=float)
EDGES = [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)]
TET = Mesh(
    nodes=np.vstack([CORNERS, [(CORNERS[i] + CORNERS[j]) / 2 for i, j in EDGES]]),
    tets=np.arange(10).reshape(1, 10),
    face_triangles={},
)
# Its base, z = 0, with the outward normal pointing down. Area 2.
BASE = np.array([[0, 2, 1, 6, 5, 4]])


def test_even_load_on_a_flat_triangle_goes_to_the_mid_side_nodes_only():
    """The textbook result: corners get nothing, mid-side nodes a third each."""
    forces = total_force_forces(TET, BASE, (0, 0, -9))
    assert forces[[0, 1, 2]] == pytest.approx(np.zeros((3, 3)), abs=1e-12)
    assert forces[[4, 5, 6]] == pytest.approx(np.array([[0, 0, -3]] * 3))
    assert forces[[3, 7, 8, 9]] == pytest.approx(np.zeros((4, 3)))


def test_positive_pressure_pushes_into_the_material():
    forces = pressure_forces(TET, BASE, 5.0)
    assert forces.sum(axis=0) == pytest.approx([0, 0, 5.0 * 2])
    assert pressure_forces(TET, BASE, -5.0).sum(axis=0) == pytest.approx([0, 0, -10.0])


def test_forces_on_a_curved_triangle_match_numerical_integration():
    """A bulged triangle, integrated by brute force on a fine grid instead."""
    nodes = TET.nodes.copy()
    nodes[4] += [0.1, -0.2, -0.3]
    nodes[5] += [0.15, 0.1, -0.35]
    mesh = Mesh(nodes, TET.tets, {})
    corners = nodes[BASE[0]]

    def shape(u, v):
        w = 1 - u - v
        return np.array([w * (2 * w - 1), u * (2 * u - 1), v * (2 * v - 1), 4 * w * u, 4 * u * v, 4 * v * w])

    n, step = 200, 1e-5
    expected = np.zeros((6, 3))
    for i in range(n):
        for j in range(n - i):
            for third, weight in ((1 / 3, 1.0), (2 / 3, 1.0 if i + j < n - 1 else 0.0)):
                u, v = (i + third) / n, (j + third) / n
                du = (shape(u + step, v) - shape(u - step, v)) @ corners / (2 * step)
                dv = (shape(u, v + step) - shape(u, v - step)) @ corners / (2 * step)
                expected += np.outer(shape(u, v), -2.0 * np.cross(du, dv)) * weight / (2 * n * n)
    assert pressure_forces(mesh, BASE, 2.0)[BASE[0]] == pytest.approx(expected, abs=1e-4)


def test_mesh_volume():
    assert mesh_volume(TET) == pytest.approx(8 / 6)


@pytest.mark.parametrize("given", [[0, 2, 1, 6, 5, 4], [0, 1, 2, 4, 5, 6]])
def test_triangles_are_turned_to_face_outward(given):
    """Whichever way round Gmsh lists a triangle, its normal must leave the solid."""
    outward = _orient_outward(TET.nodes, TET.tets, np.array([given]))
    assert pressure_forces(TET, outward, 1.0).sum(axis=0) == pytest.approx([0, 0, 2])
    assert sorted(outward[0]) == sorted(given)
    with pytest.raises(MeshError):
        _orient_outward(TET.nodes, TET.tets, np.array([[0, 1, 7, 4, 5, 6]]))


def fixed_dofs(nodes, axes):
    return np.array([(node, axis) for node in nodes for axis in axes])


def test_rigid_body_motion_is_detected():
    require_supported(TET, fixed_dofs([0, 1, 2], [0, 1, 2]))
    with pytest.raises(SpecError, match="3 way"):  # one point is a ball joint
        require_supported(TET, fixed_dofs([0], [0, 1, 2]))
    with pytest.raises(SpecError, match="1 way"):  # a line of points is a hinge
        require_supported(TET, fixed_dofs([0, 1, 4], [0, 1, 2]))
    with pytest.raises(SpecError, match="3 way"):  # a frictionless floor
        require_supported(TET, fixed_dofs([0, 1, 2], [2]))


def test_force_is_even_per_area_not_per_triangle():
    """Two triangles of areas 2 and 2*sqrt(3) must share the force in that ratio."""
    slanted = np.array([[1, 2, 3, 5, 9, 8]])
    forces = total_force_forces(TET, np.vstack([BASE, slanted]), (1, 0, 0))
    on_base_only = forces[[4, 6], 0].sum()
    assert on_base_only == pytest.approx(2 / 3 * 1 / (1 + math.sqrt(3)))
