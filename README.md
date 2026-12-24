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

Use it from the [command line](#the-command-line), in [pytest](#pytest), from
[Python](#from-python), in [GitHub Actions](#github-actions), or let an AI agent use it over
[MCP](#ai-agents-mcp).

**It does not replace review by a qualified engineer.** It covers one solid part, linear
static analysis and natural frequencies, and a pass means only that. Read the
[limitations](#limitations) before you rely on an answer.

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
     part: 50 x 20 x 50 mm
     held along x, y, z: plane at (3, 10, 50)
     force of (0, 0, -100) N: plane at (29.983, 10, 6)
     pressure of 0.5 MPa: cylinder at (38, 10, 3)
     ...
   ```

5. Look at the other [examples](https://github.com/opensourcedragon/partcheck/tree/main/examples): a shelf bracket and a
   pressure cap made with build123d, and a lever made with CadQuery. Each has the script that made it.
6. Copy [the example](https://github.com/opensourcedragon/partcheck/blob/main/examples/bracket.partcheck.yaml) and change it to suit your part.
   [docs/check-files.md](https://github.com/opensourcedragon/partcheck/blob/main/docs/check-files.md) describes every key.

## Installing

Python 3.12 or newer:

```bash
pip install git+https://github.com/opensourcedragon/partcheck
```

With the MCP server for AI agents:

```bash
pip install "partcheck[mcp] @ git+https://github.com/opensourcedragon/partcheck"
```

partcheck is not on PyPI yet.

### Installing Gmsh and CalculiX

partcheck needs two other programs, **Gmsh** for meshing and **CalculiX**
(`ccx`) for solving. Both have copyleft licences, so partcheck does not include
them or install them for you. It runs them as separate programs.

| | Gmsh | CalculiX |
|---|---|---|
| Ubuntu 24.04 or newer | `pip install gmsh` and `sudo apt install libgl1 libglu1-mesa libgomp1 libxcursor1 libxft2 libxinerama1`, or `sudo apt install gmsh` | `sudo apt install calculix-ccx` |
| Other Linux | `pip install gmsh`; it needs the same libraries | your distribution's package, or `conda install -c conda-forge calculix` |
| macOS | `pip install gmsh` | `conda install -c conda-forge calculix` |
| Windows | `pip install gmsh` | `conda install -c conda-forge calculix` |

Debian 13 has no CalculiX package, so use conda there. partcheck looks for each program in this order:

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
| `partcheck mcp` | serves AI agents over MCP; see [below](#ai-agents-mcp) |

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

## GitHub Actions

This runs every `*.partcheck.yaml` in your repository, on every push. Nothing else needs installing:

```yaml
# .github/workflows/partcheck.yml
name: partcheck
on: [push, pull_request]
permissions:
  contents: read
jobs:
  parts:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: opensourcedragon/partcheck@main
```

It writes a table of results to the job summary, and marks each part that did not pass. Until there
is a release, put the full commit ID in place of `main`, so that the version cannot change by itself.

| Input | Default | |
|---|---|---|
| `specs` | `**/*.partcheck.yaml` | paths or patterns, one on each line; one that matches nothing is an error |
| `inconclusive` | `fail` | `warn` lets the job go on, with a warning |

The outputs are `verdict`, and `json` with the path of the full results. It also runs on Windows,
but Linux is the quickest. On macOS it is not confirmed to work yet.

## AI agents (MCP)

`partcheck mcp` is an [MCP](https://modelcontextprotocol.io) server that runs on your
computer and talks over standard input and output. It gives an agent five tools:

| Tool | What it does |
|---|---|
| `inspect_part` | dimensions, volume and faces of a part, with a selector for each face |
| `preview_selection` | the faces that a selector matches, with a picture |
| `run_check` | runs a check file: verdict, key numbers, assumptions and warnings |
| `get_report` | full details of an earlier run |
| `list_materials` | the built-in materials |

Install partcheck with the `mcp` extra, Gmsh and CalculiX, and run `partcheck doctor`.

**Claude Code.** In the folder that holds your parts:

```bash
claude mcp add partcheck -- partcheck mcp
```

Claude Code starts the server in the folder where you start `claude`, and the server reads
only that folder. Add `--scope project` before `partcheck` to share the setup with your team
in `.mcp.json`.

**Claude Desktop, and other clients** that use the same format. Say which folder to
allow, because these clients do not start the server in your project:

```json
{
  "mcpServers": {
    "partcheck": {
      "command": "partcheck",
      "args": ["mcp", "--allow-dir", "/path/to/your/parts"]
    }
  }
}
```

Claude Desktop reads this from `claude_desktop_config.json`: Settings, Developer, Edit
Config. If the client cannot find `partcheck`, give its full path, which `which partcheck`
(`where partcheck` on Windows) prints. Many clients pass on only a few environment variables.
If you use `PARTCHECK_CCX` or `PARTCHECK_GMSH`, or have changed `PATH`, set them there too,
with `"env": {"PARTCHECK_CCX": "/path/to/ccx"}`.

The server never changes your files and runs no code from them. It reads only STEP and check
files inside the allowed folders. [docs/mcp.md](https://github.com/opensourcedragon/partcheck/blob/main/docs/mcp.md) covers the limits, security and
long runs.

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

## Validation

Whole checks, from STEP file to report, against published solutions. "Ratio" is partcheck's
result over the reference.

| Problem | Compared | Ratio | Allowed |
|---|---|---|---|
| Bar in tension | stress | 1.0000 | 0.99995 to 1.00005 |
| Cantilever deflection, ν = 0.0 | tip deflection | 1.0000 | 0.999 to 1.001 |
| Cantilever deflection, ν = 0.3 | tip deflection | 0.9919 | 0.9746 to 1.001 |
| Simply supported beam | peak stress | 1.0003 | 0.99 to 1.01 |
| Plate with a hole | peak stress | 1.0089 | 0.97 to 1.03 |
| Thick cylinder under pressure | peak von Mises stress | 1.0035 | 0.99 to 1.01 |
| Thick sphere under pressure | peak von Mises stress | 1.0008 | 0.99 to 1.01 |
| Cantilever frequency, ν = 0.0 | first frequency | 0.9996 | 0.998 to 1.001 |
| Cantilever frequency, ν = 0.3 | first frequency | 1.0022 | 0.998 to 1.0074 |
| NAFEMS LE1, elliptic membrane | stress along the edge at D | 0.9971 | 0.97 to 1.03 |

These are simple shapes. They show that the numbers are right for the problem posed, not that the
problem posed is your real one. [docs/validation.md](https://github.com/opensourcedragon/partcheck/blob/main/docs/validation.md)
has the full table, the bad input and broken solvers that were tried, the ways to a wrong pass that were
found and closed, and what is not covered.

## Limitations

- **It does not replace review by a qualified engineer.** It is an aid to judgement, not a
  certification. Do not rely on it alone where a failure could hurt someone.
- **One solid part.** No assemblies, contact, bolts or welds.
- **Linear and static.** No plasticity, large movements, impact or creep.
- **Not checked at all:** buckling, fatigue, temperature, residual stress, and the part's
  own weight.
- **Ductile metals.** Strength is peak von Mises stress against yield. That does not suit
  brittle, layered or 3D-printed materials.
- **Fixed faces are perfectly rigid.** Stress near them is an estimate.
- **It believes the check file.** A wrong load, face or material gives a confident wrong answer.

[docs/method.md](https://github.com/opensourcedragon/partcheck/blob/main/docs/method.md) explains how it works and where it can mislead you.

## Contributing

New materials and benchmarks are welcome as small pull requests:
[CONTRIBUTING.md](https://github.com/opensourcedragon/partcheck/blob/main/CONTRIBUTING.md) says what each needs. To set up:

```bash
pip install -e ".[mcp]" --group dev
```

```bash
pytest
```

Tests that need Gmsh and CalculiX are skipped if either is missing. Set
`PARTCHECK_REQUIRE_SOLVERS=1`, as CI does, to make that an error.
[CHANGELOG.md](https://github.com/opensourcedragon/partcheck/blob/main/CHANGELOG.md) lists what has changed.

## Licence

partcheck is under the [MIT licence](https://github.com/opensourcedragon/partcheck/blob/main/LICENSE).
Gmsh and CalculiX have licences of their own: see [Installing](#installing-gmsh-and-calculix).
