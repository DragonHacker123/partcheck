"""Reading check files: what they mean, and what is said about mistakes."""

import json
import re
from importlib.resources import files
from pathlib import Path

import jsonschema
import pytest
import yaml

import partcheck
from partcheck import (
    CheckFile,
    FaceSelector,
    Fixture,
    ForceLoad,
    PressureLoad,
    SpecError,
    UnknownMaterialError,
)
from partcheck.units import DENSITY, DIMENSIONS, FORCE, FREQUENCY, LENGTH, PLAIN, PRESSURE, TIME, quantity

EXAMPLE = Path(__file__).parent.parent / "examples" / "bracket.partcheck.yaml"
SCHEMA = json.loads((files(partcheck) / "partcheck-v1.schema.json").read_text(encoding="utf-8"))

MINIMAL = """\
part: bracket.step
material: aluminium-6061-t6
fix: {nearest: [0, 0, 2.5]}
load: {faces: top, force: [0, 0, -500]}
require: {safety_factor: ">= 2", max_displacement: "<= 0.5 mm"}
"""
MATERIAL = {
    "name": "batch 12",
    "youngs_modulus": "71 GPa",
    "poissons_ratio": 0.33,
    "density": "2.7 g/cm3",
    "yield_strength": 260,
}


@pytest.fixture
def load(tmp_path):
    """Load a check file from text, or from MINIMAL with some keys replaced."""

    def load(source: str | dict) -> CheckFile:
        (tmp_path / "bracket.step").touch()
        if isinstance(source, dict):
            source = yaml.safe_dump({**yaml.safe_load(MINIMAL), **source})
        path = tmp_path / "bracket.partcheck.yaml"
        path.write_text(source, encoding="utf-8")
        return CheckFile.load(path)

    return load


def schema_accepts(data: object) -> bool:
    return jsonschema.Draft202012Validator(SCHEMA).is_valid(data)


def test_a_minimal_file(load, tmp_path):
    file = load(MINIMAL)
    assert file.part == tmp_path / "bracket.step"
    assert file.spec.material is partcheck.BUILTIN_MATERIALS["aluminium-6061-t6"]
    assert file.spec.fixtures == (Fixture(faces=FaceSelector(nearest_mm=(0, 0, 2.5))),)
    assert file.spec.loads == (ForceLoad(faces=FaceSelector(at="zmax"), force_n=(0, 0, -500)),)
    needs = file.spec.requirements
    assert (needs.min_safety_factor, needs.max_displacement_mm, needs.min_frequency_hz) == (2, 0.5, None)
    assert file.settings == partcheck.Settings()


def test_every_feature_at_once(load):
    file = load(
        """
        version: 1
        part: bracket.step
        material: {name: batch 12, youngs_modulus: 71 GPa, poissons_ratio: 0.33,
                   density: 2.7 g/cm3, yield_strength: 260}
        fix:
          - bottom
          - {faces: {at: left}, axes: [x]}
          - {radius: 0.5 in, count: 2, axes: [y, z]}
        load:
          - {faces: {kind: plane, normal: [0, 0, 2]}, force: [0, 1 kN, -5e2]}
          - {radius: 4, pressure: -2 bar}
        require: {first_frequency: ">=0.1 kHz", safety_factor: ">= 1.5"}
        settings: {max_nodes: 5000, timeout: 2 min}
        """
    )
    assert file.spec.fixtures == (
        Fixture(faces=FaceSelector(at="zmin")),
        Fixture(faces=FaceSelector(at="xmin"), axes=("x",)),
        Fixture(faces=FaceSelector(radius_mm=12.7, count=2), axes=("y", "z")),
    )
    assert file.spec.loads == (
        ForceLoad(faces=FaceSelector(kind="plane", normal=(0, 0, 2)), force_n=(0, 1000, -500)),
        PressureLoad(faces=FaceSelector(radius_mm=4), pressure_mpa=-0.2),
    )
    assert file.spec.material.youngs_modulus_mpa == 71000 and file.spec.material.density_kg_m3 == 2700
    assert file.spec.requirements.min_frequency_hz == 100
    assert (file.settings.max_nodes, file.settings.timeout_s) == (5000, 120)


