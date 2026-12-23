"""The pytest plugin: collects ``*.partcheck.yaml`` and provides ``partcheck_run``.

pytest loads this in every run where partcheck is installed, so nothing here
may import the CAD kernel until a check is about to run.
"""

import warnings
from collections.abc import Callable
from os import PathLike
from pathlib import Path
from typing import Any, Literal

import pytest

from .checkfile import CheckFile
from .errors import PartcheckError, ToolNotFoundError
from .report import Report, Verdict
from .settings import Settings
from .spec import Spec
from .tools import find_ccx, find_gmsh

SUFFIX = ".partcheck.yaml"
_OPTION = "partcheck_inconclusive"
_CHOICES = ("fail", "warn")


class InconclusiveWarning(UserWarning):
    """A check was inconclusive, and the options say not to fail for that."""


class PassedWithWarning(UserWarning):
    """The part passed, but the report has a warning about the result."""


class CheckFailed(AssertionError):
    """The part did not pass. The message is the whole report."""


def pytest_addoption(parser: pytest.Parser) -> None:
    text = "what an inconclusive partcheck result does to its test: fail (the default) or warn"
    parser.getgroup("partcheck").addoption(
        "--partcheck-inconclusive", dest=_OPTION, choices=_CHOICES, default=None, help=text
    )
    parser.addini(_OPTION, text, default="fail")


def pytest_configure(config: pytest.Config) -> None:
    if _on_inconclusive(config) not in _CHOICES:
        raise pytest.UsageError(
            f"{_OPTION} must be one of {', '.join(_CHOICES)}, got {_on_inconclusive(config)!r}"
        )


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> "CheckFileCollector | None":
    if file_path.name.endswith(SUFFIX):
        return CheckFileCollector.from_parent(parent, path=file_path)
    return None


class CheckFileCollector(pytest.File):
    def collect(self) -> "list[CheckItem]":
        return [CheckItem.from_parent(self, name=self.path.name.removesuffix(SUFFIX))]


class CheckItem(pytest.Item):
    def setup(self) -> None:
        _require_tools()

    def runtest(self) -> None:
        _judge(CheckFile.load(self.path).run(), self.path.name, self.config)

    def repr_failure(self, excinfo: pytest.ExceptionInfo[BaseException], style: Any = None) -> Any:
        if isinstance(excinfo.value, (PartcheckError, CheckFailed)):
            return str(excinfo.value)  # a traceback into partcheck would only hide it
        return super().repr_failure(excinfo, style)

    def reportinfo(self) -> tuple[Path, None, str]:
        return self.path, None, self.name


@pytest.fixture
def partcheck_run(request: pytest.FixtureRequest) -> Callable[..., Report]:
    """Check a part, and fail the test unless it passes.

    ``partcheck_run("bracket.partcheck.yaml")`` runs a check file, and
    ``partcheck_run("bracket.step", spec, settings)`` a part with a ``Spec``.
    Paths are relative to the test file. Returns the ``Report`` of a part that
    passed. To look at the report of a part that should not pass, call
    ``partcheck.check`` or ``CheckFile.run``, which leave the judging to you.
    """
    _require_tools()

    def run(path: str | PathLike[str], spec: Spec | None = None, settings: Settings | None = None) -> Report:
        full_path = request.path.parent / path
        if spec is None:
            if settings is not None:
                raise TypeError("settings go with a Spec; a check file has its own")
            report = CheckFile.load(full_path).run()
        else:
            from .runner import check  # loads the CAD kernel

            report = check(full_path, spec, settings)
        _judge(report, str(path), request.config)
        return report

    return run


def _require_tools() -> None:
    """Stop with an error if a solver is missing. Never a skip: that looks like a pass."""
    try:
        find_gmsh()
        find_ccx()
    except ToolNotFoundError as error:
        pytest.fail(str(error), pytrace=False)


def _on_inconclusive(config: pytest.Config) -> Literal["fail", "warn"]:
    return config.getoption(_OPTION) or config.getini(_OPTION)  # type: ignore[no-any-return]


def _judge(report: Report, name: str, config: pytest.Config) -> None:
    text = f"{name}: {report}"
    if report.verdict is Verdict.INCONCLUSIVE and _on_inconclusive(config) == "warn":
        warnings.warn(InconclusiveWarning(text), stacklevel=3)
    elif report.verdict is not Verdict.PASS:
        raise CheckFailed(text)
    else:
        for warning in report.warnings:
            warnings.warn(PassedWithWarning(f"{name}: {warning}"), stacklevel=3)
