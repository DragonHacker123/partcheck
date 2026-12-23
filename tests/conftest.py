import os

import pytest

from partcheck.errors import ToolNotFoundError
from partcheck.tools import find_ccx, find_gmsh


def _missing_tools() -> str | None:
    try:
        find_gmsh()
        find_ccx()
    except ToolNotFoundError as error:
        return str(error)
    return None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Skip solver tests if the solvers are missing, unless they are required.

    CI sets PARTCHECK_REQUIRE_SOLVERS, so that a broken install there fails the
    build instead of quietly skipping every benchmark.
    """
    solver_items = [item for item in items if item.get_closest_marker("solver")]
    missing = _missing_tools() if solver_items else None
    if missing is None:
        return
    if os.environ.get("PARTCHECK_REQUIRE_SOLVERS"):
        raise pytest.UsageError(f"PARTCHECK_REQUIRE_SOLVERS is set, but: {missing}")
    for item in solver_items:
        item.add_marker(pytest.mark.skip(reason=missing))
