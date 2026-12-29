"""The scale bar of an image.

:obj:`carta.image.Image.add_scale_bar` draws it, and :obj:`carta.image.Image.scale_bar` gives the one which an image has.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

import math

from .units import (
    AngularSize,
    ArcminSize,
    ArcsecSize,
    DegreesSize,
    MicroarcsecSize,
    MilliarcsecSize,
    QuantityKind,
    _fixed_point,
    is_angle_quantity,
    is_quantity,
)
from .util import CartaValidationFailed
from .validation import Parameter

if TYPE_CHECKING:
    from .image import Image


LENGTH = QuantityKind(
    "length",
    "au",
    "au",
    {"au": 1, "AU": 1, "pc": 206264.80624709636, "kpc": 206264806.24709636, "Mpc": 206264806247.09636},
    "100 au",
)
"""Physical lengths for scale bars, in astronomical units."""

DISTANCE = QuantityKind(
    "distance",
    "pc",
    "pc",
    {"pc": 1, "kpc": 1e3, "Mpc": 1e6},
    "140 pc",
)
"""Distances for scale bars, in parsecs."""

CORNERS = ("bottom-left", "bottom-right", "top-left", "top-right")
"""The corners of the view in which a scale bar can be placed."""


class ScaleBarLength(Parameter):
    """The length of a scale bar: an angle, or a physical length which needs a distance.

    An angle is a string with an angular size unit, such as ``"1arcsec"``, or an astropy angle quantity. A physical length is a string with a length unit (au, pc, kpc or Mpc), such as ``"100 au"``, or an astropy length quantity. A plain number is not accepted, because it has no unit.
    """

    def validate(self, value: Any, parent: Any) -> None:
        """Check that the value is an angle or a physical length.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if _is_quantity_which_is_not_finite(value):
            raise ValueError(f"{value!r} is not finite.")
        if _is_angle(value):
            return
        if _is_length(value):
            return
        raise ValueError(f"{value!r} is not {self.description}.")

    @property
    def description(self) -> str:
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "an angle (a string with an angular size unit such as ``'1arcsec'``, or an astropy angle quantity), or a physical length (a string with a unit au, pc, kpc or Mpc such as ``'100 au'``, or an astropy length quantity)"


def _angle_size(value):
    """The angular size of a string or a scalar astropy angle quantity, or ``None`` if it is not one."""
    if isinstance(value, str):
        try:
            return AngularSize.from_string(value)
        except (ValueError, KeyError):
            return None
    if is_angle_quantity(value) and getattr(value, "isscalar", True):
        unit = _QUANTITY_UNITS.get(value.unit.to_string())
        if unit is not None:
            return unit(float(value.value))
        return AngularSize.from_arcsec(float(value.to_value("arcsec")))
    return None


def _is_angle(value):
    return _angle_size(value) is not None


def _is_quantity_which_is_not_finite(value):
    if not is_quantity(value) or not getattr(value, "isscalar", True):
        return False
    try:
        return not math.isfinite(float(value.value))
    except (TypeError, ValueError):
        return False


def _is_length(value):
    if isinstance(value, str):
        try:
            LENGTH.parse_string(value)
        except ValueError:
            return False
        return True
    if is_quantity(value) and getattr(value, "isscalar", True):
        try:
            value.to_value("au")
        except Exception:
            return False
        return True
    return False


_QUANTITY_UNITS = {
    "deg": DegreesSize,
    "arcmin": ArcminSize,
    "arcsec": ArcsecSize,
    "mas": MilliarcsecSize,
    "uas": MicroarcsecSize,
}
"""The angular size classes of astropy angle units, so that a label keeps the unit of the length."""

_ANGLE_UNITS = {DegreesSize: "deg", ArcminSize: "arcmin", ArcsecSize: "arcsec", MilliarcsecSize: "mas"}
"""The units of the frontend for angles. It has no microarcseconds."""


def _split(kind, value, units):
    """The number and the unit of an accepted physical quantity. The unit is one of *units*, and the first of them if the value has another one."""
    if isinstance(value, str):
        kind.parse_string(value)
        number, unit = kind._regex.match(value).groups()
        number, unit = float(number), "au" if unit == "AU" else unit
    elif is_quantity(value):
        unit = "au" if value.unit.to_string() == "AU" else value.unit.to_string()
        unit = unit if unit in units else units[0]
        number = float(value.to_value(unit))
    else:
        number, unit = kind.value_in_unit(value), units[0]
    return number, unit


