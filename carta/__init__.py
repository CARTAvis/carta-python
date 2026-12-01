"""This package provides a high-level API for scripting the CARTA image viewer."""

import importlib.metadata

from .browser import Chrome
from .constants import VersionMismatchAction
from .session import Session
from .token import BackendToken, ControllerToken
from .util import CartaScriptingException

try:
    __version__ = importlib.metadata.version("carta-python")
except importlib.metadata.PackageNotFoundError:
    __version__ = "0+unknown"

__all__ = [
    "BackendToken",
    "CartaScriptingException",
    "Chrome",
    "ControllerToken",
    "Session",
    "VersionMismatchAction",
]
