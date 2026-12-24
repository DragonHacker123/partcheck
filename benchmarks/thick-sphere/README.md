# Thick-walled sphere under internal pressure

## Problem

A hollow sphere with radii of 10 and 20 mm holds 30 MPa. An eighth is modelled, with symmetry planes.

## Reference

Lamé's solution, in S. Timoshenko and J. N. Goodier, "Theory of Elasticity", the section on a spherical container under
uniform pressure. At the bore, the hoop stress less the radial stress is 3pb³ / 2(b³ - a³), which is also the von Mises
stress. The bore moves outwards by pa/E(b³ - a³) x [(1 - 2ν)a³ + (1 + ν)b³/2].

## Tolerance

The model is the exact problem, so only the mesh error remains: the 1% that the stress is asked to settle to, and
the 0.2% that the displacement is. Unlike the cylinder, this tests a pressure on a surface that curves in two directions.
