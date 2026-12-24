# How partcheck works

1. **Read** the STEP file with build123d. It must hold exactly one valid solid.
2. **Select** the faces that the spec describes.
3. **Mesh** with Gmsh: ten-node tetrahedra, with extra elements round curves.
   Faces are matched to Gmsh's surfaces by area and centroid, and the volume of
   the mesh is compared with the volume of the part.
4. **Load**. Forces and pressures become nodal forces by integrating the shape
   functions over each curved element face. An equal split between nodes would
   have the right total but the wrong stress: on a flat six-node triangle, the
   correct share is nothing for the corners and a third for each mid-side node.
5. **Solve** with CalculiX. The reactions must balance the loads to 0.1%.
6. **Refine** by 1.5 and repeat until the results settle, or a limit is reached.
7. **Judge** each requirement.

A coarse mesh that cannot follow a curved surface is left out, and a finer one tried. After three in a
row, the check is an error.

## When a result counts as settled

The last three meshes must agree within 5% for peak stress, 2% for displacement and
1% for frequency. Three things stop meshes from agreeing for the wrong reason:

- **Each mesh must have at least 1.4 times the nodes of the last.** Small features
  can fix the element size, and near-identical meshes always agree.
- **Sharp concave edges are meshed four times finer from the start.** Otherwise a few
  coarse meshes can agree with each other while all of them miss the corner. In a
  trial of 48 parts with sharp or chamfered internal corners, 11 settled falsely
  without this and none did with it.
- **Three meshes, not two**, because one small change can be luck.

This is evidence, not proof: none in 48 still allows for a few in a hundred.

## How the overall verdict is formed

Any definite failure makes the whole result a fail, even if another requirement is
inconclusive. Otherwise anything inconclusive makes the whole result inconclusive.

## Where it can mislead you

- **Clamps.** Holding a face in all directions models a perfectly rigid support. In
  theory the stress is infinite along the edge of such a face. partcheck does not
  refine the mesh there, because no real clamp is that rigid, so a clamped part can
  settle on a value close to what beam theory gives, and a finer mesh would give
  a higher one. The report warns you if the peak is on a clamp. Look at the
  peak's location before you rely on it.
- **Material.** Von Mises stress against yield suits ductile metals. It does not suit
  brittle, layered or 3D-printed materials, whose strength depends on direction.
- **Thickness.** The built-in yield strengths apply to limited thicknesses.
- **Large deflections.** The analysis is linear. The report warns you if the part moves
  by more than 5% of its size.
- **Not checked at all**: buckling, fatigue, creep, impact, temperature, residual stress,
  bolt preload, and the effect of loads on natural frequency.
