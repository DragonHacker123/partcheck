import os
from collections.abc import Callable

import pytest

from partcheck.errors import ToolNotFoundError
from partcheck.tools import find_ccx, find_gmsh


def _missing(find: Callable[[], object]) -> str | None:
    try:
        find()
    except ToolNotFoundError as error:
        return str(error)
    return None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Skip tests whose programs are missing, unless they are required.

    CI sets PARTCHECK_REQUIRE_SOLVERS, so that a broken install there fails the
    build instead of quietly skipping every benchmark.
    """
    for marker, needed in (("solver", (find_gmsh, find_ccx)), ("gmsh", (find_gmsh,))):
        marked = [item for item in items if item.get_closest_marker(marker)]
        missing = next(filter(None, map(_missing, needed)), None) if marked else None
        if missing is None:
            continue
        if os.environ.get("PARTCHECK_REQUIRE_SOLVERS"):
            raise pytest.UsageError(f"PARTCHECK_REQUIRE_SOLVERS is set, but: {missing}")
        for item in marked:
            item.add_marker(pytest.mark.skip(reason=missing))
