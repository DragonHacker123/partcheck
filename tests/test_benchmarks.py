"""Whole checks, from STEP file to report, against published solutions.

This runs every folder in benchmarks/. To add a benchmark, add a folder: see
CONTRIBUTING.md. If a comparison fails, find out why; do not widen its limits.
"""

import math
import os
import runpy
import sys
from pathlib import Path

import pytest
from helpers import save

from partcheck import check

ROOT = Path(__file__).parent.parent / "benchmarks"
FOLDERS = sorted(path.parent for path in ROOT.glob("*/benchmark.py"))
sys.path.insert(0, str(ROOT))  # for "from harness import"


def _cases():
    for folder in FOLDERS:
        for case in runpy.run_path(str(folder / "benchmark.py"))["cases"]():
            yield pytest.param(folder.name, case, id=f"{folder.name}-{case.name}")


@pytest.mark.solver
@pytest.mark.parametrize(("name", "case"), list(_cases()))
def test_benchmark(name, case, tmp_path):
    from harness import Result

    report = check(save(case.part, tmp_path), case.spec, case.settings, work_dir=tmp_path / "work")
    compared = case.compare(Result(report, tmp_path / "work"))
    assert compared
    lines = [
        f"| {name} | {case.name} | {c.what} | {c.ratio:.5f} | {c.low:.6g} to {c.high:.6g} |" for c in compared
    ]
    print(*lines, sep="\n")
    if table := os.environ.get("PARTCHECK_BENCHMARK_TABLE"):
        with open(table, "a", encoding="utf-8") as file:
            print(*lines, sep="\n", file=file)
    for c in compared:
        assert math.isfinite(c.ratio) and c.low <= c.ratio <= c.high, c


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda folder: folder.name)
def test_every_benchmark_says_where_its_reference_comes_from(folder):
    text = (folder / "README.md").read_text(encoding="utf-8")
    for heading in ("## Problem", "## Reference", "## Tolerance"):
        assert heading in text, f"{folder.name}/README.md needs '{heading}'"
