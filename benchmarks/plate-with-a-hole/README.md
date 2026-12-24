# Plate with a hole, in tension

## Problem

A plate 200 x 100 x 2 mm with a 10 mm hole is pulled at 100 MPa. A quarter is modelled, with symmetry planes.

## Reference

Heywood's formula for a hole in a plate of finite width, in W. D. Pilkey, "Peterson's Stress Concentration Factors":
(2 + (1 - d/W)³) / (1 - d/W), as a multiple of the stress far from the hole. For a hole a tenth of the width it gives 3.03.

## Tolerance

The mesh is asked to settle to 2%. A further 1% is because the formula is a fit to two-dimensional results, and a real plate
has a thickness. The peak must be on the hole, at the end of the diameter across the load, to within the spacing of the nodes.
