"""The ``partcheck`` command.

Exit codes are part of the interface: see ``EXIT_CODES`` and the README.
"""

import argparse
import contextlib
import ctypes
import json
import math
import os
import sys
import traceback
from collections import Counter
from collections.abc import Iterator, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Any, NoReturn

from .checkfile import CheckFile, selector_data
from .errors import PartcheckError
from .materials import BUILTIN_MATERIALS
from .report import Report
from .spec import FaceSelector

# Python itself exits with 1 after a crash and argparse with 2 after a typing
# mistake. Both must be told apart from a verdict, so main() turns them into 3.
EXIT_CODES = {"pass": 0, "fail": 1, "inconclusive": 2, "error": 3}
# With several specs, the first of these that occurred decides the exit code.
_WORST_FIRST = ("error", "fail", "inconclusive", "pass")

_EPILOG = """\
exit codes:
  0  pass: every requirement of every spec is met
  1  fail: a requirement is not met
  2  inconclusive: a result is too uncertain to call
  3  error: a check could not be carried out, or the command was wrong
If specs differ, the exit code is that of the worst: error, then fail, then
inconclusive.
"""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_CODES["error"], f"{self.prog}: error: {message}\n")


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a Windows console cannot show every file name
            stream.reconfigure(errors="backslashreplace")
    args = _parser().parse_args(argv)
    try:
        code: int = args.command(args)
        sys.stdout.flush()
        return code
    except PartcheckError as error:
        print(f"partcheck: error: {error}", file=sys.stderr)
    except KeyboardInterrupt:
        print("partcheck: cancelled, no verdict", file=sys.stderr)
    except Exception:
        traceback.print_exc()
        print("partcheck: error: unexpected, see above. This is a bug in partcheck", file=sys.stderr)
    return EXIT_CODES["error"]


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="partcheck",
        description="Strength-test CAD parts.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"partcheck {version('partcheck')}")
    commands = parser.add_subparsers(required=True, metavar="command")

    def add(name: str, text: str, command: Any) -> argparse.ArgumentParser:
        sub: argparse.ArgumentParser = commands.add_parser(
            name, help=text, description=text, epilog=_EPILOG, formatter_class=parser.formatter_class
        )
        sub.set_defaults(command=command)
        return sub

    run = add("run", "check parts against their specs", _run)
    run.add_argument("specs", nargs="+", metavar="spec", help="a check file, such as bracket.partcheck.yaml")
    run.add_argument("--json", action="store_true", help="print one JSON object instead of text")
    inspect = add("inspect", "list the faces of a part, with a selector for each", _inspect)
    inspect.add_argument("part", help="a STEP file")
    add("materials", "list the built-in materials", _materials)
    add("doctor", "check that Gmsh and CalculiX are installed and working", _doctor)
    mcp = add("mcp", "serve partcheck to AI agents over MCP, on standard input and output", _mcp)
    mcp.add_argument(
        "--allow-dir",
        action="append",
        metavar="DIR",
        help="a folder that may be read, with everything in it; repeat for more (default: the current one)",
    )
    mcp.add_argument(
        "--max-file-mb", type=positive_number, default=20, metavar="MB", help="largest STEP file (20)"
    )
    mcp.add_argument(
        "--max-nodes", type=whole_number, default=100_000, metavar="N", help="largest mesh (100000)"
    )
    mcp.add_argument(
        "--max-runs", type=whole_number, default=2, metavar="N", help="checks at the same time (2)"
    )
    mcp.add_argument(
        "--time-limit", type=positive_number, default=900, metavar="S", help="seconds per check (900)"
    )
    return parser


def _run(args: argparse.Namespace) -> int:
    results = []
    for spec in args.specs:
        result, text = _run_one(spec)
        results.append(result)
        if not args.json:
            print(text, flush=True)
    counts = Counter(result["verdict"] for result in results)
    worst = next(outcome for outcome in _WORST_FIRST if counts[outcome])
    if args.json:
        print(json.dumps({"verdict": worst, "results": results}, indent=2, allow_nan=False))
    elif len(results) > 1:
        print(", ".join(f"{counts[outcome]} {outcome}" for outcome in EXIT_CODES if counts[outcome]))
    return EXIT_CODES[worst]


def _run_one(spec: str) -> tuple[dict[str, Any], str]:
    """Run one spec. An error is a result too, so that the other specs still run."""
    result: dict[str, Any] = {"spec": spec, "part": None, "verdict": "error", "error": None, "report": None}
    try:
        with _kernel_messages_on_stderr():
            file = CheckFile.load(spec)
            result["part"] = str(file.part)
            report: Report = file.run()
    except PartcheckError as error:
        result["error"] = {"type": type(error).__name__, "message": str(error)}
    except Exception as error:
        traceback.print_exc()
        result["error"] = {
            "type": type(error).__name__,
            "message": f"unexpected, a bug in partcheck: {error}",
        }
    else:
        result.update(verdict=report.verdict.value, report=report.to_dict())
        return result, f"{spec}: {report}"
    return result, f"{spec}: ERROR\n  {result['error']['message']}"


