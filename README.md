# partcheck

Strength-test a CAD part. Give it a STEP file and a spec: the material, how the
part is held, how it is loaded and what it must withstand. It answers **pass**,
**fail** or **inconclusive**, with the numbers behind the answer.

```python
from partcheck import Spec, check

report = check("bracket.step", Spec.from_file("bracket.toml"))
print(report.verdict)  # Verdict.PASS
print(report)  # every check, every mesh, every warning
report.to_dict()  # the same as plain data, ready for JSON
```

```toml
# bracket.toml
material = "aluminium-6061-t6"

[[fixtures]]
faces = { at = "zmax" }

[[loads]]
type = "force"
faces = { at = "xmax" }
force_n = [0, 0, -100]

[requirements]
min_safety_factor = 2
max_displacement_mm = 1
min_frequency_hz = 100
```

It covers one solid part, linear static analysis and natural frequencies. It
does not cover assemblies, contact, plasticity, buckling, fatigue or fluids. It is
an aid to judgement, not a certification. [docs/method.md](docs/method.md)
explains how it works and where it can mislead you.

## Installing

Python 3.12 or newer:

```bash
pip install git+https://github.com/DragonHacker123/partcheck
```

### Installing Gmsh and CalculiX

partcheck needs two other programs, **Gmsh** for meshing and **CalculiX**
(`ccx`) for solving. Both have copyleft licences, so partcheck does not include
them or install them for you. It runs them as separate programs.

| | Gmsh | CalculiX |
|---|---|---|
| Debian, Ubuntu | `pip install gmsh` and `sudo apt install libglu1-mesa`, or `sudo apt install gmsh` | `sudo apt install calculix-ccx` |
| macOS | `pip install gmsh` | `conda install -c conda-forge calculix` |
| Windows | `pip install gmsh` | `conda install -c conda-forge calculix` |

partcheck looks for each program in this order:

1. The environment variable `PARTCHECK_CCX` or `PARTCHECK_GMSH`, if it is set. A
   value that does not point to a program is an error; nothing else is tried.
2. `PATH`.
3. For Gmsh only, the Python environment that partcheck is running in.

If CalculiX is in a conda environment of its own, set `PARTCHECK_CCX` to `bin/ccx` in
that environment, or `Library\bin\ccx.exe` on Windows. You do not need to activate it.

CalculiX uses one processor core unless you set `OMP_NUM_THREADS`.

**Licences.** CalculiX is GPL-2.0. For Gmsh, the licence file says GPL-2.0 or
later, but the metadata of the `gmsh` 5.0.0 package on PyPI says AGPL-3.0 or
later. Check which applies before you redistribute it or offer it over a network.

## Writing a spec

Specs can be TOML, JSON, a dictionary (`Spec.from_dict`) or the Python classes.
They are plain data: loading one never runs code from it. A key that partcheck
does not know is an error, so a typing mistake cannot be ignored silently.

**Units** are in the names: millimetres, newtons, megapascals, hertz, kg/m³.
STEP files in other units are converted.

**Material**: a built-in name, or your own values.

| Name | Yield, MPa | E, MPa | Yield is the minimum from |
|---|---|---|---|
| `steel-s235` | 235 | 210 000 | EN 10025-2, up to 16 mm thick |
| `steel-s355` | 355 | 210 000 | EN 10025-2, up to 16 mm thick |
| `stainless-304` | 205 | 193 000 | ASTM A240 |
| `aluminium-6061-t6` | 240 | 68 900 | ASTM B209M |
| `titanium-ti6al4v` | 828 | 113 800 | ASTM B265 Grade 5, annealed |

An unknown name is an error. There is never a default material.

```toml
[material]
name = "supplier batch 12"
youngs_modulus_mpa = 71000
poissons_ratio = 0.33
density_kg_m3 = 2700
yield_strength_mpa = 260
```

**Faces** are chosen by describing them. A face must meet every criterion given.

| Key | Meaning |
|---|---|
| `at` | lies flat on a side of the bounding box: `xmin`, `xmax`, `ymin`, ... |
| `kind` | `plane`, `cylinder`, `cone`, `sphere` or `torus` |
| `normal` | flat, and facing this way, such as `[0, 0, 1]` |
| `radius_mm` | cylinder or sphere of this radius |
| `nearest_mm` | of the faces left, the one closest to this point |
| `count` | the number of faces you expect; any other number is an error |

If nothing matches, the error lists every face of the part.

**Fixtures** hold faces still along `axes`, by default all of `["x", "y", "z"]`. Use
one axis for a frictionless support or a symmetry plane.

**Loads** are of two types:

- `force`: a total `force_n = [x, y, z]`, spread evenly over the area.
- `pressure`: `pressure_mpa`, acting along the local normal at every point.
  Positive pushes into the material.

**Requirements**: at least one of `min_safety_factor` (yield strength over peak von
Mises stress), `max_displacement_mm` and `min_frequency_hz`.

## Reading the answer

partcheck solves on finer and finer meshes until the last three agree. The
spread between those three is the uncertainty of each result.

- **pass**: every requirement is met by more than the uncertainty.
- **fail**: at least one is missed by more than the uncertainty.
- **inconclusive**: a result did not settle, or is too close to its limit to call.

A sharp internal corner is always inconclusive if the stress peaks there, because
in theory that stress is infinite. Model the fillet that the real part has.

`Settings` controls the tolerances and the largest mesh. The default limit is
100 000 nodes, which took 80 s and 2.3 GB of memory for a small bracket.

A check that cannot be carried out raises a `PartcheckError` and gives no verdict.

## Developing

```bash
pip install -e . --group dev
```

```bash
pytest
```

Tests that need Gmsh and CalculiX are skipped if either is missing. Set
`PARTCHECK_REQUIRE_SOLVERS=1`, as CI does, to make that an error.
[docs/benchmarks.md](docs/benchmarks.md) compares the results with textbook
solutions.
