"""The MCP server: ``partcheck mcp``.

Every tool reads files through :class:`~partcheck.allowed.AllowedFolders` and does
its slow work through :func:`~partcheck.jobs.run_job`. This module only decides
what an agent sees. Its rule is that no answer can be mistaken for a pass.
"""

import json
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from .allowed import CHECK_SUFFIXES, STEP_SUFFIXES, AllowedFile, AllowedFolders
from .checkfile import CheckFile, parse_selector, selector_data
from .errors import PartcheckError
from .jobs import run_job
from .materials import BUILTIN_MATERIALS
from .spec import ForceLoad, Spec

UNITS = "mm, mm2, mm3, N, MPa, Hz, kg/m3, seconds"
_MAX_CHECK_FILE_BYTES = 100_000
_GEOMETRY_TIME_LIMIT_S = 120.0
_GEOMETRY_JOBS = 2
_KEPT_REPORTS = 50
_MAX_ERROR = 3000  # characters
_MAX_FACES = 100
_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

_INSTRUCTIONS = """\
partcheck strength-tests one solid CAD part (a STEP file) against a check file (YAML) with \
finite element analysis. Usual order: inspect_part to see the faces, write a check file, \
preview_selection for each selector in it, then run_check.

A verdict is pass, fail or inconclusive. Inconclusive is not a pass, and a tool error means \
that there is no verdict at all. Never report either as a pass. When you report a result, \
include the assumptions and warnings that came with it. The result is an aid to judgement and \
does not replace review by a qualified engineer.

A check file looks like this:

part: bracket.step  # relative to the folder of the check file
material: aluminium-6061-t6  # from list_materials, or your own properties
fix: top
load: {faces: {radius: 4 mm}, force: [0, 0, -100 N]}  # or pressure: 0.5 MPa
require: {safety_factor: ">= 2", max_displacement: "<= 1 mm", first_frequency: ">= 100 Hz"}
"""

_ASSUMPTIONS = (
    "Linear static analysis: small movements, and stress in proportion to load.",
    "Strength means peak von Mises stress against yield. That suits ductile metals, "
    "not brittle, layered or 3D-printed materials.",
    "Fixed faces are perfectly rigid. Real supports give way, and stress near them is an estimate.",
    "Only the loads listed in the setup act, all at once. The part's own weight is not included.",
    "Not checked: buckling, fatigue, impact, creep, temperature, contact, bolt preload, residual stress.",
    "This does not replace review by a qualified engineer.",
)

Triple = tuple[float, float, float]
Verdict = Literal["pass", "fail", "inconclusive"]


@dataclass(frozen=True, kw_only=True)
class Limits:
    """What the person who starts the server allows."""

    folders: tuple[str, ...] = (".",)
    max_file_mb: float = 20
    max_nodes: int = 100_000
    max_runs: int = 2
    time_limit_s: float = 900


class Face(BaseModel):
    index: int = Field(description="Only for reading this result: it changes when the part does.")
    kind: str
    area_mm2: float
    centre_mm: Triple = Field(description="Centroid. For a hole it is on the axis, not on the face.")
    normal: Triple | None = Field(description="Outward direction, for a flat face.")
    radius_mm: float | None


class SelectableFace(Face):
    selector: str | dict[str, Any] | None = Field(
        description="Picks this face alone. Copy it into a check file, as in 'fix: <selector>'."
    )


class PartInfo(BaseModel):
    part: str
    units: str = UNITS
    size_mm: Triple = Field(description="Bounding box along x, y and z.")
    lower_mm: Triple
    upper_mm: Triple
    volume_mm3: float
    area_mm2: float
    face_count: int
    faces: list[SelectableFace]
    next_face: int | None = Field(description="Pass this as first_face for more. Null if there are no more.")


class Selection(BaseModel):
    part: str
    units: str = UNITS
    selector: str | dict[str, Any] = Field(description="The selector as it was understood, lengths in mm.")
    match_count: int
    face_count: int = Field(description="Faces of the whole part.")
    faces: list[Face] = Field(description=f"The faces that match, at most {_MAX_FACES}.")
    image: str = Field(description="What the image shows, or why there is none.")


class Check(BaseModel):
    requirement: str
    verdict: Verdict
    value: float
    uncertainty: float | None = Field(
        description="Spread over the last three meshes. Null if there were fewer: value is then a guess."
    )
    limit: float
    unit: str
    reason: str


class CheckSummary(BaseModel):
    verdict: Verdict
    meaning: str = Field(description="What the verdict does and does not say. Read this first.")
    run_id: str = Field(description="For get_report.")
    check_file: str
    part: str
    units: str = UNITS
    checks: list[Check]
    safety_factor: float | None = Field(
        description="Yield strength over peak von Mises stress. "
        "Null unless a safety factor was required and its check reached a pass or fail."
    )
    setup: list[str] = Field(description="How the check file was understood.")
    assumptions: list[str]
    warnings: list[str]
    elapsed_s: float


