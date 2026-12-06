"""Scale bars drawn with a line annotation and a text annotation.

The frontend has no scale bar of its own. :obj:`carta.image.Image.add_scale_bar` draws one with two annotations which have the same name, ``"Scale bar N"``, and :obj:`carta.image.Image.scale_bars` finds them again by that name.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

import math
import re

from .constants import RegionType, SpatialAxis, TextPosition
from .region import Region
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
from .util import CartaBadID, CartaValidationFailed
from .validation import Parameter

if TYPE_CHECKING:
    from .image import Image
    from .region import LineRegion, TextAnnotation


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

DEFAULT_FONT_SIZE = 20
"""The font size of a new text annotation in the frontend."""

_NAME = re.compile(r"^Scale bar (\d+)$")
_MARGIN = 0.05
"""The margin between a scale bar and the edge of the visible image, as a fraction of its size."""
_GAP = 0.3
"""The gap between the label and the line, as a fraction of the font size."""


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

_LABEL_UNITS = {DegreesSize: "°", ArcminSize: "'", ArcsecSize: '"', MilliarcsecSize: " mas", MicroarcsecSize: " µas"}
"""The unit symbols of the default labels of angles."""


def _length_arcsec(length, distance):
    """The length of a scale bar in arcseconds, and its default label."""
    size = _angle_size(length)
    if size is not None:
        if distance is not None:
            raise CartaValidationFailed("A distance is only used with a physical length, such as '100 au'.")
        arcsec = size.arcsec
        label = f"{_fixed_point(size.value)}{_LABEL_UNITS[type(size)]}" if type(size) in _LABEL_UNITS else str(size)
    elif _is_length(length):
        if distance is None:
            raise CartaValidationFailed(f"A physical length such as {length!r} needs a distance, such as '140 pc'.")
        try:
            au = LENGTH.value_in_unit(length)
            parsec = DISTANCE.value_in_unit(distance)
        except ValueError as e:
            raise CartaValidationFailed(str(e)) from e
        if not parsec > 0:
            raise CartaValidationFailed(f"The distance must be a positive value, not {distance!r}.")
        # One au at one parsec subtends one arcsecond.
        arcsec = au / parsec
        if isinstance(length, str):
            number, unit = LENGTH._regex.match(length).groups()
            label = f"{number} {unit}"
        else:
            label = f"{_fixed_point(length.value)} {length.unit.to_string()}"
    else:
        raise CartaValidationFailed(f"{length!r} is not {ScaleBarLength().description}.")
    if not (math.isfinite(arcsec) and arcsec > 0):
        raise CartaValidationFailed(f"The length of a scale bar must be a positive finite value, not {length!r}.")
    return arcsec, label


def _geometry_image(image):
    """The image whose pixel grid the regions of *image* use.

    A spatially matched image shares the regions of the spatial reference, in the coordinates of the spatial reference.
    """
    if image.spatial_matching and not image.is_spatial_reference:
        reference = image.session.spatial_reference
        if reference is not None:
            return reference
    return image


def _region_entries(image):
    """The ID, type and name of every region of the image."""
    return image._region_entries()


def _pixels(image, arcsec):
    """An angular length in arcseconds as a number of pixels along the X axis of the image, or ``None``."""
    pixels = image.from_angular_size(f"{_fixed_point(arcsec)}arcsec", SpatialAxis.X)
    return pixels if pixels is not None and math.isfinite(pixels) and pixels > 0 else None


def _numbers(entries):
    """The scale bar numbers of the complete scale bars, and all numbers in use, from region entries."""
    found = {}
    for entry in entries:
        m = _NAME.match(entry["name"] or "")
        if m:
            found.setdefault(int(m.group(1)), []).append(entry["regionType"])
    complete = [
        n for n, types in sorted(found.items()) if sorted(types) == sorted([RegionType.ANNLINE, RegionType.ANNTEXT])
    ]
    return complete, set(found)


def _scale_bars(image):
    """The complete scale bars of an image. See :obj:`carta.image.Image.scale_bars`."""
    complete, _ = _numbers(_region_entries(image))
    return [ScaleBar(image, n) for n in complete]


def _add_scale_bar(image, length, corner, label, distance, color, line_width, font_size):
    """Add a scale bar to an image. See :obj:`carta.image.Image.add_scale_bar`."""
    arcsec, default_label = _length_arcsec(length, distance)
    label = default_label if label is None else label
    font_size = DEFAULT_FONT_SIZE if font_size is None else font_size

    geometry = _geometry_image(image)
    state = geometry._scale_bar_geometry()
    if not state["isValidWcs"]:
        raise CartaValidationFailed("A scale bar needs an image with valid WCS information.")
    if state["isPVImage"] or state["isSwappedZ"] or state["isUVImage"]:
        raise CartaValidationFailed(
            "A scale bar needs two spatial axes, so it is not available for PV, UV or swapped-axis images."
        )
    zoom = state["zoomLevel"]
    if not zoom or zoom <= 0:
        raise CartaValidationFailed(
            "The image has not been drawn yet, so there is no view in which to place a scale bar."
        )

    pixels = _pixels(geometry, arcsec)
    if pixels is None:
        raise CartaValidationFailed(
            "The frontend could not convert the length to pixels, because the image has no pixel scale in arcseconds."
        )

    # The part of the view which shows the image.
    bounds = state["requiredFrameView"]
    width = state["frameInfo.fileInfoExtended.width"]
    height = state["frameInfo.fileInfoExtended.height"]
    x_min, x_max = max(bounds["xMin"], -0.5), min(bounds["xMax"], width - 0.5)
    y_min, y_max = max(bounds["yMin"], -0.5), min(bounds["yMax"], height - 0.5)
    if x_max <= x_min or y_max <= y_min:
        raise CartaValidationFailed(
            "The view does not show the image, so there is no place for a scale bar. Set the view first."
        )
    margin_x = _MARGIN * (x_max - x_min)
    margin_y = _MARGIN * (y_max - y_min)
    if pixels > x_max - x_min - 2 * margin_x:
        raise CartaValidationFailed(
            f"A scale bar of {label} is {pixels:.1f} pixels long, which does not fit in the visible part of the image ({x_max - x_min:.1f} pixels wide). Zoom out or give a shorter length."
        )

    # The label is above the line, at a fixed size on the screen. The zoom level is in device pixels per image pixel.
    ratio = image.session.device_pixel_ratio
    lines = label.split("\n")
    label_height = (len(lines) + _GAP) * font_size * ratio / zoom
    if label_height > y_max - y_min - 2 * margin_y:
        raise CartaValidationFailed(
            f"The label of the scale bar ({label_height:.1f} pixels high at the current zoom) does not fit in the visible part of the image ({y_max - y_min:.1f} pixels high). Zoom out or give a smaller font size."
        )
    x_start = x_min + margin_x if corner.endswith("left") else x_max - margin_x - pixels
    y = y_min + margin_y if corner.startswith("bottom") else y_max - margin_y - label_height
    start, end = (x_start, y), (x_start + pixels, y)

    _, used = _numbers(_region_entries(image))
    number = max(used, default=0) + 1
    name = f"Scale bar {number}"

    regions = image.regions
    try:
        line = regions.add_line(start, end, annotation=True, name=name)
        if color is not None:
            line.set_color(color)
        if line_width is not None:
            line.set_line_style(line_width=line_width)
        # The text box has a fixed size in device pixels, and the frontend scales its width by the aspect ratio
        # of the pixels. Centred on the line with the text at the top, the label stays above the line at every zoom.
        box = (
            max(max(len(part) for part in lines), 1) * font_size * ratio / (state["aspectRatio"] or 1),
            2 * (len(lines) + _GAP) * font_size * ratio,
        )
        text = regions.add_text(((start[0] + end[0]) / 2, y), box, label, name=name)
        text.set_text_position(TextPosition.TOP)
        text.set_font(font_size=font_size)
        if color is not None:
            text.set_color(color)
    except Exception:
        # Delete whatever was created, found by its name, without hiding the error.
        try:
            ScaleBar(image, number).delete()
        except Exception:
            pass
        raise
    return ScaleBar(image, number)


class ScaleBar:
    """A scale bar: a horizontal line annotation with a text annotation above it.

    This object is returned by :obj:`carta.image.Image.add_scale_bar` and :obj:`carta.image.Image.scale_bars`, and should not be created directly. It finds its two annotations by their name, ``"Scale bar N"``, each time it is used, so it keeps working when the frontend gives the annotations new IDs, as it does when an image is spatially matched.

    The annotations are fixed in image coordinates, so the bar moves with the image when the view is panned or zoomed, while the label keeps its size on the screen. Change their style with the methods of :obj:`carta.scale_bar.ScaleBar.line` and :obj:`carta.scale_bar.ScaleBar.text`.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image.
    number : integer
        The number N in the name of the annotations.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image.
    number : integer
        The number N in the name of the annotations. It is a label, not a region ID.
    """

    def __init__(self, image: Image, number: int) -> None:
        self.image = image
        self.number = number

    def __repr__(self):
        """A representation with the image ID and the number."""
        return f"ScaleBar(image_id={self.image.image_id}, number={self.number})"

    def __eq__(self, other):
        """Scale bars are equal if they have the same session, image and number."""
        if not isinstance(other, ScaleBar):
            return NotImplemented
        return (self.image.session, self.image.image_id, self.number) == (
            other.image.session,
            other.image.image_id,
            other.number,
        )

    def __hash__(self):
        """A hash of the image ID and the number."""
        return hash((self.image.image_id, self.number))

    @property
    def name(self) -> str:
        """The name of the two annotations.

        Returns
        -------
        string
            The name, ``"Scale bar N"``.
        """
        return f"Scale bar {self.number}"

    def _regions(self):
        """The line and the text annotation, or ``None`` for one which no longer exists."""
        regions = {RegionType.ANNLINE: None, RegionType.ANNTEXT: None}
        for entry in _region_entries(self.image):
            if entry["name"] == self.name and entry["regionType"] in regions:
                regions[entry["regionType"]] = Region.existing(
                    entry["regionType"], self.image.regions, entry["regionId"]
                )
        return regions[RegionType.ANNLINE], regions[RegionType.ANNTEXT]

    def _region(self, index, kind):
        region = self._regions()[index]
        if region is None:
            raise CartaBadID(
                f"{self.name} has no {kind} annotation any more; it was deleted or renamed. Call image.scale_bars() for the current scale bars."
            )
        return region

    @property
    def line(self) -> LineRegion:
        """The line annotation.

        Returns
        -------
        :obj:`carta.region.LineRegion`
            The line.

        Raises
        ------
        CartaBadID
            If the line was deleted or renamed.
        """
        return self._region(0, "line")

    @property
    def text(self) -> TextAnnotation:
        """The text annotation with the label.

        Returns
        -------
        :obj:`carta.region.TextAnnotation`
            The label.

        Raises
        ------
        CartaBadID
            If the text annotation was deleted or renamed.
        """
        return self._region(1, "text")

    @property
    def label(self) -> str:
        """The label.

        A physical length such as ``"100 au"`` is only kept in the label; :obj:`carta.scale_bar.ScaleBar.length` is the angle.

        Returns
        -------
        string
            The label.

        Raises
        ------
        CartaBadID
            If the text annotation was deleted or renamed.
        """
        return self.text.text

    @property
    def endpoints(self) -> list[tuple[float, float]]:
        """The ends of the line, in image coordinates.

        For a spatially matched image, these are coordinates of the spatial reference, which holds the annotations.

        Returns
        -------
        list of two tuples of two floats
            The left and right ends.

        Raises
        ------
        CartaBadID
            If the line annotation was deleted or renamed.
        """
        return self.line.endpoints

    @property
    def length(self) -> str:
        """The length of the line, as an angular size.

        This uses the pixel scale of the image at its reference pixel, as the bar was drawn with it. It is rounded to six significant digits, which hides the rounding errors of moving the annotations between images when they are spatially matched or unmatched.

        Returns
        -------
        string
            The length, such as ``'1"'``.

        Raises
        ------
        CartaBadID
            If the line annotation was deleted or renamed.
        """
        (x0, y0), (x1, y1) = self.endpoints
        pixels_per_arcsec = _pixels(_geometry_image(self.image), 1)
        if pixels_per_arcsec is None:
            raise CartaValidationFailed(
                "The image has no pixel scale in arcseconds, so the length cannot be given as an angle."
            )
        arcsec = math.hypot(x1 - x0, y1 - y0) / pixels_per_arcsec
        return str(AngularSize.from_arcsec(float(f"{arcsec:.6g}")))

    def delete(self) -> None:
        """Delete the scale bar.

        This deletes whichever of the two annotations still exists.
        """
        for region in self._regions():
            if region is not None:
                region.delete()
