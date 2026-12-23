"""Linear elastic, isotropic materials.

The built-in table is deliberately short. Yield strengths are the *minimum*
values the named standard specifies, not the higher "typical" figures found on
many datasheets. Elastic constants and densities are representative handbook
values, because product standards do not specify them.
"""

import difflib
from dataclasses import dataclass

from ._validate import number, positive
from .errors import SpecError, UnknownMaterialError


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


BUILTIN_MATERIALS: dict[str, Material] = {
    material.name: material
    for material in (
        Material(
            name="steel-s235",
            youngs_modulus_mpa=210_000,
            poissons_ratio=0.30,
            density_kg_m3=7850,
            yield_strength_mpa=235,
            source="EN 10025-2 minimum yield for thickness up to 16 mm; EN 1993-1-1 constants",
        ),
        Material(
            name="steel-s355",
            youngs_modulus_mpa=210_000,
            poissons_ratio=0.30,
            density_kg_m3=7850,
            yield_strength_mpa=355,
            source="EN 10025-2 minimum yield for thickness up to 16 mm; EN 1993-1-1 constants",
        ),
        Material(
            name="stainless-304",
            youngs_modulus_mpa=193_000,
            poissons_ratio=0.29,
            density_kg_m3=7900,
            yield_strength_mpa=205,
            source="ASTM A240 minimum yield, annealed; handbook constants",
        ),
        Material(
            name="aluminium-6061-t6",
            youngs_modulus_mpa=68_900,
            poissons_ratio=0.33,
            density_kg_m3=2700,
            yield_strength_mpa=240,
            source="ASTM B209M minimum yield; handbook constants",
        ),
        Material(
            name="titanium-ti6al4v",
            youngs_modulus_mpa=113_800,
            poissons_ratio=0.342,
            density_kg_m3=4430,
            yield_strength_mpa=828,
            source="ASTM B265 Grade 5 annealed minimum yield; handbook constants",
        ),
    )
}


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