@contextlib.contextmanager
def _kernel_messages_on_stderr() -> Iterator[None]:
    """Keep the CAD kernel's messages out of the results.

    It is C++ and writes to file descriptor 1 itself, so replacing sys.stdout
    would not stop it. C also buffers what it writes, so that has to be flushed
    while the descriptor still points to standard error.
    """
    sys.stdout.flush()
    saved = os.dup(1)
    os.dup2(2, 1)
    try:
        yield
    finally:
        ctypes.CDLL("ucrtbase" if os.name == "nt" else None).fflush(None)
        os.dup2(saved, 1)
        os.close(saved)


def _inspect(args: argparse.Namespace) -> int:
    from .geometry import face_info, load_step, suggest_selectors  # loads the CAD kernel

    part = load_step(args.part)
    size = " x ".join(f"{b - a:.5g}" for a, b in zip(part.lower, part.upper, strict=True))
    lower, upper = (
        " ".join(f"{round(v, 6) + 0.0:.5g}" for v in corner) for corner in (part.lower, part.upper)
    )
    print(f"{args.part}: {size} mm, from ({lower}) to ({upper}), volume {part.volume:.5g} mm3\n")
    rows = [("index", "type", "area mm2", "center mm", "direction or radius", "selector")]
    for face, selector in zip(face_info(part), suggest_selectors(part), strict=True):
        shape = ""
        if face.normal is not None:
            shape = "normal " + _triple(face.normal, 3)
        elif face.radius_mm is not None:
            shape = f"radius {face.radius_mm:.5g}"
        row = (str(face.index), face.kind, f"{face.area_mm2:.5g}", _triple(face.centre_mm, 5), shape)
        rows.append((*row, _selector_text(selector)))
    _print_table(rows)
    print("\nUse a selector as 'fix: ...' or as 'faces: ...' in a load. Index numbers are only for")
    print("reading this table: they change when the part does.")
    return EXIT_CODES["pass"]


def _materials(args: argparse.Namespace) -> int:
    rows: list[tuple[str, ...]] = [("name", "yield MPa", "E MPa", "Poisson", "density kg/m3", "source")]
    for m in BUILTIN_MATERIALS.values():
        numbers = (m.yield_strength_mpa, m.youngs_modulus_mpa, m.poissons_ratio, m.density_kg_m3)
        rows.append((m.name, *(f"{number:g}" for number in numbers), m.source))
    _print_table(rows)
    return EXIT_CODES["pass"]


def _doctor(args: argparse.Namespace) -> int:
    from .doctor import diagnose  # loads the CAD kernel

    results = diagnose()
    for result in results:
        print(f"{'ok' if result.ok else 'PROBLEM':8} {result.name}: {result.detail}")
    return EXIT_CODES["pass" if all(result.ok for result in results) else "error"]


def _mcp(args: argparse.Namespace) -> int:
    folders = args.allow_dir or ["."]
    if not args.allow_dir and Path.cwd() == Path.cwd().parent:
        # Some clients start servers here. It would allow every file on the computer.
        raise PartcheckError("the current folder is the root of the disk. Say what to allow with --allow-dir")
    try:
        from .mcp_server import Limits, serve
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in ("mcp", "mcp_types", "pydantic", "anyio", "PIL"):
            raise
        raise PartcheckError(
            f"the MCP server needs the 'mcp' extra ({error.name} is missing). "
            "Install it with: pip install 'partcheck[mcp]'"
        ) from error
    limits = Limits(
        folders=tuple(folders),
        max_file_mb=args.max_file_mb,
        max_nodes=args.max_nodes,
        max_runs=args.max_runs,
        time_limit_s=args.time_limit,
    )
    with contextlib.suppress(KeyboardInterrupt):
        serve(limits)
    return EXIT_CODES["pass"]


def positive_number(text: str) -> float:
    value = float(text)
    if not 0 < value < math.inf:
        raise ValueError
    return value


def whole_number(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError
    return value


def _selector_text(selector: FaceSelector | None) -> str:
    """The selector as it would be written in a check file."""
    if selector is None:
        return "-"
    data = selector_data(selector)
    if isinstance(data, str):
        return data
    return "{nearest: [" + ", ".join(f"{value:.10g}" for value in data["nearest"]) + "]}"


def _triple(values: tuple[float, float, float], digits: int) -> str:
    # Rounding first turns kernel noise such as -1e-17 into a plain 0.
    return "({}, {}, {})".format(*(f"{round(value, 6) + 0.0:.{digits}g}" for value in values))


def _print_table(rows: Sequence[Sequence[str]]) -> None:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        print("  ".join(text.ljust(width) for text, width in zip(row, widths, strict=True)).rstrip())
