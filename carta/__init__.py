"""This package provides a high-level API for scripting the CARTA image viewer."""

import importlib.metadata

from .browser import Chrome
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
from .session import Session
from .token import BackendToken, ControllerToken
from .units import WorldValue, set_strict_units, strict_units
from .util import (
    CartaActionFailed,
    CartaBadID,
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


def capabilities() -> list[dict]:
    """Return a manifest of the public methods and properties of carta-python, for tools and AI agents.

    Each entry describes one method or property of a public class, such as :obj:`carta.session.Session` or :obj:`carta.image.Image`, with the keys:

    * ``"object"``: the class, such as ``"carta.image.Image"``;
    * ``"name"``: the name of the method or property;
    * ``"kind"``: ``"method"``, ``"property"``, ``"classmethod"`` or ``"staticmethod"``;
    * ``"summary"``: the first paragraph of its documentation;
    * ``"parameters"`` (not for a property): a list of dictionaries with ``"name"``, ``"kind"`` (``"positional_or_keyword"``, ``"keyword"``, ``"positional"``, ``"var_positional"`` or ``"var_keyword"``), ``"type"`` (the type annotation, as a string), ``"required"``, and if they apply ``"default"``, ``"description"`` (the values which the parameter accepts, as the documentation gives them) and ``"choices"`` (the permitted values, such as the members of an enum);
    * ``"returns"``: the return type annotation, as a string;
    * ``"defined_in"``: the class which defines it, which can be a base class.

    The values are plain JSON values. The documentation publishes the same list as ``capabilities.json``.

    Returns
    -------
    list of dict
        The entries, by class and then in the order in which the class defines them.
    """
    from ._capabilities import capabilities as build

    return build()


try:
    __version__ = importlib.metadata.version("carta-python")
except importlib.metadata.PackageNotFoundError:
    __version__ = "0+unknown"

__all__ = [
    "Auto",
    "BackendToken",
    "CartaActionFailed",
    "CartaBadID",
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
    "CartaTimeout",
    "CartaUnsupportedVersion",
    "CartaValidationFailed",
    "Chrome",
    "Colormap",
    "ContourDashMode",
    "ControllerToken",
    "CoordinateSystem",
    "FileType",
    "Job",
    "JobStatus",
    "NumberFormat",
    "PaletteColor",
    "PanelMode",
    "Polarization",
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
