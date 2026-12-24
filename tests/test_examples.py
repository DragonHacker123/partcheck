"""The example parts are what their scripts make, and their check files suit them."""

import runpy
from pathlib import Path

import pytest

from partcheck import CheckFile
from partcheck.geometry import load_step, select_faces

EXAMPLES = Path(__file__).parent.parent / "examples"
CHECKS = sorted(EXAMPLES.rglob("*.partcheck.yaml"))
SCRIPTS = sorted(EXAMPLES.glob("*/part.py"))


@pytest.mark.parametrize("path", CHECKS, ids=lambda path: path.stem)
def test_every_check_file_chooses_faces_of_its_part(path):
    """CI also runs each of them with the solvers. Here, no load is on a face that is held."""
    file = CheckFile.load(path)
    part = load_step(file.part)
    held = {face for fixture in file.spec.fixtures for face in select_faces(part, fixture.faces)}
    loaded = [face for load in file.spec.loads for face in select_faces(part, load.faces)]
    assert held and loaded and held.isdisjoint(loaded) and len(set(loaded)) == len(loaded)


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.parent.name)
def test_the_part_is_what_its_script_makes(script, tmp_path):
    """A CI job of its own runs the CadQuery one, because the other tests do not need CadQuery."""
    library = "cadquery" if "import cadquery" in script.read_text(encoding="utf-8") else "build123d"
    pytest.importorskip(library)
    made = runpy.run_path(str(script))["make"]()
    kept = load_step(next(script.parent.glob("*.step")))
    shape = made.val() if library == "cadquery" else made
    volume = shape.Volume() if library == "cadquery" else shape.volume
    faces = shape.Faces() if library == "cadquery" else shape.faces()
    assert volume == pytest.approx(kept.volume, rel=1e-6) and len(faces) == len(kept.faces)


def test_there_are_examples_from_both_libraries():
    text = [script.read_text(encoding="utf-8") for script in SCRIPTS]
    assert any("import cadquery" in t for t in text) and any("import build123d" in t for t in text)