class MeshInfo(BaseModel):
    size_mm: float
    nodes: int
    elements: int
    peak_von_mises_mpa: float | None
    peak_location_mm: Triple | None
    peak_is_on_clamp: bool | None
    max_displacement_mm: float | None
    frequencies_hz: list[float]


class MaterialInfo(BaseModel):
    name: str
    yield_strength_mpa: float
    youngs_modulus_mpa: float
    poissons_ratio: float
    density_kg_m3: float
    source: str


class FullReport(CheckSummary):
    material: MaterialInfo
    meshes: list[MeshInfo] = Field(description="Coarse to fine. The checks use the last one.")
    stopped_because: str
    applied_force_n: Triple | None
    reaction_force_n: Triple | None
    tool_versions: dict[str, str]


class Materials(BaseModel):
    units: str = UNITS
    note: str
    materials: list[MaterialInfo]


def serve(limits: Limits) -> None:
    """Serve on standard input and output until the client goes away."""
    make_server(limits).run("stdio")


def make_server(limits: Limits) -> MCPServer:
    server = MCPServer(
        "partcheck",
        version=version("partcheck"),
        instructions=_INSTRUCTIONS,
        log_level="WARNING",
        subscriptions=False,
    )
    tools = _Tools(limits)
    for title, tool in (
        ("Inspect a part", tools.inspect_part),
        ("Preview a face selection", tools.preview_selection),
        ("Run a strength check", tools.run_check),
        ("Get a full report", tools.get_report),
        ("List materials", tools.list_materials),
    ):
        server.tool(title=title, annotations=_READ_ONLY)(tool)
    return server


PartPath = Annotated[
    str, Field(description="A .step or .stp file. A relative path starts from the first allowed folder.")
]


