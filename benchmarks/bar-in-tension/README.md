# Bar in uniform tension

## Problem

A 40 x 20 x 10 mm bar is pulled at 20 MPa. Smooth supports on three sides leave it free to stretch and to shrink sideways.

## Reference

Hooke's law, as in any strength of materials textbook: stress = force / area, strain = stress / E, and -ν times that sideways.

## Tolerance

1 ± 0.00005, on every mesh. Second-order elements represent constant stress exactly if the nodal loads are consistent. The only
error is that CalculiX writes six significant digits. With loads split equally between the nodes, the peak stress is nearly
three times too high, so this guards the load calculation.
