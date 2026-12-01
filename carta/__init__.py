"""This package provides a high-level API for scripting the CARTA image viewer."""

import importlib.metadata
import pathlib

from .protocol import Protocol
from .session import Session
from .token import BackendToken, ControllerToken
from .browser import Chrome


def _load_version():
    """Return the installed package version, or fall back to VERSION.txt in a source checkout."""
    try:
        return importlib.metadata.version("carta-python")
    except importlib.metadata.PackageNotFoundError:
        version_file = pathlib.Path(__file__).resolve().parent.parent / "VERSION.txt"
        if version_file.is_file():
            return version_file.read_text(encoding="utf-8").strip()
        return "0.0.0"


__version__ = _load_version()

__all__ = [
    "BackendToken",
    "Chrome",
    "ControllerToken",
    "Protocol",
    "Session",
    "__version__",
]
