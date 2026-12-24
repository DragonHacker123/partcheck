"""The script behind the GitHub Action. CI runs the action itself."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "action" / "run.py"
action = runpy.run_path(str(SCRIPT))
CHECK = {
    "requirement": "maximum displacement",
    "value": 1.0,
    "limit": 2.0,
    "unit": "mm",
    "reason": "Settled.",
}


def result(verdict: str, spec: str = "a.partcheck.yaml") -> dict:
    if verdict == "error":
        return {"spec": spec, "verdict": verdict, "report": None, "error": {"message": "no\n::notice::hi"}}
    report = {"checks": [{**CHECK, "verdict": verdict}], "warnings": ["a | b"]}
    return {"spec": spec, "verdict": verdict, "report": report, "error": None}


@pytest.fixture
def run(tmp_path):
    """Run the script in tmp_path, with a partcheck that prints these results."""

    def go(results, specs="**/*.partcheck.yaml", inconclusive="fail", code=0, output=None):
        worst = next(
            (v for v in ("error", "fail", "inconclusive") if v in [r["verdict"] for r in results]), "pass"
        )
        text = json.dumps({"verdict": worst, "results": results}) if output is None else output
        fake = tmp_path / "lib" / "partcheck"
        fake.mkdir(parents=True, exist_ok=True)
        (fake / "__init__.py").touch()
        (fake / "__main__.py").write_text(f"import sys\nprint({text!r})\nsys.exit({code})\n")
        for name in ("summary", "output"):
            (tmp_path / name).write_text("")
        env = {
            **os.environ,
            "PYTHONPATH": str(tmp_path / "lib"),
            "SPECS": specs,
            "INCONCLUSIVE": inconclusive,
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "GITHUB_OUTPUT": str(tmp_path / "output"),
        }
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )

    (tmp_path / "a.partcheck.yaml").touch()
    return go


def test_a_pass(run, tmp_path):
    done = run([result("pass")])
    assert done.returncode == 0 and commands(done) == []
    summary = (tmp_path / "summary").read_text(encoding="utf-8")
    assert "| `a.partcheck.yaml` | ✅ pass | maximum displacement | 1 mm | 2 mm |" in summary
    assert "a \\| b" in summary and "qualified engineer" in summary
    outputs = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines())
    assert outputs["verdict"] == "pass" and json.loads(Path(outputs["json"]).read_text())["verdict"] == "pass"


@pytest.mark.parametrize(("verdict", "code"), [("fail", 1), ("inconclusive", 2), ("error", 3)])
def test_anything_else_fails_the_job(run, verdict, code):
    done = run([result("pass", "b.partcheck.yaml"), result(verdict)], code=code)
    assert done.returncode == code
    (command,) = commands(done)
    assert command.startswith(f"::error file=a.partcheck.yaml,title=partcheck {verdict}::")


def test_inconclusive_can_be_a_warning_but_never_a_pass(run, tmp_path):
    done = run([result("inconclusive")], inconclusive="warn", code=2)
    assert done.returncode == 0 and "::warning file=a" in done.stdout
    assert "verdict=inconclusive" in (tmp_path / "output").read_text()
    assert run([result("inconclusive"), result("fail")], inconclusive="warn", code=1).returncode == 1


def commands(done) -> list[str]:
    """What GitHub would obey: nothing between stop-commands and its token."""
    found, token = [], None
    for line in done.stdout.splitlines():
        if token is None and line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
        elif token is None and line.startswith("::"):
            found.append(line)
        elif line == f"::{token}::":
            token = None
    assert token is None
    return found


def test_text_from_a_check_file_cannot_give_a_command(run):
    done = run([result("error")], code=3)
    assert "\n::notice::hi" in done.stdout  # it is there to read
    assert commands(done) == ["::error file=a.partcheck.yaml,title=partcheck error::no%0A::notice::hi"]


@pytest.mark.parametrize("specs", ["", "nothing/*.yaml", "*.partcheck.yaml\nmistyped.yaml"])
def test_checking_nothing_is_an_error(run, specs):
    done = run([result("pass")], specs=specs)
    assert done.returncode == 3 and "::error::partcheck: no check file matches" in done.stdout


def test_a_crash_is_an_error(run):
    done = run([], output="Segmentation fault", code=0)
    assert done.returncode == 3 and "gave no results" in done.stdout


def test_a_wrong_input_is_an_error(run):
    assert run([result("pass")], inconclusive="ignore").returncode == 3


def test_files_are_found_once_and_in_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "sub dir").mkdir()
    for name in ("b.partcheck.yaml", "a.partcheck.yaml", "sub dir/c.partcheck.yaml"):
        (tmp_path / name).touch()
    found = ["a.partcheck.yaml", "b.partcheck.yaml", "sub dir/c.partcheck.yaml"]
    assert action["find"]("**/*.partcheck.yaml\n  a.partcheck.yaml\n") == (found, [])
