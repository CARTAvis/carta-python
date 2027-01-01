"""This module provides helpers for exporting the image view as PNG, SVG and PDF files.

Use :obj:`carta.session.Session.export_png`, :obj:`carta.session.Session.export_svg` or :obj:`carta.session.Session.export_pdf` to export a figure, and :obj:`carta.image.Image.export_channels` to export one figure per channel.
"""

from __future__ import annotations


import os
import struct
import zlib
from dataclasses import dataclass

from .util import CartaValidationFailed

CM_PER_INCH = 2.54
"""The number of centimetres in an inch."""

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class ExportResult:
    """The result of an export.

    Attributes
    ----------
    path : string
        The path of the file which was written, on the computer where Python runs.
    width : integer
        The width of the image, in pixels.
    height : integer
        The height of the image, in pixels.
    device_pixel_ratio : float
        The device pixel ratio of the browser.
    scale : number
        The resolution scale which was used. It can be lower than the requested scale if the frontend lowered it because the canvas would have been too large.
    dpi : number or None
        The resolution written to the file, in dots per inch, if any.
    """

    path: str
    width: int
    height: int
    device_pixel_ratio: float
    scale: float
    dpi: float | None = None

    @property
    def size_cm(self) -> tuple[float, float] | None:
        """The physical size of the image in centimetres, if a resolution was written.

        Returns
        -------
        tuple of two floats or None
            The width and height in centimetres, or ``None`` if no resolution was written.
        """
        if not self.dpi:
            return None
        return (self.width / self.dpi * CM_PER_INCH, self.height / self.dpi * CM_PER_INCH)


def pixels_from_cm(length_cm: float, dpi: float) -> int:
    """Convert a physical length to a number of pixels at the given resolution.

    For example, a figure 8.5 cm wide at 300 dpi is 1004 pixels wide.

    Parameters
    ----------
    length_cm : number
        The length in centimetres.
    dpi : number
        The resolution in dots per inch.

    Returns
    -------
    integer
        The number of pixels, rounded to the nearest integer.
    """
    return round(length_cm / CM_PER_INCH * dpi)


_CHUNK_LENGTHS = {b"IHDR": 13, b"pHYs": 9}
"""The lengths of the chunks whose payloads are read."""


def _chunks(data):
    """Split PNG data into (type, payload) chunks, after checking the signature."""
    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError("The data is not a PNG image.")
    position = len(_PNG_SIGNATURE)
    chunks = []
    while True:
        if position + 12 > len(data):
            raise ValueError("The PNG image is truncated.")
        (length,) = struct.unpack(">I", data[position : position + 4])
        chunk_type = data[position + 4 : position + 8]
        end = position + 8 + length
        if end + 4 > len(data):
            raise ValueError("The PNG image is truncated.")
        payload = data[position + 8 : end]
        (crc,) = struct.unpack(">I", data[end : end + 4])
        if crc != zlib.crc32(chunk_type + payload) & 0xFFFFFFFF:
            raise ValueError(f"The PNG image is damaged: the {chunk_type!r} chunk has a wrong checksum.")
        expected = _CHUNK_LENGTHS.get(chunk_type)
        if expected is not None and length != expected:
            raise ValueError(
                f"The PNG image is damaged: the {chunk_type!r} chunk has {length} bytes instead of {expected}."
            )
        chunks.append((chunk_type, payload))
        position = end + 4
        if chunk_type == b"IEND":
            return chunks


def _chunk(chunk_type, payload):
    """Encode one PNG chunk with its length and CRC."""
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)


def png_size(data: bytes) -> tuple[int, int]:
    """The size of a PNG image.

    Parameters
    ----------
    data : bytes
        The PNG data.

    Returns
    -------
    integer
        The width in pixels.
    integer
        The height in pixels.

    Raises
    ------
    ValueError
        If the data is not a PNG image.
    """
    chunks = _chunks(data)
    if not chunks or chunks[0][0] != b"IHDR":
        raise ValueError("The PNG image has no header.")
    width, height = struct.unpack(">II", chunks[0][1][:8])
    return width, height


def png_with_dpi(data: bytes, dpi: float) -> bytes:
    """Write a resolution into PNG data, so that other programs show the image at the intended physical size.

    Any resolution already in the data is replaced.

    Parameters
    ----------
    data : bytes
        The PNG data.
    dpi : number
        The resolution in dots per inch.

    Returns
    -------
    bytes
        The PNG data with a ``pHYs`` chunk.

    Raises
    ------
    ValueError
        If the data is not a PNG image.
    """
    pixels_per_metre = round(dpi / CM_PER_INCH * 100)
    physical = _chunk(b"pHYs", struct.pack(">IIB", pixels_per_metre, pixels_per_metre, 1))
    output = [_PNG_SIGNATURE]
    for chunk_type, payload in _chunks(data):
        if chunk_type == b"pHYs":
            continue
        output.append(_chunk(chunk_type, payload))
        if chunk_type == b"IHDR":
            output.append(physical)
    return b"".join(output)


def png_dpi(data: bytes) -> float | None:
    """The resolution written in PNG data, if any.

    Parameters
    ----------
    data : bytes
        The PNG data.

    Returns
    -------
    float or None
        The horizontal resolution in dots per inch, or ``None`` if the data has no resolution in metres.

    Raises
    ------
    ValueError
        If the data is not a PNG image.
    """
    for chunk_type, payload in _chunks(data):
        if chunk_type == b"pHYs":
            x, _, unit = struct.unpack(">IIB", payload)
            if unit == 1:
                return x * CM_PER_INCH / 100
    return None


def _check_output_file(path, overwrite, parameter="path"):
    """Raise :obj:`carta.util.CartaValidationFailed` if an output file cannot be written, or if it exists and *overwrite* is not set."""
    _check_output_directory(path)
    if not overwrite and os.path.lexists(path):
        raise _file_exists(path, parameter)


def _write_output_file(path, data, overwrite, parameter="path"):
    """Write bytes to a file. Without *overwrite*, a file which was made since :obj:`_check_output_file` is kept too, and this raises the same error."""
    try:
        with open(path, "wb" if overwrite else "xb") as f:
            f.write(data)
    except FileExistsError as e:
        raise _file_exists(path, parameter) from e


def _file_exists(path, parameter):
    return CartaValidationFailed(
        f"The file {path!r} already exists. Use overwrite=True to replace it.",
        parameter=parameter,
        reason="file_exists",
    )


def _check_output_directory(path):
    """Raise :obj:`carta.util.CartaValidationFailed` if an output file cannot be written because its directory does not exist or the path is a directory."""
    if not path:
        raise CartaValidationFailed("The output path is empty.")
    if os.path.isdir(path) or path.endswith(tuple(sep for sep in (os.sep, os.altsep) if sep)):
        raise CartaValidationFailed(
            f"The output path {path!r} is a directory or ends with a path separator. Give the path of a file."
        )
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise CartaValidationFailed(f"The directory {directory!r} does not exist. Create it before exporting.")
