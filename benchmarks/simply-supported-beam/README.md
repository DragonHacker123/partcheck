# Simply supported beam under an even load

## Problem

A beam 100 mm long, 10 mm deep and 5 mm wide carries 1 MPa on its top. Half of it is modelled, with a symmetry plane in the middle.
The end section is held up but is free to turn. ν = 0, so the solution for a thin beam holds for any width.

## Reference

S. Timoshenko and J. N. Goodier, "Theory of Elasticity", the section on bending of a beam by uniform load. With l half the
length and c half the depth, the stress in the middle at the bottom is q/2I [l²c + (2/3 - 2/5)c³], and the deflection
is (5/24) ql⁴/EI [1 + (12/5)(c/l)²(4/5 + ν/2)].

## Tolerance

- **Stress**: 1%, which is what the check is asked to settle to. The support is five depths away.
- **Deflection**: 0.1% for the mesh. The reference takes the movement of the centre line, but the largest is on top, where the load also squeezes the beam: up to 0.03% more. In the reference, the support's force is spread as a parabola. Here the end is held still, which can only stiffen the beam. That changes only shear, which gives 1.9% of the deflection, over about one depth, which holds 36% of it, by at most a sixth: 0.12% less.
