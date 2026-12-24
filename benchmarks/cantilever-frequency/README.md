# First natural frequency of a cantilever

## Problem

A 200 x 10 x 5 mm beam, clamped at one end and not loaded, with ν = 0 and ν = 0.3.

## Reference

Euler-Bernoulli beam theory, as in S. Timoshenko, "Vibration Problems in Engineering": f = (1.8751²/2π) √(EI/ρAL⁴).

## Tolerance

Frequency goes with the square root of stiffness, so the clamp can raise it by up to half of the figure in
[the deflection benchmark](../cantilever-deflection/README.md): 0.64% for this longer beam. The formula leaves out shear and rotary
inertia. For a beam 40 times as long as it is deep, shear lowers the frequency by about 0.03% and rotary inertia by about
0.01%, so 0.1% covers both. Another 0.1% is for the mesh. The second frequency must be twice the first, to 1%, because
the section is twice as wide as it is deep.
