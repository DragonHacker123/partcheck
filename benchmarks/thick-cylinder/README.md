# Thick-walled cylinder under internal pressure

## Problem

A tube with radii of 10 and 20 mm, 10 mm long with open ends, holds 30 MPa. A quarter is modelled, with symmetry planes.

## Reference

Lamé's solution, in S. Timoshenko and J. N. Goodier, "Theory of Elasticity": at the bore the hoop stress is
p(b² + a²)/(b² - a²) and the radial stress is -p.

## Tolerance

The model is the exact problem, so only the mesh error remains: the 1% that the stress is asked to settle to, and 0.2% for
displacement. This also guards the pressure's direction, because the load has to follow the curved bore.
