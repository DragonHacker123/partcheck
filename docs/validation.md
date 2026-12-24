# Validation

What partcheck has been tested against, what came out, and what is not covered. The tests run on every change; the
numbers below are from CalculiX 2.21 and Gmsh 5.0.0 on Linux.

## Published solutions

Whole checks, from STEP file to report. "Ratio" is partcheck's result over the reference. Each folder in
[benchmarks](https://github.com/opensourcedragon/partcheck/tree/main/benchmarks) has the formula, where it is published, and the reason for the tolerance.

BENCHMARKTABLE

A plate thick enough for NAFEMS LE10 is not covered. LE10 is held along a line, and partcheck holds only whole faces, so
LE1 is used instead.

## Rules that every answer must obey

`tests/test_physics.py`, on a bracket, a tapered block with a slanting hole, and a tube:

| Change | Expected | Agreement asked for |
|---|---|---|
| Twice the load | twice the stress and displacement, same frequency | 0.01% on every mesh |
| Three times the stiffness | a third of the displacement, √3 times the frequency, same stress | 0.01% on every mesh |
| Everything moved and turned about a slanting axis | nothing | 2% displacement, 1% frequency, 6% stress |
| The same shape from a thousandth to a thousand times the size | the same stress | 2%, 1% and 6% again |
| Reactions against loads | equal and opposite | 0.1% |
| ν of 0.45, 0.49 and 0.499 | Lamé's solution | 1% displacement, 5% stress |

A turned or resized part gets another mesh, so those agree only as closely as each result has settled.

## Other checks on the numbers

- Pressure loads on a spherical surface give the same displacements as CalculiX's own
  `*DLOAD`, to rounding, when both use CalculiX's three-point integration rule. partcheck
  normally uses seven points, which is exact for curved six-node faces.
- During development, twelve faults were planted in the code one at a time, such as a reversed pressure, equal
  nodal loads and a skipped convergence check. The tests caught all twelve.

## Bad input

The answer must be a fail, inconclusive or a clear error, never a pass.

| Tried | Result |
|---|---|
| Empty and cut-off STEP files, and files that are not STEP | error |
| 1 594 variants of four STEP files, each cut short or with one line missing | error, or the right part if nothing was lost |
| Several solids, loose surfaces, surfaces only, five sides of a box, a solid that crosses itself | error, sometimes only from Gmsh |
| Parts from 0.0001 mm to 10 km across | read correctly |
| Selectors that match nothing, or a point off every face | error that lists the faces |
| No fixture, or too few to hold the part | error |
| A load on a face that is held against it | error |
| Stiffness, strength or density in the wrong unit | error, if no metal has such a value |
| Forces, lengths and pressures in the wrong unit | error if the unit is written and measures something else; otherwise **not detected** |

## Bad conditions

`tests/test_wrong_pass.py` replaces CalculiX with a program that misbehaves in one way at a time.

| Tried | Result |
|---|---|
| Solver missing, crashing, hanging or stopping early | error |
| Results that are zero, not a number, infinite, or for a smaller or larger mesh | error |
| Half of the load lost on the way | error, because the reactions do not balance |
| A cancelled run | exit code 3, no verdict |
| Four checks at once, each with another load | each gets its own answer |
| Two checks in one `work_dir` | the second is refused |
| Folders with spaces and accented letters | works |

## Wrong passes that were found

Each of these let a weak part pass, or could have. Each has a test now.

1. **A damaged STEP file with two solids** was read as the one that was left.
2. **A load spread over several faces, one of them held.** The support took its share, and the report did not say so.
3. **A displacement limit on a part stressed beyond yield** passed with a warning. The part would move further than calculated.
4. **A point in metres instead of millimetres** chose whichever face was nearest, with a warning.
5. **A density of 7.85 instead of 7850** made the first frequency 32 times too high. A strength in Pa or psi made any part strong enough.
6. **Two checks in one work folder** could read each other's results.
7. **`top` on a very thin sheet** also chose its bottom and sides, so a fixture could hold the whole part.

Other faults: a missing line in a STEP file could crash the whole program, and a clamp written as three fixtures lost its warning.

## Not covered

- **The input.** partcheck cannot know that a load, a face or a material is not the real one, or that a STEP file has the wrong unit. The report shows the part's size and the faces used, so that you can.
- **Stress at the edge of a clamp**, which in theory has no limit. The report warns you, but the check can still pass.
- **Wide, thin, curved parts** can keep Gmsh busy until the time limit, if the first elements are larger than the part is thick, or need more than the node limit. That gives an error or inconclusive, not a wrong answer. A lower `timeout` shows it sooner.
- **Settling is evidence, not proof.** See [method.md](method.md).
- **Shapes from other CAD programs.** Every part tested was made with build123d or CadQuery, which share a CAD kernel with partcheck.
- **Real parts under real loads.** Nothing here was compared with a measurement.
- Everything under "Limitations" in the README, such as buckling and fatigue.
