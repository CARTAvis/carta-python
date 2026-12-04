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
    "set_strict_units",
    "strict_units",
]