class _Tools:
    def __init__(self, limits: Limits) -> None:
        self._limits = limits
        self._folders = AllowedFolders(limits.folders)
        self._geometry_jobs = anyio.Semaphore(_GEOMETRY_JOBS)
        self._runs = 0
        self._reports: OrderedDict[str, FullReport] = OrderedDict()

    async def inspect_part(
        self,
        part: PartPath,
        ctx: Context,
        first_face: Annotated[int, Field(ge=0, description="Skip the faces before this one.")] = 0,
        max_faces: Annotated[int, Field(ge=1, le=_MAX_FACES)] = 40,
    ) -> PartInfo:
        """Measure a STEP part and list its faces, each with a selector for use in a check file.

        Gives the bounding box, volume, surface area, and the type, area, position and
        direction or radius of every face. Lengths are converted to mm, whatever the unit of
        the file. The file must hold exactly one solid. This does not test the part's strength.
        """
        file = self._read_part(part)
        found = await self._geometry({"name": "inspect"}, file, ctx)
        faces = found["faces"]
        end = first_face + max_faces
        lower, upper = found["lower_mm"], found["upper_mm"]
        return PartInfo(
            part=str(file.path),
            size_mm=_round([b - a for a, b in zip(lower, upper, strict=True)]),
            lower_mm=_round(lower),
            upper_mm=_round(upper),
            volume_mm3=_round(found["volume_mm3"]),
            area_mm2=_round(found["area_mm2"]),
            face_count=len(faces),
            faces=[SelectableFace(**_round(face)) for face in faces[first_face:end]],
            next_face=end if end < len(faces) else None,
        )

    async def preview_selection(
        self,
        part: PartPath,
        selector: Annotated[
            str | dict[str, Any],
            Field(
                description="Written as in a check file. Either a side of the bounding box (top, bottom, "
                "left, right, front, back), or an object with one or more of: at (a side), kind (plane, "
                "cylinder, cone, sphere, torus), normal ([x, y, z]), radius, nearest ([x, y, z]), and "
                "count (how many faces you expect). Lengths are in mm unless they say otherwise: '0.5 in'."
            ),
        ],
        ctx: Context,
        image: Annotated[bool, Field(description="Also return a picture.")] = True,
    ) -> Annotated[CallToolResult, Selection]:
        """Show which faces of a part a selector matches, before you use it in a check file.

        Lists the matching faces and returns a picture of the part with them in orange. Use it
        for every fixture and load: a check on the wrong face still gives a confident verdict.
        A selector that matches nothing is an error. This does not test the part's strength.
        """
        try:
            understood = selector_data(parse_selector(selector))
        except PartcheckError as error:
            raise _error(error) from error
        file = self._read_part(part)
        found = await self._geometry({"name": "preview", "selector": selector, "image": image}, file, ctx)
        if found["png"]:
            shows = (
                "The part from two opposite corners, matching faces in orange. A face may be hidden in both."
            )
        else:
            shows = "None: the part has too much detail to draw." if image else "None was asked for."
        result = Selection(
            part=str(file.path),
            selector=understood,
            match_count=len(found["faces"]),
            face_count=found["face_count"],
            faces=[Face(**_round(face)) for face in found["faces"][:_MAX_FACES]],
            image=shows,
        ).model_dump(mode="json")
        content: list[Any] = [TextContent(type="text", text=json.dumps(result))]
        if found["png"]:
            content.append(ImageContent(type="image", data=found["png"], mime_type="image/png"))
        return CallToolResult(content=content, structured_content=result)

    async def run_check(
        self,
        check_file: Annotated[
            str,
            Field(
                description="A .yaml check file. A relative path starts from the first allowed folder. "
                "The part that it names must also be in an allowed folder."
            ),
        ],
        ctx: Context,
        time_limit_s: Annotated[
            float | None,
            Field(gt=0, description="Give up after this many seconds. The server may have a lower limit."),
        ] = None,
    ) -> CheckSummary:
        """Strength-test a part against a check file with finite element analysis.

        Takes from seconds to several minutes, and reports progress. The verdict is "pass" only
        if every requirement is met by more than the uncertainty. "inconclusive" is NOT a pass:
        the reason says what could not be decided. An error means that there is no verdict.
        To make a run faster, set 'settings: {max_nodes: 20000}' in the check file; fewer nodes
        make an inconclusive result more likely. Use get_report for the details of each mesh.
        """
        started = time.monotonic()
        parts: list[AllowedFile] = []

        def find_part(path: Path) -> Path:
            parts.append(self._read_step(path))
            return parts[0].path

        try:
            source = self._folders.read(check_file, CHECK_SUFFIXES, _MAX_CHECK_FILE_BYTES)
            text = source.content.decode("utf-8")
            file = CheckFile.parse(text, source.path, find_part)
        except UnicodeDecodeError as error:
            raise _no_verdict(PartcheckError(f"{check_file} is not UTF-8 text")) from error
        except PartcheckError as error:
            raise _no_verdict(error) from error

        if self._runs >= self._limits.max_runs:
            raise _no_verdict(
                PartcheckError(
                    f"{self._runs} checks are already running, which is the limit. "
                    "Try again when one has finished"
                )
            )
        self._runs += 1
        try:
            report = await run_job(
                {
                    "name": "check",
                    "text": text,
                    "path": source.path.name,
                    "part": parts[0].path.name,
                    "max_nodes": self._limits.max_nodes,
                },
                {parts[0].path.name: parts[0].content},
                min(time_limit_s or self._limits.time_limit_s, self._limits.time_limit_s),
                _reporter(ctx),
            )
        except PartcheckError as error:
            raise _no_verdict(error) from error
        finally:
            self._runs -= 1

        full = self._full_report(file, report, time.monotonic() - started)
        self._reports[full.run_id] = full
        if len(self._reports) > _KEPT_REPORTS:
            self._reports.popitem(last=False)
        return CheckSummary(**{name: getattr(full, name) for name in CheckSummary.model_fields})

    async def get_report(
        self, run_id: Annotated[str, Field(description="The run_id that run_check returned.")]
    ) -> FullReport:
        """Get the full details of an earlier run_check from this session.

        Adds to its summary the results from each mesh, the location of the peak stress, the
        balance of forces, the material's properties and the versions of the solvers. The
        verdict is the one that run_check gave: nothing is calculated again.
        """
        try:
            return self._reports[run_id]
        except KeyError:
            raise ToolError(
                f"No report {run_id!r}. Only the last {_KEPT_REPORTS} finished runs since the server "
                "started are kept, and a run that ended in an error has none. Use run_check again."
            ) from None

    async def list_materials(self) -> Materials:
        """List the built-in materials: yield strength, stiffness, density and where they come from.

        Use a name exactly as it is written here. For any other material, give your own
        properties in the check file; there is no default and no closest match.
        """
        return Materials(
            note="Yield strengths are the minimum that the standard specifies, often only up to some "
            "thickness: see source. For another material, write in the check file 'material: {name: ..., "
            "youngs_modulus: 71 GPa, poissons_ratio: 0.33, density: 2700 kg/m3, yield_strength: 260 MPa}'.",
            materials=[MaterialInfo(**vars(material)) for material in BUILTIN_MATERIALS.values()],
        )

    def _read_part(self, path: str) -> AllowedFile:
        try:
            return self._read_step(path)
        except PartcheckError as error:
            raise _error(error) from error

    def _read_step(self, path: str | Path) -> AllowedFile:
        return self._folders.read(path, STEP_SUFFIXES, int(self._limits.max_file_mb * 1e6))

    async def _geometry(self, job: dict[str, Any], file: AllowedFile, ctx: Context) -> Any:
        limit = min(_GEOMETRY_TIME_LIMIT_S, self._limits.time_limit_s)
        try:
            async with self._geometry_jobs:
                return await run_job(
                    {**job, "part": file.path.name}, {file.path.name: file.content}, limit, _reporter(ctx)
                )
        except PartcheckError as error:
            raise _error(error) from error

    def _full_report(self, file: CheckFile, report: dict[str, Any], elapsed_s: float) -> FullReport:
        needs, limits = file.spec.requirements, self._limits
        checks = [Check(**_round(check)) for check in report["checks"]]
        # The strength check comes first if there is one.
        strength_known = needs.min_safety_factor is not None and checks[0].verdict != "inconclusive"
        assumptions = list(_ASSUMPTIONS)
        if file.settings.max_nodes > limits.max_nodes:
            assumptions.append(
                f"This server allows meshes of up to {limits.max_nodes} nodes, "
                f"not the {file.settings.max_nodes} that would otherwise apply."
            )
        return FullReport(
            verdict=report["verdict"],
            meaning=_meaning(report["verdict"], checks),
            run_id=secrets.token_hex(4),
            check_file=str(file.path),
            part=str(file.part),
            checks=checks,
            safety_factor=_round(report["safety_factor"]) if strength_known else None,
            setup=_setup(file.spec),
            assumptions=assumptions,
            warnings=report["warnings"],
            elapsed_s=round(elapsed_s, 1),
            material=MaterialInfo(**report["material"]),
            meshes=[MeshInfo(**_round(level)) for level in report["levels"]],
            stopped_because=report["stopped_because"],
            applied_force_n=_round(report["applied_force_n"]),
            reaction_force_n=_round(report["reaction_force_n"]),
            tool_versions=report["tool_versions"],
        )