def test_the_part_is_found_from_the_files_folder_not_the_current_one(tmp_path, monkeypatch):
    (tmp_path / "specs").mkdir()
    (tmp_path / "cad").mkdir()
    (tmp_path / "cad" / "a.step").touch()
    text = MINIMAL.replace("bracket.step", "../cad/a.step")
    (tmp_path / "specs" / "a.yaml").write_text(text)
    monkeypatch.chdir(tmp_path)
    assert CheckFile.load("specs/a.yaml").part.samefile(tmp_path / "cad" / "a.step")
    absolute = tmp_path / "specs" / "b.yaml"
    absolute.write_text(MINIMAL.replace("bracket.step", (tmp_path / "cad" / "a.step").as_posix()))
    assert CheckFile.load(absolute).part == tmp_path / "cad" / "a.step"


@pytest.mark.parametrize(
    ("value", "dimension", "expected"),
    [
        (5, LENGTH, 5),
        ("5", LENGTH, 5),
        ("5mm", LENGTH, 5),
        (" 1.5e-1 cm ", LENGTH, 1.5),
        (".5 m", LENGTH, 500),
        ("1 in", LENGTH, 25.4),
        ("250 um", LENGTH, 0.25),
        ("-2 kN", FORCE, -2000),
        ("1 lbf", FORCE, 4.4482216),
        ("1 kgf", FORCE, 9.80665),
        ("1 GPa", PRESSURE, 1000),
        ("1 psi", PRESSURE, 0.006894757),
        ("1 ksi", PRESSURE, 6.894757),
        ("1 bar", PRESSURE, 0.1),
        ("1 Pa", PRESSURE, 1e-6),
        ("1 kHz", FREQUENCY, 1000),
        ("7.85 g/cm3", DENSITY, 7850),
        ("0.5 h", TIME, 1800),
    ],
)
def test_units(value, dimension, expected):
    assert quantity(value, dimension, "x") == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize(
    ("change", "error", "schema_catches_it"),
    [
        # Unknown and missing keys
        ({"colour": "red"}, "colour: unknown key. Allowed here: version, part,", True),
        ({"loads": []}, "loads: unknown key. Did you mean 'load'?", True),
        ({"fixtures": "top"}, "fixtures: unknown key. Did you mean 'fix'?", True),
        ({"fix": {"nearst": [0, 0, 0]}}, "fix.nearst: unknown key. Did you mean 'nearest'?", True),
        ({"fix": ["top", {"faces": {"rad": 1}}]}, "fix[1].faces.rad: unknown key. Did you mean", True),
        ({"load": {"faces": "top", "forse": 1}}, "load.forse: unknown key. Did you mean 'force'?", True),
        ({"require": {"min_frequency": 1}}, "Did you mean 'first_frequency'?", True),
        ({"settings": {"nodes": 1}}, "settings.nodes: unknown key. Did you mean 'max_nodes'?", True),
        ({"fix": {"index": 3}}, "fix.index: faces cannot be chosen by number", True),
        ({"material": {**MATERIAL, "yield": 1}}, "material.yield: unknown key", True),
        ({"material": {"name": "x"}}, "material.youngs_modulus: missing. Add for example", True),
        # Versions
        ({"version": 2}, "version: this partcheck reads format version 1, got 2", True),
        ({"version": "1"}, "version: this partcheck reads format version 1, got '1'", True),
        ({"version": True}, "version: this partcheck reads", True),
        # Units
        ({"require": {"max_displacement": "<= 0.5 N"}}, "'N' is a unit of force, but this is a length", True),
        ({"load": {"faces": "top", "force": [0, 0, "5 MPa"]}}, "load.force[2]: 'MPa' is a unit of", True),
        ({"load": {"faces": "top", "pressure": "5 mpa"}}, "unknown unit 'mpa'. Did you mean 'MPa'?", True),
        ({"load": {"faces": "top", "pressure": "5 furlongs"}}, "Use one of MPa, Pa", True),
        ({"require": {"safety_factor": ">= 2 mm"}}, "safety_factor: this has no unit", True),
        ({"require": {"first_frequency": ">= 5 mm"}}, "'mm' is a unit of length, but this is a freq", True),
        # Comparisons
        ({"require": {"safety_factor": 2}}, 'this is a minimum, so write it as ">= 2", got 2', True),
        ({"require": {"safety_factor": "<= 2"}}, 'write it as ">= 2"', True),
        ({"require": {"safety_factor": "> 2"}}, 'write it as ">= 2"', True),
        ({"require": {"max_displacement": ">= 1 mm"}}, 'a maximum, so write it as "<= 1 mm"', True),
        ({"require": {"max_displacement": "<= 1 + 1"}}, "unknown unit '+ 1'", True),
        ({"require": {"max_displacement": "<= __import__('os')"}}, "expected a length", True),
        ({"require": {"max_displacement": "<="}}, "expected a length", True),
        ({"require": {"max_displacement": "<= -1"}}, "must be greater than zero", True),
        ({"require": {"safety_factor": ">= 0.5"}}, "must be at least 1", False),
        ({"require": {"safety_factor": None}}, 'write it as ">= 2"', True),
        ({"require": {}}, "require: expected at least one of safety_factor", True),
        ({"require": "strong"}, "require: expected at least one of", True),
        # Values of the wrong shape
        ({"part": 5}, "part: expected the path of a STEP file", True),
        ({"part": "missing.step"}, "part: file not found", False),
        ({"material": "aluminium"}, "material: unknown material 'aluminium'", True),
        ({"material": None}, "material: unknown material None", True),
        (
            {"material": {**MATERIAL, "poissons_ratio": 0.5}},
            "material: material poissons_ratio must be",
            False,
        ),
        ({"material": {**MATERIAL, "name": ""}}, "material: material name must be", True),
        ({"fix": None}, "fix: is empty. Add for example 'fix: bottom'", True),
        ({"fix": []}, "fix: is empty", True),
        ({"fix": "upper"}, "expected a side (xmin, ", True),
        ({"fix": "botom"}, "Did you mean 'bottom'?", True),
        ({"fix": {"axes": ["x"]}}, "fix: does not say which faces", True),
        ({"fix": {"count": 2}}, "fix: needs at least one of at, kind", True),
        ({"fix": {"faces": "top", "radius": 2}}, "fix.radius: move this inside faces", True),
        ({"fix": {"faces": "top", "axes": ["x", "x"]}}, "fix.axes: expected a list of different", True),
        ({"fix": {"faces": "top", "axes": "x"}}, "fix.axes: expected a list", True),
        ({"fix": {"kind": "flat"}}, "fix.kind: expected one of plane", True),
        ({"fix": {"normal": [0, 0, 0]}}, "fix.normal: must not be zero", False),
        ({"fix": {"nearest": [0, 0]}}, "fix.nearest: expected three numbers", True),
        ({"fix": {"nearest": [0, 0, True]}}, "fix.nearest[2]: expected a length", True),
        ({"fix": {"radius": 0}}, "fix.radius: must be greater than zero", True),
        # Took minutes to refuse when the pattern could backtrack.
        ({"fix": {"radius": "1" + " " * 2000 + "\n\nx\ny"}}, "got 2006 characters of text", True),
        ({"fix": {"radius": 2, "count": 0}}, "fix.count: expected a whole number", True),
        ({"load": "top"}, "load: expected faces and a force or pressure", True),
        ({"load": {"faces": "top"}}, "load: has no force or pressure", True),
        ({"load": {"faces": "top", "force": [0, 0, 1], "pressure": 1}}, "has both force and pressure", True),
        ({"load": [{"faces": "top", "force": [0, 0, 0]}]}, "load[0].force: must not be zero", False),
        ({"load": {"faces": "top", "pressure": 0}}, "load.pressure: must not be zero", False),
        ({"load": {"faces": "top", "pressure": "1e999"}}, "not a finite number", False),
        ({"settings": {"max_nodes": 1.5}}, "settings.max_nodes: expected a whole number", True),
        ({"settings": {"timeout": "5 mm"}}, "'mm' is a unit of length, but this is a time", True),
        ({"settings": 5}, "settings: expected keys and values", True),
    ],
)
def test_mistakes_name_the_field_and_the_fix(load, change, error, schema_catches_it):
    with pytest.raises(SpecError) as raised:
        load(change)
    assert str(raised.value).startswith("bracket.partcheck.yaml: ")
    assert error in str(raised.value)
    assert schema_accepts({**yaml.safe_load(MINIMAL), **change}) is not schema_catches_it