def _length_settings(length, distance):
    """The settings of the frontend for a length and a distance."""
    settings: dict[str, Any] = {"customLabel": ""}
    size = _angle_size(length)
    if length is None:
        settings.update(lengthMode="auto", unit="arcsec" if distance is None else "au")
    elif size is not None:
        if distance is not None:
            raise CartaValidationFailed("A distance is only used with a physical length, such as '100 au'.")
        if type(size) in _ANGLE_UNITS:
            number, unit = size.value, _ANGLE_UNITS[type(size)]
        else:
            number, unit = size.arcsec * 1000, "mas"
            if isinstance(size, MicroarcsecSize):
                settings["customLabel"] = f"{_fixed_point(size.value)} µas"
        settings.update(lengthMode="fixed", length=number, unit=unit)
    else:
        if distance is None:
            raise CartaValidationFailed(f"A physical length such as {length!r} needs a distance, such as '140 pc'.")
        number, unit = _split(LENGTH, length, ("au", "pc", "kpc", "Mpc"))
        if unit == "Mpc":
            settings["customLabel"] = f"{_fixed_point(number)} Mpc"
            number, unit = number * 1000, "kpc"
        settings.update(lengthMode="fixed", length=number, unit=unit)
    if settings["lengthMode"] == "fixed" and not (math.isfinite(settings["length"]) and settings["length"] > 0):
        raise CartaValidationFailed(f"The length of a scale bar must be a positive finite value, not {length!r}.")
    if distance is not None:
        try:
            number, unit = _split(DISTANCE, distance, ("pc", "kpc", "Mpc"))
        except ValueError as e:
            raise CartaValidationFailed(str(e)) from e
        if not (math.isfinite(number) and number > 0):
            raise CartaValidationFailed(f"The distance must be a positive value, not {distance!r}.")
        settings.update(distance=number, distanceUnit=unit)
    return settings


def _add_scale_bar(image, length, corner, label, distance, color, line_width, font_size):
    """Show the scale bar of an image. See :obj:`carta.image.Image.add_scale_bar`."""
    settings = {"isVisible": True, "isLabelVisible": label != "", **_length_settings(length, distance)}
    options = {
        "corner": corner,
        "customLabel": label or None,
        "color": color,
        "width": line_width,
        "fontSize": font_size,
    }
    settings.update({name: value for name, value in options.items() if value is not None})
    scale_bar = ScaleBar(image)
    before = image._scale_bar_state()["settings"]
    state = image._set_scale_bar(settings)
    if state["hiddenReason"] == "longer_than_panel":
        image._set_scale_bar(before)
        raise CartaValidationFailed(
            f"A scale bar of {length!r} is longer than the view of the image. Zoom out, or give a shorter length."
        )
    return scale_bar


class ScaleBar:
    """The scale bar of an image.

    This object is returned by :obj:`carta.image.Image.add_scale_bar` and :obj:`carta.image.Image.scale_bar`, and should not be created directly. An image has one scale bar. It stays in its corner of the view when the image is panned, and its length on the screen follows the zoom level.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image.
    """

    def __init__(self, image: Image) -> None:
        self.image = image

    def __repr__(self):
        """A representation with the image ID."""
        return f"ScaleBar(image_id={self.image.image_id})"

    @property
    def length(self) -> str | None:
        """The length as it is drawn now, with its unit.

        Returns
        -------
        string or None
            The length, such as ``"1 arcsec"`` or ``"100 au"``, or ``None`` if the scale bar is not drawn, because it was deleted or is longer than the view.
        """
        drawn = self.image._scale_bar_state()["drawn"]
        return None if drawn is None else f"{_fixed_point(drawn['length'])} {drawn['unit']}"

    @property
    def label(self) -> str | None:
        """The label as it is drawn now.

        Returns
        -------
        string or None
            The label, or ``None`` if the scale bar is not drawn, because it was deleted or is longer than the view. It is empty if the scale bar has no label.
        """
        drawn = self.image._scale_bar_state()["drawn"]
        return None if drawn is None else drawn["label"]

    def delete(self) -> None:
        """Remove the scale bar from the image."""
        self.image._set_scale_bar({"isVisible": False})
