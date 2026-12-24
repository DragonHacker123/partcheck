# Contributing

Small pull requests are the easiest to review: one material, one benchmark or one fix in each.
For anything larger, open an issue first.

partcheck gives people answers about whether a part is strong enough. So a number needs a
source, a tolerance needs a reason, and "inconclusive" is better than a guess.

By contributing, you agree that your work is released under the project's [MIT licence](LICENSE).

## Setting up

Install [Gmsh and CalculiX](README.md#installing-gmsh-and-calculix), then:

```bash
git clone https://github.com/opensourcedragon/partcheck
cd partcheck
pip install -e ".[mcp]" --group dev
partcheck doctor
```

Before you push:

```bash
ruff format .
ruff check .
mypy
PARTCHECK_REQUIRE_SOLVERS=1 pytest
```

Without `PARTCHECK_REQUIRE_SOLVERS`, tests that need a missing solver are skipped.

## Adding a material

A material is one file. The tests find it by themselves.

1. Copy one of the files in `src/partcheck/materials_data/` and change it. The file's name is the material's name. This is
   the start of `steel-s355.toml`:

   ```toml
   title = "Structural steel S355 (EN 10025-2)"
   limits = "up to 16 mm thick"

   [youngs_modulus]
   value = "210 GPa"
   source = "EN 1993-1-1:2005, clause 3.2.6"
   ```

   `poissons_ratio`, `density` and `yield_strength` follow in the same way. Every value needs a `source` of its own.
2. Run `python scripts/sync_materials.py`. It copies the new material into the schema for editors and the table in
   `docs/check-files.md`.
3. Add a line to `CHANGELOG.md` under "Added".
4. Run `pytest tests/test_docs.py`. It needs no solver.

**The sources are what gets reviewed.** Each must be a standard, or a producer's or public
handbook's data that a reviewer can look up. Give the edition, the table or clause, and a
link if there is one. Shop pages, wikis and AI answers are not sources.

- **Yield strength** is the *minimum* that the standard specifies, not a typical value. For metals
  without a clear yield point, use the 0.2% proof stress.
- **The name** includes the condition, because it changes the yield strength: `-t6`, not just `6061`.
- **`limits`** says what the yield strength applies to, such as thickness or temper. If yield falls with
  thickness, give the value for the thinnest range and say so.
- **It must suit the method**: a ductile metal, the same in all directions. Cast iron, plastics,
  composites and 3D-printed materials do not, because partcheck compares von Mises stress with yield.

## Adding a benchmark

A benchmark is a problem whose answer is known without partcheck. It is one folder in `benchmarks/`, with two files. The
tests find it by themselves.

1. Copy a folder that is like yours, such as `benchmarks/thick-cylinder/`, and name it after the problem.
2. Change `benchmark.py`. Its function `cases()` returns one or more `Case`s, each with a part, a spec and a function that
   compares the result with the theory. Compute the reference from its formula rather than pasting a number. Everything
   you can import from `harness` is described in `benchmarks/harness.py`.
3. Change `README.md`. It needs three headings:
   - **Problem**: the shape, how it is held and loaded.
   - **Reference**: the formula, where it is published (book, edition, equation or page; or the number of a NAFEMS
     benchmark), and what it assumes.
   - **Tolerance**: why the limits are what they are.
4. Run it, which needs both solvers. `-s` shows the ratios:

   ```bash
   pytest -s tests/test_benchmarks.py -k name-of-your-folder
   ```

   Without the solvers, the same command still checks your README, and CI does the rest when you open the pull request.
5. Add its rows to the table in `docs/validation.md`, and a line to `CHANGELOG.md` under "Added".

**Give a reason for the tolerance.** It is the sum of effects that you can name and bound, such as what the
formula leaves out, and the mesh error that you asked the check to settle to. Do not run the test
first and pick a tolerance that fits. If the result is outside your bound, that is a finding: please open an
issue.

Keep it under about 20 seconds. Results from another finite element program are not a reference solution,
though they are useful in an issue.

## Changing how a verdict is reached

Read [docs/method.md](docs/method.md) first. Say what gets better and what could now pass that should not.
List it in the changelog under **Verdicts**.

## Releasing

For maintainers:

1. Set the version in `pyproject.toml`, and move "Unreleased" in `CHANGELOG.md` under it with the date.
2. Merge that, then publish a GitHub release with the tag `v` and the version, such as `v0.1.0`.

`.github/workflows/release.yml` builds the package, tests it and publishes it to PyPI. Its first lines
say what to set up on PyPI once, before the first release.
