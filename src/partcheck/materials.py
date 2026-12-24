"""Linear elastic, isotropic materials.

The built-in ones are in ``materials_data``, one file each, with a source for
every value. The list is deliberately short. Yield strengths are the *minimum*
that the named standard specifies, not the higher "typical" figures found on
many datasheets. Elastic constants and densities are representative values,
because product standards do not specify them.
"""

import difflib
import tomllib
from dataclasses import dataclass
from importlib.resources import files

from ._validate import number, positive
from .errors import SpecError, UnknownMaterialError
from .units import DENSITY, PLAIN, PRESSURE, Dimension, quantity

# Wider than any metal: diamond's stiffness, a tenth of the stiffness (the strength of a perfect
# crystal), and from half the weight of water to more than osmium. A value outside these is in the
# wrong unit, and most such slips make a weak part look strong.
_MOST_STIFFNESS_MPA = 1.3e6
_MOST_YIELD_TO_STIFFNESS = 0.1
_DENSITIES_KG_M3 = (500, 25_000)


@dataclass(frozen=True, kw_only=True)
class Material:
    name: str
    youngs_modulus_mpa: float
    poissons_ratio: float
    density_kg_m3: float
    yield_strength_mpa: float
    source: str = "supplied in the spec"

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise SpecError("material name must be a non-empty string")
        for field in ("youngs_modulus_mpa", "density_kg_m3", "yield_strength_mpa"):
            object.__setattr__(self, field, positive(getattr(self, field), f"material {field}"))
        nu = number(self.poissons_ratio, "material poissons_ratio")
        # 0.5 is incompressible: the stiffness matrix is singular there.
        if not 0 <= nu < 0.5:
            raise SpecError(f"material poissons_ratio must be in [0, 0.5), got {nu}")
        object.__setattr__(self, "poissons_ratio", nu)
        self._check_units()

    def _check_units(self) -> None:
        """Refuse values that no metal has, because their unit must be wrong."""
        if self.youngs_modulus_mpa > _MOST_STIFFNESS_MPA:
            raise SpecError(
                f"material youngs_modulus_mpa of {self.youngs_modulus_mpa:g} MPa is stiffer than diamond. "
                "Check its unit: steel is about 210 000 MPa, which is 210 GPa"
            )
        if self.yield_strength_mpa > _MOST_YIELD_TO_STIFFNESS * self.youngs_modulus_mpa:
            raise SpecError(
                f"material yield_strength_mpa of {self.yield_strength_mpa:g} MPa is over a tenth of "
                f"youngs_modulus_mpa, {self.youngs_modulus_mpa:g} MPa, which no metal reaches. Check both "
                "units: structural steel has about 235 MPa and 210 000 MPa"
            )
        low, high = _DENSITIES_KG_M3
        if not low <= self.density_kg_m3 <= high:
            raise SpecError(
                f"material density_kg_m3 of {self.density_kg_m3:g} kg/m3 is not that of a metal. "
                "Check its unit: steel is about 7850 kg/m3, which is 7.85 g/cm3"
            )


def _read(name: str, text: str) -> Material:
    """A material from its data file, where each value has a source of its own."""
    data = tomllib.loads(text)

    def value(key: str, dimension: Dimension) -> float:
        entry = data[key]
        if not entry["source"].strip():
            raise SpecError(f"{name}: {key} has no source")
        return quantity(entry["value"], dimension, f"{name}: {key}")

    return Material(
        name=name,
        youngs_modulus_mpa=value("youngs_modulus", PRESSURE),
        poissons_ratio=value("poissons_ratio", PLAIN),
        density_kg_m3=value("density", DENSITY),
        yield_strength_mpa=value("yield_strength", PRESSURE),
        source=f"{data['yield_strength']['source']}; {data['limits']}",
    )


def _read_all() -> dict[str, Material]:
    folder = files(__package__).joinpath("materials_data")
    found = sorted((file for file in folder.iterdir() if file.name.endswith(".toml")), key=lambda f: f.name)
    names = [file.name.removesuffix(".toml") for file in found]
    return {
        name: _read(name, file.read_text(encoding="utf-8")) for name, file in zip(names, found, strict=True)
    }


# In alphabetical order. Each comes from the file of that name in materials_data.
BUILTIN_MATERIALS: dict[str, Material] = _read_all()


def get_material(name: str) -> Material:
    """Look up a built-in material by its exact name.

    There is no fallback and no fuzzy matching: a wrong modulus or yield
    strength would give a confident, wrong verdict.
    """
    try:
        return BUILTIN_MATERIALS[name]
    except (KeyError, TypeError):
        pass
    known = sorted(BUILTIN_MATERIALS)
    close = difflib.get_close_matches(str(name).lower(), known, n=1)
    hint = f" Did you mean {close[0]!r}?" if close else ""
    raise UnknownMaterialError(
        f"unknown material {name!r}.{hint} Built-in materials: {', '.join(known)}. "
        "For anything else, give the material's properties in the spec."
    )
