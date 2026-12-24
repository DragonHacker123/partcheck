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

1. Add a `Material` to `BUILTIN_MATERIALS` in `src/partcheck/materials.py`:

   ```python
   (
       Material(
           name="steel-s275",
           youngs_modulus_mpa=210_000,
           poissons_ratio=0.30,
           density_kg_m3=7850,
           yield_strength_mpa=275,
           source="EN 10025-2 minimum yield for thickness up to 16 mm; EN 1993-1-1 constants",
       ),
   )
   ```

2. Add its name to the list in `src/partcheck/partcheck-v1.schema.json`.
3. Add a row to the table in `docs/check-files.md`.
4. Add a line to `CHANGELOG.md`.

`pytest tests/test_docs.py` checks that you did not miss a place.

**The source is what gets reviewed.** It must be a standard, or a producer's or public
handbook's data that a reviewer can look up. In the pull request, give the edition, the table or clause, and a
link if there is one. Shop pages, wikis and AI answers are not sources.

- **Yield strength** is the *minimum* that the standard specifies, not a typical value. For metals
  without a clear yield point, use the 0.2% proof stress.
- **The name** includes the condition, because it changes the yield strength: `-t6`, not just `6061`.
- **`source`** says which limits apply, such as thickness or temper. If yield falls with
  thickness, give the value for the thinnest range and say so.
- **It must suit the method**: a ductile metal, the same in all directions. Cast iron, plastics,
  composites and 3D-printed materials do not, because partcheck compares von Mises stress with yield.

## Adding a benchmark

A benchmark is a problem whose answer is known without partcheck.

1. Add a test to `tests/test_benchmarks.py`. Build the part with build123d in the test, run `check` and
   compare the result with the formula. Compute the reference in the test rather than pasting a number.
2. Add a row to the table in `docs/benchmarks.md` with the ratio you got, and a paragraph on the tolerance.
3. In the pull request, give the **reference solution**: the formula, where it is published (book, edition,
   equation or page; or the number of a NAFEMS benchmark), and what it
   assumes.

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