@pytest.mark.parametrize("key", ["part", "material", "fix", "load", "require"])
def test_missing_keys(load, key):
    data = {k: v for k, v in yaml.safe_load(MINIMAL).items() if k != key}
    with pytest.raises(SpecError, match=rf"yaml: {key}: missing\. .*Add for example '{key}:"):
        load(yaml.safe_dump(data))
    assert not schema_accepts(data)


def test_a_frequency_alone_needs_no_load(load):
    data = yaml.safe_load(MINIMAL)
    del data["load"]
    data["require"] = {"first_frequency": ">= 50"}
    assert load(yaml.safe_dump(data)).spec.loads == ()
    assert schema_accepts(data)


def test_the_kind_of_error_is_kept(load):
    with pytest.raises(UnknownMaterialError):
        load({"material": "cheese"})


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("", "must hold keys and values"),
        ("- a\n- b", "must hold keys and values"),
        ("part: [", "not valid YAML: line 1"),
        ("part: a\n---\npart: b", "not valid YAML"),
        ("part: a.step\npart: b.step", "line 2, column 1: the key 'part' is given twice"),
        ("fix: {at: top, at: bottom}", "the key 'at' is given twice"),
        ("1: a", "keys must be words"),
        ("part: !!python/object/apply:os.system ['true']", "could not determine a constructor"),
        ("a: &a [x]\nb: *a", "aliases (*name) are not supported"),
        ("a: &a\n  b: *a", "aliases (*name) are not supported"),
        ("require:\n  safety_factor: >= 2", 'Put quotes round a comparison: ">= 2"'),
        ("require: {safety_factor: >= 2}", 'Put quotes round a comparison: ">= 2"'),
        ("a: " + "[" * 5000, "nested too deeply"),
        ("part: \x00", "not valid YAML"),
    ],
)
def test_malformed_yaml(load, text, error):
    with pytest.raises(SpecError, match=re.escape(error)):
        load(text)


