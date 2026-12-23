# Benchmarks

`tests/test_benchmarks.py` runs whole checks, from STEP file to report, on problems
with known solutions. E = 210 000 MPa and density = 7850 kg/m³ throughout.
"Ratio" is partcheck's result over theory, from CalculiX 2.21 and Gmsh 5.0.0.

| Problem | Compared | Ratio | Allowed |
|---|---|---|---|
| Block in uniform tension | stress | 0.99999 | 1 ± 0.00005 |
| | displacement | 1.00000 | 1 ± 0.00005 |
| Cantilever, ν = 0 | tip deflection | 0.99995 | 0.999 to 1.001 |
| Cantilever, ν = 0.3 | tip deflection | 0.9919 | 0.975 to 1.001 |
| Cantilever, ν = 0 | first frequency | 0.9996 | 0.998 to 1.001 |
| Cantilever, ν = 0.3 | first frequency | 1.0022 | 0.998 to 1.007 |
| Thick cylinder, internal pressure | peak von Mises stress | 1.0035 | 1 ± 0.01 |
| | displacement | 1.0002 | 1 ± 0.002 |
| Plate with a hole | peak stress | 1.0089 | 1 ± 0.03 |

## Why these tolerances

**Uniform tension.** Second-order elements represent constant stress exactly, on any
mesh, if the nodal loads are consistent. The only error is that CalculiX writes six
significant digits. With loads split equally between the nodes, the peak stress is
nearly three times too high, so this test guards the load calculation.

**Cantilever deflection.** Theory is FL³/3EI plus shear, FL/κGA, with Cowper's κ. The
result is the largest displacement, at a corner of the tip, so the movement along
the beam as the end turns is included.

Beam theory lets the clamped section shrink sideways, and a rigid clamp does not. This
stiffens the beam by at most 1/(1 − ν²), and only within about one width b of the
clamp. That length supplies 1 − (1 − b/L)³ of the deflection, so the deflection can be
low by up to ν²[1 − (1 − b/L)³], which is 2.4% here. With ν = 0 the effect
vanishes, which is why that case has a tolerance of 0.1%, for the mesh and
the way the load enters the tip.

**Cantilever frequency.** Theory is the Euler-Bernoulli result, f = (1.8751²/2π) √(EI/ρAL⁴).
Frequency goes with the square root of stiffness, so the clamp can raise it by up to
half of the figure above: 0.64% for this longer beam. The formula leaves out shear and
rotary inertia. For a beam 40 times as long as it is deep, shear lowers the
frequency by about 0.03% and rotary inertia by about 0.01%, so 0.1% covers both.
Another 0.1% is for the mesh. The second frequency must be twice the first,
because the section is twice as wide as it is deep.

**Thick cylinder.** Lamé's solution for open ends, on a quarter model with symmetry
planes. The model is the exact problem, so only the mesh error remains: the 1% that
the stress was asked to settle to. This test also guards the pressure direction,
because the load has to follow the curved bore.

**Plate with a hole.** Heywood's formula for a hole a tenth of the plate's width gives a
stress concentration factor of 3.03. The mesh was asked to settle to 2%. A further 1% is
because the formula is a fit to two-dimensional results, and a real plate has a
thickness.

## Other checks on the numbers

- Pressure loads on a spherical surface give the same displacements as CalculiX's own
  `*DLOAD`, to rounding, when both use CalculiX's three-point integration rule. partcheck
  normally uses seven points, which is exact for curved six-node faces.
- Twelve faults were planted in the code one at a time, such as a reversed pressure, equal
  nodal loads and a skipped convergence check. The tests caught all twelve.
