"""Run check files for the GitHub Action, and report on them. See action.yml.

Reads SPECS and INCONCLUSIVE from the environment, and writes a job summary, an
annotation for each part that did not pass, and the outputs "verdict" and "json".
"""

import glob
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

ICONS = {"pass": "✅ pass", "fail": "❌ fail", "inconclusive": "❔ inconclusive", "error": "⚠️ error"}


def find(patterns: str) -> tuple[list[str], list[str]]:
    """The check files that match, and the patterns that match nothing."""
    found: dict[str, None] = {}
    empty = []
    for pattern in filter(None, map(str.strip, patterns.splitlines())):
        matches = sorted(path for path in glob.glob(pattern, recursive=True) if Path(path).is_file())
        found.update(dict.fromkeys(Path(path).as_posix() for path in matches))
        if not matches:
            empty.append(pattern)
    return list(found), empty


def summary(data: dict[str, Any]) -> str:
    lines = [
        "## partcheck",
        "",
        "| Check | Verdict | Requirement | Result | Limit |",
        "|---|---|---|---|---|",
    ]
    notes = []
    for result in data["results"]:
        name, verdict = cell(f"`{result['spec']}`"), ICONS[result["verdict"]]
        if result["report"] is None:
            lines.append(f"| {name} | {verdict} | | | |")
            notes.append(f"**{name}** could not be checked:\n\n```text\n{result['error']['message']}\n```")
            continue
        for check in result["report"]["checks"]:
            lines.append(
                f"| {name} | {ICONS[check['verdict']]} | {cell(check['requirement'])} "
                f"| {check['value']:.4g} {check['unit']} | {check['limit']:.4g} {check['unit']} |"
            )
            if check["verdict"] != "pass":
                notes.append(f"**{name}**, {cell(check['requirement'])}: {cell(check['reason'])}")
        notes += [f"**{name}**, warning: {cell(text)}" for text in result["report"]["warnings"]]
    if notes:
        lines += ["", *(f"- {note}" if "\n" not in note else f"\n{note}\n" for note in notes)]
    lines += [
        "",
        "A pass covers only what partcheck checks. It does not replace review by a qualified engineer.",
    ]
    return "\n".join(lines) + "\n"


def cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def annotation(result: dict[str, Any], level: str) -> str:
    if result["report"] is None:
        text = result["error"]["message"]
    else:
        missed = [check for check in result["report"]["checks"] if check["verdict"] != "pass"]
        text = "\n".join(f"{check['requirement']}: {check['verdict']}. {check['reason']}" for check in missed)
    return (
        f"::{level} file={escape(result['spec'], ':,')},title=partcheck {result['verdict']}::{escape(text)}"
    )


def escape(text: str, more: str = "") -> str:
    """As GitHub's workflow commands need it, so that no text can start a command of its own."""
    for character in "%\r\n" + more:
        text = text.replace(character, f"%{ord(character):02X}")
    return text


def main() -> int:
    inconclusive = os.environ.get("INCONCLUSIVE", "fail")
    if inconclusive not in ("fail", "warn"):
        print(f"::error::partcheck: inconclusive must be fail or warn, got {escape(inconclusive)}")
        return 3
    specs, empty = find(os.environ["SPECS"])
    if empty or not specs:
        # A job that checks nothing must not be green.
        print(f"::error::partcheck: no check file matches {escape(', '.join(empty) or 'an empty list')}")
        return 3
    command = [sys.executable, "-m", "partcheck", "run", "--json", "--", *specs]
    done = subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8")
    try:
        data = json.loads(done.stdout)
    except ValueError:
        print(f"::error::partcheck: stopped with code {done.returncode} and gave no results")
        return 3
    saved = Path(os.environ["RUNNER_TEMP"]) / "partcheck.json"
    saved.write_text(done.stdout, encoding="utf-8")
    text = summary(data)
    # Text from a check file must not be able to give GitHub a command.
    pause = uuid.uuid4().hex
    print(f"::stop-commands::{pause}\n{text}\n::{pause}::")
    for result in data["results"]:
        if result["verdict"] != "pass":
            warn = result["verdict"] == "inconclusive" and inconclusive == "warn"
            print(annotation(result, "warning" if warn else "error"))
    for variable, content in (
        ("GITHUB_STEP_SUMMARY", text),
        ("GITHUB_OUTPUT", f"verdict={data['verdict']}\njson={saved}\n"),
    ):
        with open(os.environ[variable], "a", encoding="utf-8") as file:
            file.write(content)
    if data["verdict"] == "inconclusive" and inconclusive == "warn":
        return 0
    return done.returncode


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