def test_yaml_1_1_surprises_are_gone(load):
    """PyYAML would read these as 8 and 90."""
    text = MINIMAL.replace("nearest: [0, 0, 2.5]", "nearest: [010, 0, 1e1]")
    assert load(text).spec.fixtures[0].faces.nearest_mm == (10, 0, 10)
    with pytest.raises(SpecError, match=r"force\[0\]: unknown unit ':30'"):
        load(MINIMAL.replace("[0, 0, -500]", "[1:30, 0, 0]"))


def test_files_that_cannot_be_read(tmp_path):
    with pytest.raises(SpecError, match="file not found"):
        CheckFile.load(tmp_path / "nothing.yaml")
    (tmp_path / "folder.yaml").mkdir()
    with pytest.raises(SpecError, match="cannot read"):
        CheckFile.load(tmp_path / "folder.yaml")
    (tmp_path / "latin.yaml").write_bytes(b"part: \xff")
    with pytest.raises(SpecError, match="cannot read"):
        CheckFile.load(tmp_path / "latin.yaml")
    with pytest.raises(SpecError, match=r"must end in \.yaml"):
        CheckFile.load(tmp_path / "bracket.toml")
    with pytest.raises(SpecError, match=r"Use CheckFile\.load"):
        partcheck.Spec.from_file(tmp_path / "bracket.yaml")


def test_the_schema_is_valid_and_accepts_what_the_loader_does(load):
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    for change in (
        {},
        {"version": 1, "material": MATERIAL, "settings": {"max_nodes": 10, "timeout": "5 min"}},
        {"fix": ["top", {"radius": "4 mm", "axes": ["x"]}, {"faces": {"at": "left", "count": 1}}]},
        {"load": [{"at": "top", "pressure": "1 bar"}, {"kind": "cone", "force": [0, "1 kN", ".5"]}]},
    ):
        load(change)
        assert schema_accepts({**yaml.safe_load(MINIMAL), **change}), change
    assert schema_accepts(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))


def test_the_schema_knows_every_unit():
    """Its patterns are written out by hand, so they could fall behind."""
    shared, top = SCHEMA["$defs"], SCHEMA["properties"]
    needs = top["require"]["properties"]
    every_unit = {unit for dimension in DIMENSIONS for unit in dimension.units}
    for dimension, definition, comparison in (
        (LENGTH, shared["length"], ""),
        (LENGTH, shared["positive_length"], ""),
        (FORCE, shared["force"], ""),
        (PRESSURE, shared["pressure"], ""),
        (PRESSURE, shared["positive_pressure"], ""),
        (PLAIN, shared["number"], ""),
        (DENSITY, top["material"]["anyOf"][1]["properties"]["density"], ""),
        (TIME, top["settings"]["properties"]["timeout"], ""),
        (LENGTH, needs["max_displacement"], "<= "),
        (FREQUENCY, needs["first_frequency"], ">= "),
        (PLAIN, needs["safety_factor"], ">= "),
    ):
        for unit in every_unit:
            accepted = jsonschema.Draft202012Validator(definition).is_valid(f"{comparison}5 {unit}")
            assert accepted == (unit in dimension.units), (dimension.name, unit)
    assert top["material"]["anyOf"][0]["enum"] == list(partcheck.BUILTIN_MATERIALS)
