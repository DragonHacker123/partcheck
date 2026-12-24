import dataclasses
import json

import pytest

from partcheck import (
    BUILTIN_MATERIALS,
    FaceSelector,
    ForceLoad,
    PressureLoad,
    Requirements,
    Settings,
    Spec,
    SpecError,
    UnknownMaterialError,
    get_material,
)


def example() -> dict:
    return {
        "material": "steel-s235",
        "fixtures": [{"faces": {"at": "xmin"}}],
        "loads": [
            {"type": "force", "faces": {"at": "xmax"}, "force_n": [0, 0, -20]},
            {"type": "pressure", "faces": {"kind": "cylinder", "radius_mm": 5}, "pressure_mpa": 2},
        ],
        "requirements": {"min_safety_factor": 2},
    }


def test_from_dict_builds_the_spec():
    spec = Spec.from_dict(example())
    assert spec.material is BUILTIN_MATERIALS["steel-s235"]
    assert spec.fixtures[0].axes == ("x", "y", "z")
    force, pressure = spec.loads
    assert isinstance(force, ForceLoad) and force.force_n == (0, 0, -20)
    assert isinstance(pressure, PressureLoad) and pressure.pressure_mpa == 2


def test_from_file_reads_json_and_toml(tmp_path):
    (tmp_path / "spec.json").write_text(json.dumps(example()))
    (tmp_path / "spec.toml").write_text(
        """
        material = "steel-s235"
        [[fixtures]]
        faces = { at = "xmin" }
        [[loads]]
        type = "force"
        faces = { at = "xmax" }
        force_n = [0, 0, -20]
        [[loads]]
        type = "pressure"
        faces = { kind = "cylinder", radius_mm = 5 }
        pressure_mpa = 2
        [requirements]
        min_safety_factor = 2
        """
    )
    expected = Spec.from_dict(example())
    assert Spec.from_file(tmp_path / "spec.json") == expected
    assert Spec.from_file(tmp_path / "spec.toml") == expected


@pytest.mark.parametrize(("name", "text"), [("a.toml", "x ="), ("a.json", "{"), ("a.py", "print(1)")])
def test_from_file_rejects_what_it_cannot_parse(tmp_path, name, text):
    (tmp_path / name).write_text(text)
    with pytest.raises(SpecError):
        Spec.from_file(tmp_path / name)


@pytest.mark.parametrize(
    "name", ["unobtainium", "steel", "Steel-S235", "steel-s235 ", "", None, 5, ["steel-s235"]]
)
def test_unknown_material_is_an_error(name):
    with pytest.raises(UnknownMaterialError, match="Built-in materials"):
        get_material(name)
    with pytest.raises(UnknownMaterialError):
        Spec.from_dict({**example(), "material": name})


def test_custom_material():
    custom = {
        "name": "my alloy",
        "youngs_modulus_mpa": 70000,
        "poissons_ratio": 0.3,
        "density_kg_m3": 2700,
        "yield_strength_mpa": 150,
    }
    assert Spec.from_dict({**example(), "material": custom}).material.yield_strength_mpa == 150
    for key in custom:
        incomplete = {k: v for k, v in custom.items() if k != key}
        with pytest.raises(SpecError, match=key):
            Spec.from_dict({**example(), "material": incomplete})
    with pytest.raises(SpecError, match="poissons_ratio"):
        Spec.from_dict({**example(), "material": {**custom, "poissons_ratio": 0.5}})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"colour": "red"}, "unknown key"),
        ({"fixtures": []}, "at least one fixture"),
        ({"loads": []}, "at least one load"),
        ({"fixtures": [{"faces": {"at": "left"}}]}, r"fixtures\[0\].faces: at must be one of"),
        ({"fixtures": [{"faces": {}}]}, "at least one of"),
        ({"fixtures": [{"faces": {"count": 1}}]}, "at least one of"),
        ({"fixtures": [{"faces": {"at": "xmin"}, "axes": ["x", "x"]}]}, "distinct"),
        ({"fixtures": [{"faces": {"at": "xmin"}, "axes": []}]}, "non-empty"),
        ({"loads": [{"type": "torque", "faces": {"at": "xmax"}}]}, "type must be one of"),
        ({"loads": [{"type": "force", "faces": {"at": "xmax"}, "force_n": [0, 0, 0]}]}, "zero vector"),
        ({"loads": [{"type": "force", "faces": {"at": "xmax"}, "force_n": [0, 1]}]}, "three numbers"),
        ({"loads": [{"type": "force", "faces": {"at": "xmax"}, "force_n": [0, 1, "2"]}]}, "must be a number"),
        ({"loads": [{"type": "pressure", "faces": {"at": "xmax"}, "pressure_mpa": float("nan")}]}, "finite"),
        ({"loads": [{"type": "pressure", "faces": {"at": "xmax"}, "pressure": 1}]}, "unknown key"),
        ({"requirements": {}}, "at least one requirement"),
        ({"requirements": {"min_safety_factor": 0.5}}, "at least 1"),
        ({"requirements": {"max_displacement_mm": -1}}, "greater than zero"),
        ({"requirements": {"max_displacement_mm": True}}, "must be a number"),
    ],
)
def test_bad_specs_are_errors_that_say_what_is_wrong(change, message):
    with pytest.raises(SpecError, match=message):
        Spec.from_dict({**example(), **change})


def test_a_frequency_requirement_needs_no_load():
    spec = Spec.from_dict({**example(), "loads": [], "requirements": {"min_frequency_hz": 100}})
    assert spec.requirements == Requirements(min_frequency_hz=100)


def test_selector_values_are_checked():
    with pytest.raises(SpecError, match="kind"):
        FaceSelector(kind="flat")
    with pytest.raises(SpecError, match="normal"):
        FaceSelector(normal=(0, 0, 0))


@pytest.mark.parametrize(
    "bad",
    [
        {"max_levels": 2},
        {"refinement_ratio": 1.01},
        {"stress_tolerance": 0.5},
        {"stress_tolerance": 0},
        {"first_size_mm": -1},
        {"max_nodes": 0},
    ],
)
def test_settings_cannot_be_loosened_until_the_check_means_nothing(bad):
    with pytest.raises(SpecError):
        Settings(**bad)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("youngs_modulus_mpa", 210e9, "stiffer than diamond"),  # Pa
        ("youngs_modulus_mpa", 30e6, "stiffer than diamond"),  # psi
        ("youngs_modulus_mpa", 210, "which no metal reaches"),  # GPa
        ("yield_strength_mpa", 235e6, "which no metal reaches"),  # Pa
        ("yield_strength_mpa", 36e3, "which no metal reaches"),  # psi
        ("density_kg_m3", 7.85, "not that of a metal"),  # g/cm3
        ("density_kg_m3", 7.85e-9, "not that of a metal"),  # t/mm3
        ("density_kg_m3", 490, "not that of a metal"),  # lb/ft3
    ],
)
def test_a_material_in_the_wrong_unit_is_an_error(field, value, message):
    """Each of these, taken at face value, makes a part look stronger, stiffer or lighter, or is absurd."""
    with pytest.raises(SpecError, match=message):
        dataclasses.replace(get_material("steel-s235"), **{field: value})
