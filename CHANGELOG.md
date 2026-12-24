# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org). Before 1.0, a minor version may break things, and says so here.

A change that can alter a verdict is always listed, under **Verdicts**.

## [Unreleased]

What will be 0.1.0, the first release.

### Added

- Strength checks of one solid STEP part: safety factor, displacement and first natural frequency, with
  a verdict of pass, fail or inconclusive based on at least three meshes.
- Check files in YAML with units, and a JSON Schema for editors.
- The commands `run`, `inspect`, `materials` and `doctor`.
- A pytest plugin that collects `*.partcheck.yaml`, and the `partcheck_run` fixture.
- A GitHub Action, `opensourcedragon/partcheck`, that runs check files and writes a job summary.
- Steel S275 as a built-in material.
- Three more example parts, made with build123d and CadQuery.
- Benchmarks: a simply supported beam, NAFEMS LE1 and a thick sphere under pressure.
- `partcheck mcp`, an MCP server for AI agents, with the `mcp` extra.
- `check` and `CheckFile.run` take `on_progress`, which is called before each slow step.

### Verdicts

Compared with earlier versions of the code. Each of these could have let a weak part pass:

- A displacement is no longer a pass if the stress is above yield. It is inconclusive.
- A load on a face that is held against it is an error. The support used to take that share of the load, without a word.
- A STEP file with a damaged or unplaced solid is an error. The solids that could be read used to be checked alone. Some damaged
  files crashed the program.
- A `nearest` point that is not in the plane of the flat face that it chose is an error, unless there is another criterion.
- A material whose stiffness, yield strength or density no metal has is an error, because its unit must be wrong.
- `top` and the other sides no longer match every face of a very thin sheet.
- A result with no stress or no movement is an error.
- Two checks cannot use the same `work_dir` at once.
- A clamp made of several fixtures, or one that holds a face sideways, gives the same warning as any other.

### Changed

- The report shows the size of the part, so that a STEP file in the wrong unit is noticed.
- If a coarse mesh of a thin curved part cannot be used, partcheck leaves it out and tries a finer one. It used to stop with
  an error. Three good meshes must still agree.
- Each built-in material has a file of its own, with a source for every value.
