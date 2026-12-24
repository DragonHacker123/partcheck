"""Exceptions raised by partcheck.

An exception means the check could not be carried out. It is never a verdict:
a part whose result is uncertain gets ``Verdict.INCONCLUSIVE`` instead.
"""


class PartcheckError(Exception):
    """Base class for every error partcheck raises on purpose."""


class SpecError(PartcheckError, ValueError):
    """The spec is malformed or does not describe a solvable problem."""


class UnknownMaterialError(SpecError):
    """A material name is not in the built-in table."""


class SelectionError(SpecError):
    """A face selector matched nothing, or not what the spec said it should."""


class GeometryError(PartcheckError):
    """The STEP file cannot be read as exactly one valid solid."""


class ToolNotFoundError(PartcheckError):
    """Gmsh or CalculiX could not be found."""


class MeshError(PartcheckError):
    """Gmsh failed, or produced a mesh that does not match the part."""


class CoarseMeshError(MeshError):
    """The elements are too large to follow a curved surface. Smaller ones may do."""


class SolverError(PartcheckError):
    """CalculiX failed, or produced output that cannot be trusted."""
