"""The places that repeat something from the code agree with it."""

import json
import re
import runpy
import tomllib
from importlib.resources import files
from pathlib import Path

import pytest

import partcheck
from partcheck import BUILTIN_MATERIALS

ROOT = Path(__file__).parent.parent
VALUES = ("youngs_modulus", "poissons_ratio", "density", "yield_strength")


def test_every_material_is_in_the_schema():
    schema = files(partcheck).joinpath("partcheck-v1.schema.json").read_text(encoding="utf-8")
    names = next(found for found in _lists(json.loads(schema)) if "steel-s235" in found)
    assert sorted(names) == sorted(BUILTIN_MATERIALS)


def _lists(value):
    if isinstance(value, list):
        yield value
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _lists(item)


@pytest.mark.parametrize("material", BUILTIN_MATERIALS.values(), ids=lambda m: m.name)
def test_every_material_is_documented_with_a_source(material):
    text = (ROOT / "docs" / "check-files.md").read_text(encoding="utf-8")
    row = re.search(rf"^\| `{material.name}` \| (.+?) \| (.+?) \|", text, re.MULTILINE)
    assert row, "add a row to the table in docs/check-files.md"
    assert [float(cell.replace(" ", "")) for cell in row.groups()] == [
        material.yield_strength_mpa,
        material.youngs_modulus_mpa,
    ]
    assert material.source != "supplied in the spec" and len(material.source) > 10


def test_the_schema_and_docs_are_in_step_with_the_material_files():
    sync = runpy.run_path(str(ROOT / "scripts" / "sync_materials.py"))
    for path, update in ((sync["SCHEMA"], sync["schema"]), (sync["DOCS"], sync["docs"])):
        text = path.read_text(encoding="utf-8")
        assert update(text) == text, "run: python scripts/sync_materials.py"


def test_every_value_of_every_material_has_its_own_source():
    paths = list((ROOT / "src" / "partcheck" / "materials_data").iterdir())
    assert sorted(path.stem for path in paths) == sorted(BUILTIN_MATERIALS)
    for path in paths:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        assert data.keys() == {"title", "limits", *VALUES}, path.name
        for key in VALUES:
            assert data[key].keys() == {"value", "source"} and len(data[key]["source"]) > 10, (path.name, key)


def test_links_between_documents_work():
    """On PyPI, the README has no files around it, so its links are full addresses."""
    base = "https://github.com/opensourcedragon/partcheck/blob/main/"
    for document in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]:
        for link in re.findall(r"\]\(([^)\s]+)\)", document.read_text(encoding="utf-8")):
            path = link.split("#")[0]
            if path.startswith(base):
                assert (ROOT / path.removeprefix(base)).is_file(), (document.name, link)
            elif path and "://" not in path:
                assert document.name != "README.md", f"{link} would not work on PyPI"
                assert (document.parent / path).is_file(), (document.name, link)


def test_the_release_workflow_can_only_be_started_by_a_release():
    import yaml

    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    workflow = yaml.load(text, yaml.BaseLoader)
    assert workflow["on"] == {"release": {"types": ["published"]}}
    allowed = [name for name, job in workflow["jobs"].items() if "id-token" in job.get("permissions", {})]
    assert allowed == ["publish"] and "id-token" not in workflow["permissions"]


def test_the_changelog_is_ready_for_this_version():
    with (ROOT / "pyproject.toml").open("rb") as file:
        version = tomllib.load(file)["project"]["version"]
    assert version in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
