"""This package provides a high-level API for scripting the CARTA image viewer."""

import importlib.metadata

from .browser import Chrome
from .color_blending import ColorBlending
from .jobs import Job
from .constants import (
    Auto,
    Colormap,
    ContourDashMode,
    CoordinateSystem,
    FileType,
    JobStatus,
    NumberFormat,
    PaletteColor,
    PanelMode,
    Polarization,
    RegionType,
    Scaling,
    SmoothingMode,
    SpectralSystem,
    SpectralType,
    SpectralUnit,
    VersionMismatchAction,
)
from .fitting import Gaussian
from .image import Image
from .profiles import Line
from .region import Region
from .session import Session
from .token import BackendToken, ControllerToken
from .units import WorldValue, set_strict_units, strict_units
from .util import (
    CartaActionFailed,
    CartaBadID,
    CartaBadIndex,
    CartaBadRequest,
    CartaBadResponse,
    CartaBadSession,
    CartaBadToken,
    CartaBadUrl,
    CartaConnectionError,
    CartaJobCancelled,
    CartaJobFailed,
    CartaJobTimeout,
    CartaLoginFailed,
    CartaMissingResponse,
    CartaRequestFailed,
    CartaScriptingException,
    CartaStoppedByUser,
    CartaTimeout,
    CartaUnsupportedVersion,
    CartaValidationFailed,
)


def agent_guide() -> str:
    """Return the path of the guide for AI agents which comes with the package.

    The guide is a Markdown file which tells an agent how to connect, which calls do common tasks, what is not
    supported and how to fix common errors. The documentation shows the same text.

    Returns
    -------
    string
        The path of ``AGENTS.md`` in the installed package.
    """
    import importlib.resources

    return str(importlib.resources.files("carta") / "AGENTS.md")


def capabilities(search: str | None = None) -> list[dict]:
    """Return a manifest of the public classes, functions, methods, properties, attributes and fields of carta-python, for tools and AI agents.

    Each entry describes one thing which a script can use, with the keys:

    * ``"object"``: the class, such as ``"carta.image.Image"``, or for a function the module, such as ``"carta.auth"``;
    * ``"name"``: the name of the class, function, method, property, attribute or field;
    * ``"kind"``: one of

      * ``"class"``: a public class, such as :obj:`carta.session.Session`. Its ``"parameters"`` are those of its constructor. Many classes should not be created directly; their documentation says how to get them. A class defined in another class, such as ``carta.wcs_overlay.ImageWCSOverlay.ImageTitle``, has its dotted name as the ``"object"`` and the ``"name"``.
      * ``"function"``: a public function of a module, such as :obj:`carta.auth.login`. The package ``carta`` lists the functions which it exports, such as ``carta.set_strict_units``, which is :obj:`carta.units.set_strict_units`.
      * ``"method"``, ``"classmethod"``, ``"staticmethod"`` and ``"property"``: a member of a class.
      * ``"attribute"``: an attribute which each object of the class has, such as the :obj:`carta.raster.Raster` in ``image.raster``. It comes from the ``Attributes`` section of the documentation of the class.
      * ``"field"``: a field of a dataclass or a named tuple, such as the ``path`` of a :obj:`carta.export.ExportResult`. Its summary comes from the ``Attributes`` or ``Parameters`` section of the documentation of the class, or from the docstring after the field;

    * ``"summary"``: the first paragraph of its documentation, as plain text;
    * ``"parameters"`` (for a class, a function or a method): the public parameters, without those whose name starts with ``_``, as a list of dictionaries with ``"name"``, ``"kind"`` (``"positional_or_keyword"``, ``"keyword"``, ``"positional"``, ``"var_positional"`` or ``"var_keyword"``), ``"type"`` (the type annotation, as a string), ``"required"``, and if they apply ``"default"``, ``"description"`` (the values which the parameter accepts, as the documentation gives them) and ``"choices"`` (the permitted values, such as the members of an enum, in the order of the enum);
    * ``"returns"`` (for a function, a method or a property): the return type annotation, as a string;
    * ``"type"`` (for an attribute or a field): the type, as the documentation or the annotation gives it, and ``"default"`` for a field with a default;
    * ``"deprecated"`` (for a deprecated function or method): what to use instead;
    * ``"defined_in"``: the class or module which defines it, or for an attribute the class which documents it. It can be a base class.

    The values are plain JSON values. The documentation publishes the same list as ``capabilities.json``.

    The whole list is long, so give *search* to find something, for example ``capabilities("contour levels")``.

    Parameters
    ----------
    search : string, optional
        Return only the entries which have every one of these words, in upper or lower case, in the object, the name, the summary or the names of the parameters. A word can be a part of a longer word. Entries with a word in their name come first.

    Returns
    -------
    list of dict
        The entries. Without *search* they are in a fixed order: by module, first the functions of the package ``carta``, and then the modules in a fixed order which starts with ``carta.session`` and ``carta.image``; in each module, the functions in the order of the source, and then the classes by name, each followed by the classes defined in it; for each class, the class, its fields, its attributes, and then its methods and properties, first those which the class defines, in the order of the source, and then those which it inherits, base class by base class.
    """
    from ._capabilities import capabilities as build

    return build(search)


try:
    __version__ = importlib.metadata.version("carta-python")
except importlib.metadata.PackageNotFoundError:
    __version__ = "0+unknown"

__all__ = [
    "Auto",
    "BackendToken",
    "CartaActionFailed",
    "CartaBadID",
    "CartaBadIndex",
    "CartaBadRequest",
    "CartaBadResponse",
    "CartaBadSession",
    "CartaBadToken",
    "CartaBadUrl",
    "CartaConnectionError",
    "CartaJobCancelled",
    "CartaJobFailed",
    "CartaJobTimeout",
    "CartaLoginFailed",
    "CartaMissingResponse",
    "CartaRequestFailed",
    "CartaScriptingException",
    "CartaStoppedByUser",
    "CartaTimeout",
    "CartaUnsupportedVersion",
    "CartaValidationFailed",
    "Chrome",
    "ColorBlending",
    "Colormap",
    "ContourDashMode",
    "ControllerToken",
    "CoordinateSystem",
    "FileType",
    "Gaussian",
    "Image",
    "Job",
    "JobStatus",
    "Line",
    "NumberFormat",
    "PaletteColor",
    "PanelMode",
    "Polarization",
    "Region",
    "RegionType",
    "Scaling",
    "Session",
    "SmoothingMode",
    "SpectralSystem",
    "SpectralType",
    "SpectralUnit",
    "VersionMismatchAction",
    "WorldValue",
    "agent_guide",
    "capabilities",
    "set_strict_units",
    "strict_units",
]
