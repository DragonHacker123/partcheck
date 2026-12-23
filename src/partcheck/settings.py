"""How finely to mesh, and when to stop. Kept apart from the runner so it loads fast."""

from dataclasses import dataclass

from ._validate import positive
from .errors import SpecError

# This many meshes in a row must agree. With only two, a stress that is still
# growing can look settled by luck, because meshes differ in detail.
MIN_LEVELS = 3


@dataclass(frozen=True, kw_only=True)
class Settings:
    """How hard to try, and how settled is settled.

    The tolerances are the largest relative change allowed between meshes. With
    a refinement ratio of 1.5, the peak stress at a sharp right-angled internal
    corner grows by about 20% per mesh, and at a clamped edge by about 12%, so
    a 5% tolerance tells both apart from a stress that is settling.
    """

    first_size_mm: float | None = None
    refinement_ratio: float = 1.5
    max_levels: int = 6
    max_nodes: int = 100_000
    stress_tolerance: float = 0.05
    displacement_tolerance: float = 0.02
    frequency_tolerance: float = 0.01
    timeout_s: float = 1800.0

    def __post_init__(self) -> None:
        if self.first_size_mm is not None:
            positive(self.first_size_mm, "first_size_mm")
        positive(self.timeout_s, "timeout_s")
        # Meshes that are nearly the same would agree without having converged.
        if not 1.3 <= positive(self.refinement_ratio, "refinement_ratio") <= 3:
            raise SpecError(f"refinement_ratio must be from 1.3 to 3, got {self.refinement_ratio}")
        if type(self.max_levels) is not int or self.max_levels < MIN_LEVELS:
            raise SpecError(f"max_levels must be a whole number of at least {MIN_LEVELS}")
        if type(self.max_nodes) is not int or self.max_nodes < 1:
            raise SpecError("max_nodes must be a whole number of at least 1")
        for name in ("stress_tolerance", "displacement_tolerance", "frequency_tolerance"):
            if positive(getattr(self, name), name) > 0.1:
                raise SpecError(f"{name} must not be above 0.1 (10%)")
