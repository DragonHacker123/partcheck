"""Second-order tetrahedral meshing with Gmsh, run as a separate program."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import build123d as bd
import numpy as np
from numpy.typing import NDArray

from .errors import CoarseMeshError, MeshError
from .geometry import Part
from .tools import Tool, run

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]

# Gmsh and CalculiX number a ten-node tetrahedron alike, except that the last
# two mid-edge nodes are swapped.
_GMSH_TO_C3D10 = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]
# Reverses a six-node triangle's direction: corners 0,1,2 then mids 01,12,20.
_FLIP_TRIANGLE = [0, 2, 1, 5, 4, 3]
_GMSH_TRIANGLE6 = 9
_GMSH_TET10 = 11

# Curved second-order elements follow a CAD surface closely even when coarse, so
# a mesh volume further off than this means that something is wrong.
_VOLUME_TOL = 0.01

# Algorithm3D=1 on one thread gives the same mesh for the same input every time.
# Without that, a convergence check could differ between two runs. The size has
# to be set on the points as well: MeshSizeMax alone leaves Gmsh's default in
# place, a tenth of the part's diagonal, and any larger size is ignored.
_GEO_TEMPLATE = """\
SetFactory("OpenCASCADE");
General.NumThreads = 1;
Merge "part.brep";
MeshSize {{ PointsOf {{ Volume{{:}}; }} }} = {size:.17g};
Mesh.MeshSizeMax = {size:.17g};
Mesh.MeshSizeFromCurvature = {per_circle};
Mesh.ElementOrder = 2;
Mesh.HighOrderOptimize = 1;
Mesh.Algorithm3D = 1;
Mesh.MshFileVersion = 2.2;
Mesh.Binary = 0;
Mesh.SaveAll = 1;
{refinement}s() = Surface{{:}};
v() = Volume{{:}};
Printf("%g", #v()) > "surfaces.txt";
For i In {{0:#s()-1}}
  m = Mass Surface{{s(i)}};
  c() = CenterOfMass Surface{{s(i)}};
  Printf("%.17g %.17g %.17g %.17g %.17g", s(i), m, c(0), c(1), c(2)) >> "surfaces.txt";
EndFor
Mesh 3;
Save "part.msh";
"""

# Finds the listed edges among Gmsh's curves by length and centroid, then makes
# the element size grow from "fine" at those curves to "coarse" away from them.
_REFINEMENT_TEMPLATE = """\
length() = {{{length}}};
x() = {{{x}}};
y() = {{{y}}};
z() = {{{z}}};
curves() = Curve{{:}};
near() = {{}};
For i In {{0:#curves()-1}}
  m = Mass Curve{{curves(i)}};
  c() = CenterOfMass Curve{{curves(i)}};
  For j In {{0:#length()-1}}
    If (Fabs(m - length(j)) < {tolerance:.17g} && Fabs(c(0) - x(j)) < {tolerance:.17g} && Fabs(c(1) - y(j)) < {tolerance:.17g} && Fabs(c(2) - z(j)) < {tolerance:.17g})
      near() += {{curves(i)}};
    EndIf
  EndFor
EndFor
Printf("%g", #near()) > "refined.txt";
Field[1] = Distance;
Field[1].CurvesList = {{near()}};
Field[1].Sampling = {sampling};
Field[2] = Threshold;
Field[2].InField = 1;
Field[2].SizeMin = {fine:.17g};
Field[2].SizeMax = {coarse:.17g};
Field[2].DistMin = {fine:.17g};
Field[2].DistMax = {coarse:.17g};
Background Field = 2;
"""  # noqa: E501
# How much smaller than the general size the elements at those edges are.
_EDGE_REFINEMENT = 4


@dataclass(frozen=True)
class Mesh:
    """Nodes, ten-node tetrahedra and the triangles on the faces asked for.

    ``tets`` is in CalculiX's C3D10 node order. ``face_triangles`` is keyed by
    index into ``Part.faces``, and every triangle is ordered so that its normal
    points out of the material.
    """

    nodes: Floats
    tets: Ints
    face_triangles: dict[int, Ints]


def mesh_part(
    part: Part,
    faces: Iterable[int],
    refined_edges: Sequence[bd.Edge],
    size_mm: float,
    per_circle: int,
    gmsh: Tool,
    folder: Path,
    timeout_s: float,
) -> Mesh:
    """Mesh the part with elements of at most ``size_mm``.

    ``per_circle`` is how many elements would go round a full circle, so that
    small holes and fillets get small elements whatever the overall size.
    Elements along ``refined_edges`` are four times smaller than ``size_mm``.
    """
    # BREP is the CAD kernel's own format. It has no units to misread, and Gmsh
    # sees exactly the solid that the faces were selected on.
    if not bd.export_brep(part.solid, folder / "part.brep"):
        raise MeshError("could not write the part for Gmsh")
    (folder / "part.geo").write_text(
        _GEO_TEMPLATE.format(
            size=size_mm,
            per_circle=per_circle,
            refinement=_refinement(part, refined_edges, size_mm),
        ),
        encoding="ascii",
        newline="\n",
    )
    writes = ["part.msh", "surfaces.txt", *(["refined.txt"] if refined_edges else [])]
    try:
        run(gmsh, ["-", "part.geo"], folder, timeout_s, MeshError, writes)
    except MeshError as error:
        if "Optimization failed" in str(error):  # Gmsh could not straighten out its curved elements
            raise CoarseMeshError(str(error)) from error
        raise

    if refined_edges:
        found = float((folder / "refined.txt").read_text(encoding="ascii"))
        if found < len(refined_edges):
            raise MeshError(f"Gmsh recognised {found:g} of the {len(refined_edges)} edges to refine")

    surface_of_face = _match_surfaces(part, faces, (folder / "surfaces.txt").read_text(encoding="ascii"))
    nodes, tets, triangles, surfaces = _read_msh((folder / "part.msh").read_text(encoding="utf-8"))
    face_triangles = {}
    for face, surface in surface_of_face.items():
        on_face = triangles[surfaces == surface]
        if not len(on_face):
            raise MeshError(f"Gmsh produced no elements on face {face}")
        face_triangles[face] = _orient_outward(nodes, tets, on_face)

    mesh = Mesh(nodes, tets, face_triangles)
    volume = mesh_volume(mesh)
    if abs(volume - part.volume) > _VOLUME_TOL * part.volume:
        raise MeshError(f"mesh volume {volume:.6g} mm3 does not match the part's {part.volume:.6g} mm3")
    return mesh


def _refinement(part: Part, edges: Sequence[bd.Edge], size_mm: float) -> str:
    if not edges:
        return ""
    centres = [edge.center(bd.CenterOf.MASS) for edge in edges]
    fine = size_mm / _EDGE_REFINEMENT
    longest = max(edge.length for edge in edges)
    return _REFINEMENT_TEMPLATE.format(
        length=_numbers(edge.length for edge in edges),
        x=_numbers(centre.X for centre in centres),
        y=_numbers(centre.Y for centre in centres),
        z=_numbers(centre.Z for centre in centres),
        tolerance=1e-4 * part.diagonal,
        # Distances are measured to sample points, so space them one element apart.
        sampling=min(1000, max(20, math.ceil(longest / fine))),
        fine=fine,
        coarse=size_mm,
    )


def _numbers(values: Iterable[float]) -> str:
    return ", ".join(f"{value:.17g}" for value in values)


def mesh_volume(mesh: Mesh) -> float:
    """Integrate the volume. A tetrahedron that is inside out is an error."""
    # Four-point rule in barycentric coordinates.
    a, b = (5 + 3 * math.sqrt(5)) / 20, (5 - math.sqrt(5)) / 20
    coordinates = mesh.nodes[mesh.tets]
    total = 0.0
    for point in range(4):
        bary = [a if i == point else b for i in range(4)]
        jacobian = np.einsum("eni,nj->eij", coordinates, _tet10_gradients(bary))
        determinant = np.linalg.det(jacobian)
        if determinant.min() <= 0:
            raise CoarseMeshError("the mesh contains inverted elements")
        total += float(determinant.sum()) / 24
    return total


def _tet10_gradients(bary: list[float]) -> Floats:
    """Shape function gradients in C3D10 order, with respect to L1, L2 and L3."""
    edges = [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)]
    by_bary = np.zeros((10, 4))
    for i in range(4):
        by_bary[i, i] = 4 * bary[i] - 1
    for n, (i, j) in enumerate(edges, start=4):
        by_bary[n, i], by_bary[n, j] = 4 * bary[j], 4 * bary[i]
    return by_bary[:, 1:] - by_bary[:, :1]


def _match_surfaces(part: Part, faces: Iterable[int], table: str) -> dict[int, int]:
    """Find the Gmsh surface for each face by comparing area and centroid.

    The two programs need not number surfaces alike, and a load on the wrong
    face would go unnoticed, so anything but a unique match is an error.
    """
    header, *rows = table.split("\n", 1)
    if float(header) != 1:
        raise MeshError(f"Gmsh sees {header} volumes instead of one")
    surfaces = np.array(rows[0].split(), dtype=float).reshape(-1, 5)
    matched = {}
    for index in sorted(set(faces)):
        face = part.faces[index]
        centre = face.center(bd.CenterOf.MASS)
        distance = np.linalg.norm(surfaces[:, 2:] - [centre.X, centre.Y, centre.Z], axis=1)
        same = (distance < 1e-4 * part.diagonal) & (np.abs(surfaces[:, 1] - face.area) < 1e-3 * face.area)
        found = surfaces[same, 0]
        if len(found) != 1:
            raise MeshError(f"face {index} matches {len(found)} Gmsh surfaces instead of one")
        matched[index] = int(found[0])
    if len(set(matched.values())) != len(matched):
        raise MeshError("two faces match the same Gmsh surface")
    return matched


def _read_msh(text: str) -> tuple[Floats, Ints, Ints, Ints]:
    """Parse MSH 2.2 text into nodes, tetrahedra, triangles and their surfaces."""
    node_rows = np.array(_section(text, "Nodes").split()[1:], dtype=float).reshape(-1, 4)
    tets, triangles, surfaces = [], [], []
    for line in _section(text, "Elements").strip().splitlines()[1:]:
        # number, type, tag count, tags (physical group, then CAD entity), nodes
        fields = line.split()
        kind, tag_count = int(fields[1]), int(fields[2])
        if kind == _GMSH_TET10:
            tets.append(fields[3 + tag_count :])
        elif kind == _GMSH_TRIANGLE6:
            triangles.append(fields[3 + tag_count :])
            surfaces.append(fields[4])
    if not tets or not triangles:
        raise MeshError("Gmsh's mesh has no second-order tetrahedra or triangles")

    tags = np.array(tets, dtype=np.int64)[:, _GMSH_TO_C3D10]
    triangle_tags = np.array(triangles, dtype=np.int64)
    # Keep only nodes that belong to a tetrahedron: a stray one has no stiffness.
    used = np.unique(tags)
    if not np.isin(triangle_tags, used).all():
        raise MeshError("Gmsh's surface mesh is not attached to its volume mesh")
    row_of_tag = {int(tag): row for row, tag in enumerate(node_rows[:, 0])}
    try:
        nodes = node_rows[[row_of_tag[int(tag)] for tag in used], 1:]
    except KeyError as error:
        raise MeshError(f"Gmsh's mesh refers to missing node {error}") from error
    return (
        nodes,
        np.searchsorted(used, tags),
        np.searchsorted(used, triangle_tags),
        np.array(surfaces, dtype=np.int64),
    )


def _section(text: str, name: str) -> str:
    start, end = f"${name}\n", f"$End{name}"
    if start not in text or end not in text:
        raise MeshError(f"Gmsh's mesh file has no {name} section")
    return text.split(start, 1)[1].split(end, 1)[0]


def _orient_outward(nodes: Floats, tets: Ints, triangles: Ints) -> Ints:
    """Flip triangles whose normal points into the tetrahedron behind them.

    Gmsh orders triangles by the CAD surface's own direction, which may be
    either way round, so the direction has to come from the solid.
    """
    opposite: dict[tuple[int, ...], int] = {}
    for skipped in range(4):
        corners = np.sort(np.delete(tets[:, :4], skipped, axis=1), axis=1)
        opposite.update(zip(map(tuple, corners.tolist()), tets[:, skipped].tolist(), strict=True))
    try:
        behind = np.array([opposite[tuple(t)] for t in np.sort(triangles[:, :3], axis=1).tolist()])
    except KeyError as error:
        raise MeshError("a surface triangle is not the side of any tetrahedron") from error
    p0, p1, p2 = (nodes[triangles[:, i]] for i in range(3))
    inward = np.einsum("ij,ij->i", np.cross(p1 - p0, p2 - p0), nodes[behind] - p0) > 0
    oriented = triangles.copy()
    oriented[inward] = triangles[inward][:, _FLIP_TRIANGLE]
    return oriented