def _meaning(verdict: str, checks: list[Check]) -> str:
    def those(wanted: str) -> str:
        return " ".join(f"{c.requirement}: {c.reason}" for c in checks if c.verdict == wanted)

    if verdict == "pass":
        return (
            "PASS. Every requirement in the check file is met by more than the mesh uncertainty, "
            "under the assumptions listed. Nothing else was checked."
        )
    undecided = those("inconclusive")
    if verdict == "fail":
        failed = "; ".join(c.requirement for c in checks if c.verdict == "fail")
        return f"FAIL. Not met: {failed}." + (f" Also undecided: {undecided}" if undecided else "")
    return (
        "INCONCLUSIVE. This is NOT a pass: the part has not been shown to meet its requirements, "
        f"nor to miss them. {undecided}"
    )


def _setup(spec: Spec) -> list[str]:
    material = spec.material
    lines = [f"material: {material.name}, yield {material.yield_strength_mpa:g} MPa ({material.source})"]
    for fixture in spec.fixtures:
        lines.append(f"held in {', '.join(fixture.axes)}: {json.dumps(selector_data(fixture.faces))}")
    for load in spec.loads:
        if isinstance(load, ForceLoad):
            what = "total force [{:g}, {:g}, {:g}] N".format(*load.force_n)
        else:
            what = f"pressure {load.pressure_mpa:g} MPa, positive into the material,"
        lines.append(f"{what} on: {json.dumps(selector_data(load.faces))}")
    return lines


def _reporter(ctx: Context) -> Callable[[float, str], Any]:
    async def report(seconds: float, message: str) -> None:
        # There is no total: nobody knows in advance how many meshes it will take.
        await ctx.report_progress(seconds, message=f"{message} ({seconds:.0f} s)")

    return report


def _error(error: PartcheckError) -> ToolError:
    text = str(error)
    return ToolError(text if len(text) <= _MAX_ERROR else f"{text[:_MAX_ERROR]}\n... (cut short)")


def _no_verdict(error: PartcheckError) -> ToolError:
    return ToolError(
        "NO VERDICT. The check was not carried out, so this is neither a pass nor a fail. "
        + str(_error(error))
    )


def _round(value: Any) -> Any:
    """Six significant digits are plenty for a reader, and cheaper."""
    if isinstance(value, float):
        return float(f"{value:.6g}") + 0.0
    if isinstance(value, (list, tuple)):
        # Next to a coordinate of 50, one of 1e-15 is only noise.
        largest = max((abs(v) for v in value if isinstance(v, float)), default=0.0)
        return [0.0 if isinstance(v, float) and abs(v) < 1e-9 * largest else _round(v) for v in value]
    if isinstance(value, dict):
        return {key: _round(item) for key, item in value.items()}
    return value
