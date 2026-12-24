# NAFEMS LE1: elliptic membrane

## Problem

A flat elliptic ring is pulled outwards by 10 MPa on its outer edge. The hole has half-axes of 2 and 1 m, and the outside
3.25 and 2.75 m. A quarter is modelled, with symmetry planes. E = 210 GPa and ν = 0.3.

## Reference

Test LE1 in "The Standard NAFEMS Benchmarks" (NAFEMS, TNSB Rev. 3, 1990): the stress along the edge of the hole at point D, on the long
axis, is 92.7 MPa. [Abaqus's description of the test](https://docs.software.vt.edu/abaqusv2025/English/SIMACAEBMKRefMap/simabmk-c-le1.htm)
is public.

LE10, a thick plate, cannot be set up in partcheck: it is held along a line, and partcheck holds only whole faces.

## Tolerance

The mesh is asked to settle to 2%. A further 1% is because the reference is for a membrane, and this is a solid with a thickness, so
the stress differs a little between its middle and its surface. The average of the two is compared.

The solid is 200 mm thick rather than NAFEMS's 100 mm. In plane stress that makes no difference, and it needs fewer elements.
The first elements are 95 mm. partcheck's own choice is twice that, which cannot follow the hole's curve, and after leaving
those meshes out it reaches its node limit one mesh too soon.
