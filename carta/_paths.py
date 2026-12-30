"""Paths of files on the computer of the server, which can be Windows."""

from __future__ import annotations

import posixpath
import re

from .util import CartaValidationFailed

_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def server_path(path: str) -> str:
    r"""The path as the server expects it, which has ``/`` between the names.

    A path which begins with a drive of Windows, such as ``C:\data\a.fits`` or ``C:/data/a.fits``, becomes ``/C:/data/a.fits``. In every other path a backslash stays, because Linux and macOS allow it in names.
    """
    if _DRIVE.match(path):
        return "/" + path.replace("\\", "/")
    if path.startswith("\\\\"):
        raise CartaValidationFailed(
            f"The path {path!r} is on another computer, which is not supported. Give it a drive letter in Windows, and use a path such as 'Z:/data/a.fits'."
        )
    return path


def split_server_path(path: str) -> tuple[str, str]:
    """The folder and the name of a file on the server."""
    return posixpath.split(server_path(path))
