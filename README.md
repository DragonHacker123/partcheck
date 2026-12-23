# partcheck

Strength-test a CAD part. Give it a STEP file and a spec: the material, how the
part is held, how it is loaded and what it must withstand. It answers **pass**,
**fail** or **inconclusive**, with the numbers behind the answer.

```yaml
# bracket.partcheck.yaml
part: bracket.step
material: aluminium-6061-t6
fix: top
load: {faces: right, force: [0, 0, -100]}
require:
  safety_factor: ">= 2"
  max_displacement: "<= 1 mm"
```

```bash
partcheck run bracket.partcheck.yaml
```

It covers one solid part, linear static analysis and natural frequencies. It
does not cover assemblies, contact, plasticity, buckling, fatigue or fluids. It is
an aid to judgement, not a certification. [docs/method.md](docs/method.md)
explains how it works and where it can mislead you.

## Quickstart

1. Install partcheck, Gmsh and CalculiX: see [Installing](#installing).
2. Check that they work:

   ```bash
   partcheck doctor
   ```

3. Get the example, and list the faces of its part:

   ```bash
   git clone https://github.com/opensourcedragon/partcheck
   cd partcheck
   partcheck inspect examples/bracket.step
   ```

   The last column is a selector for each face, ready to copy into a check file.

4. Run the check. This takes about half a minute:

   ```bash
   partcheck run examples/bracket.partcheck.yaml
   ```

   ```text
   examples/bracket.partcheck.yaml: PASS (aluminium-6061-t6)
     safety factor of at least 2 (peak von Mises stress): pass: 28.53 MPa (+/- 1.1), limit 120 MPa. ...
     maximum displacement: pass: 0.2968 mm (+/- 0.0011), limit 0.5 mm. Settled to within 0.4%.
     first natural frequency: pass: 781 Hz (+/- 2.1), limit 200 Hz. Settled to within 0.3%.
     safety factor: 8.41
     held along x, y, z: plane at (3, 10, 50)
     force of (0, 0, -100) N: plane at (29.983, 10, 6)
     pressure of 0.5 MPa: cylinder at (38, 10, 3)
     ...
   ```

5. Copy [the example](examples/bracket.partcheck.yaml) and change it to suit your part.
   [docs/check-files.md](docs/check-files.md) describes every key.

## Installing

Python 3.12 or newer:

```bash
pip install git+https://github.com/opensourcedragon/partcheck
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

## The command line

| Command | What it does |
|---|---|
| `partcheck run <specs...>` | checks each part, and prints a summary, or JSON with `--json` |
| `partcheck inspect <part.step>` | lists the faces: index, type, area, centre and a selector |
| `partcheck materials` | lists the built-in materials and their properties |
| `partcheck doctor` | finds Gmsh and CalculiX, and gives each a small job to do |

| Exit code | Meaning |
|---|---|
| 0 | **pass**: every requirement of every spec is met |
| 1 | **fail**: a requirement is not met |
| 2 | **inconclusive**: a result is too uncertain to call |
| 3 | **error**: a check could not be carried out, or the command was wrong |

If specs differ, the worst decides: error, then fail, then inconclusive. The commands
other than `run` exit with 0 or 3.

With `--json`, standard output is one object: the overall `verdict`, and `results` with
the `spec`, `part`, `verdict`, `error` and `report` of each spec.

## pytest

With partcheck installed, pytest collects every file named `*.partcheck.yaml` as a test.
There is nothing to configure.

```bash
pytest
```

To check a part from a Python test, use the `partcheck_run` fixture. The test fails unless
the part passes. Paths are relative to the test file.

```python
def test_bracket(partcheck_run):
    report = partcheck_run("bracket.partcheck.yaml")
    assert report.safety_factor < 10  # not needlessly heavy
```

It also takes a STEP file with a `Spec`: `partcheck_run("bracket.step", spec)`.

An **inconclusive** result fails the test. To get a warning instead, run pytest with
`--partcheck-inconclusive=warn`, or set `partcheck_inconclusive = "warn"` in your pytest
configuration. If a part passes but its report has warnings, pytest shows them in its
warnings summary. If Gmsh or CalculiX is missing, every check is an error, never a skip.

## From Python

```python
from partcheck import CheckFile, Spec, check

report = CheckFile.load("bracket.partcheck.yaml").run()
report = check("bracket.step", Spec.from_file("bracket.toml"))

print(report.verdict)  # Verdict.PASS
print(report)  # every check, every mesh, every warning
report.to_dict()  # the same as plain data, ready for JSON
```

A `Spec` is everything except the part. Build one with the Python classes, `Spec.from_dict`,
or `Spec.from_file` for TOML or JSON. Its names differ from those in a check file, because
each carries its unit: `force_n`, `radius_mm`, `min_frequency_hz`.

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

A check that cannot be carried out raises a `PartcheckError` and gives no verdict.

## Reading the answer

partcheck solves on finer and finer meshes until the last three agree. The
spread between those three is the uncertainty of each result.

- **pass**: every requirement is met by more than the uncertainty.
- **fail**: at least one is missed by more than the uncertainty.
- **inconclusive**: a result did not settle, or is too close to its limit to call.

A sharp internal corner is always inconclusive if the stress peaks there, because
in theory that stress is infinite. Model the fillet that the real part has.

The largest mesh is 100 000 nodes unless you change it, with `settings` in a check file or
`Settings` in Python. That took 80 s and 2.3 GB of memory for a small bracket.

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
