# Cantilever with a load at its tip

## Problem

A 100 x 10 x 5 mm beam is clamped at one end and pushed down with 20 N at the other, with ν = 0 and ν = 0.3.

## Reference

Timoshenko beam theory: FL³/3EI plus shear, FL/κGA, with the shear coefficient κ from G. R. Cowper, "The Shear Coefficient in
Timoshenko's Beam Theory", Journal of Applied Mechanics 33 (1966). The result is the largest displacement, at a corner of the
tip, so the movement along the beam as the end turns is included.

## Tolerance

Beam theory lets the clamped section shrink sideways, and a rigid clamp does not. This stiffens the beam by at most 1/(1 - ν²),
and only within about one width b of the clamp. That length supplies 1 - (1 - b/L)³ of the deflection, so the deflection can be low
by up to ν²[1 - (1 - b/L)³], which is 2.4% here. With ν = 0 the effect vanishes, which is why that case has a tolerance of
0.1%, for the mesh and the way the load enters the tip.
