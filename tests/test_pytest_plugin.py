"""The pytest plugin, by running pytest inside pytest."""

import subprocess
import sys
from pathlib import Path

import pytest
from helpers import box, bracket, save

from partcheck import tools

EXAMPLES = Path(__file__).parent.parent / "examples"
BAR = """\
part: part-under-test.step
material: steel-s235
fix: left
load: {faces: right, force: [0, 0, -20]}
require: {max_displacement: "<= LIMIT mm"}
"""
SHARP = """\
part: part-under-test.step
material: steel-s235
fix: top
load: {faces: right, force: [0, 0, -100]}
require: {safety_factor: ">= 1.5"}
settings: {max_nodes: 5000}
"""


@pytest.fixture
def bar(pytester):
    """The part that BAR is about, in the folder where pytest will run."""
    return save(box(100, 10, 5), pytester.path)


def write(pytester, name: str, text: str) -> None:
    (pytester.path / name).write_text(text, encoding="utf-8")


@pytest.mark.solver
def test_check_files_are_collected_and_judged(pytester, bar):
    write(pytester, "good.partcheck.yaml", BAR.replace("LIMIT", "0.5"))
    write(pytester, "weak.partcheck.yaml", BAR.replace("LIMIT", "0.1"))
    write(pytester, "typo.partcheck.yaml", BAR.replace("fix:", "fxi:"))
    write(pytester, "other.yaml", "not: a check")
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=1, failed=2)
    result.stdout.fnmatch_lines(
        [
            "*good.partcheck.yaml::good PASSED*",
            "*typo.partcheck.yaml::typo FAILED*",
            "*weak.partcheck.yaml::weak FAILED*",
            "typo.partcheck.yaml: fxi: unknown key. Did you mean 'fix'?*",
            "weak.partcheck.yaml: FAIL (steel-s235)",
            "*maximum displacement: fail: 0.3* mm*limit 0.1 mm*",
        ]
    )
    result.stdout.no_fnmatch_line("*Traceback*")


@pytest.mark.solver
def test_inconclusive_fails_unless_told_otherwise(pytester):
    save(bracket(None), pytester.path)
    write(pytester, "sharp.partcheck.yaml", SHARP)
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["sharp.partcheck.yaml: INCONCLUSIVE*"])

    result = pytester.runpytest("--partcheck-inconclusive=warn")
    result.assert_outcomes(passed=1, warnings=1)
    result.stdout.fnmatch_lines(["*InconclusiveWarning: sharp.partcheck.yaml: INCONCLUSIVE*"])

    pytester.makeini("[pytest]\npartcheck_inconclusive = warn")
    pytester.runpytest().assert_outcomes(passed=1, warnings=1)
    pytester.runpytest("--partcheck-inconclusive=fail").assert_outcomes(failed=1)


@pytest.mark.solver
def test_warnings_about_a_part_that_passes_are_shown(pytester):
    save(box(100, 10, 1), pytester.path)
    text = BAR.replace("LIMIT", "40").replace("-20", "-2.8") + "settings: {max_nodes: 30000}\n"
    write(pytester, "bends.partcheck.yaml", text)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1, warnings=1)
    result.stdout.fnmatch_lines(["*PassedWithWarning: bends.partcheck.yaml: the displacement is over 5%*"])


@pytest.mark.solver
def test_a_part_bent_past_yield_does_not_pass(pytester):
    """Even if only its displacement was limited. This used to pass, with a warning."""
    save(box(100, 10, 1), pytester.path)
    text = BAR.replace("LIMIT", "40").replace("-20", "-12") + "settings: {max_nodes: 30000}\n"
    write(pytester, "yields.partcheck.yaml", text)
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["yields.partcheck.yaml: INCONCLUSIVE*", "*The stress is above yield*"])


def test_a_wrong_option_is_refused(pytester):
    pytester.makeini("[pytest]\npartcheck_inconclusive = ignore")
    result = pytester.runpytest()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*partcheck_inconclusive must be one of fail, warn, got 'ignore'*"])


@pytest.mark.solver
def test_the_fixture_runs_check_files_and_specs(pytester, bar):
    write(pytester, "good.yaml", BAR.replace("LIMIT", "0.5"))
    write(pytester, "weak.yaml", BAR.replace("LIMIT", "0.1"))
    pytester.makepyfile(
        """
        import dataclasses
        from pathlib import Path
        import pytest
        from partcheck import CheckFile, Requirements, Settings, Verdict

        def test_file(partcheck_run, monkeypatch, tmp_path):
            monkeypatch.chdir(tmp_path)  # paths start from this file, not from here
            assert partcheck_run("good.yaml").verdict is Verdict.PASS

        def test_failing_file(partcheck_run):
            partcheck_run("weak.yaml")

        def test_spec(partcheck_run):
            spec = CheckFile.load(Path(__file__).with_name("good.yaml")).spec
            report = partcheck_run("part-under-test.step", spec, Settings(max_nodes=50_000))
            assert report.levels[-1].max_displacement_mm == pytest.approx(0.303, rel=0.01)
            stricter = dataclasses.replace(spec, requirements=Requirements(max_displacement_mm=0.1))
            with pytest.raises(AssertionError, match="FAIL"):
                partcheck_run("part-under-test.step", stricter)
        """
    )
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=2, failed=1)
    result.stdout.fnmatch_lines(["*test_failing_file FAILED*", "*CheckFailed: weak.yaml: FAIL*"])


@pytest.mark.parametrize("option", [(), ("--partcheck-inconclusive=warn",)])
@pytest.mark.parametrize("variable", [tools.CCX_ENV_VAR, tools.GMSH_ENV_VAR])
def test_a_missing_solver_is_an_error_never_a_pass_or_skip(pytester, bar, monkeypatch, variable, option):
    monkeypatch.setenv(variable, "/nowhere/program")
    write(pytester, "good.partcheck.yaml", BAR.replace("LIMIT", "0.5"))
    pytester.makepyfile("def test_unused(partcheck_run): pass")
    result = pytester.runpytest(*option)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(errors=2)
    result.stdout.fnmatch_lines([f"{variable} is set to '/nowhere/program'*"])
    result.stdout.no_fnmatch_line("*Traceback*")


def test_ccx_not_installed_says_how_to_get_it(pytester, bar, monkeypatch):
    monkeypatch.delenv(tools.CCX_ENV_VAR, raising=False)
    monkeypatch.setattr("partcheck.pytest_plugin.find_gmsh", lambda: None)
    monkeypatch.setenv("PATH", str(pytester.path))
    write(pytester, "good.partcheck.yaml", BAR.replace("LIMIT", "0.5"))
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["CalculiX is not installed, or not on PATH.*see the README*"])


def test_the_plugin_does_not_slow_down_other_pytest_runs():
    """The CAD kernel takes seconds to load, and every pytest run loads the plugin."""
    code = "import sys, partcheck.pytest_plugin; sys.exit('build123d' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


@pytest.mark.solver
def test_the_examples_through_pytest(pytester):
    count = len(list(EXAMPLES.rglob("*.partcheck.yaml")))
    assert count >= 4
    pytester.runpytest(str(EXAMPLES)).assert_outcomes(passed=count)
