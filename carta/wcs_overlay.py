"""This module contains functionality for interacting with the WCS overlay. The classes in this module should not be instantiated directly. When a session object is created, an overlay object is automatically created as a property, and overlay component objects are created as its subproperties."""

from __future__ import annotations

import re
from collections.abc import Collection
from operator import attrgetter
from typing import TYPE_CHECKING, Any

from .util import BasePathMixin, CartaValidationFailed, deprecated
from .constants import (
    CoordinateSystem,
    LabelType,
    BeamType,
    PaletteColor,
    Overlay,
    NumberFormat,
    FontFamily,
    FontStyle,
    ColorbarPosition,
)
from .validation import (
    validate,
    String,
    Number,
    Constant,
    Boolean,
    NoneOr,
    IterableOf,
    all_optional,
    requires_any_argument,
    Union,
    Color,
)

FONT_SIZE_RANGE = (7, 96)
"""The range of the font sizes, in pixels."""

RANGES = {
    "global.tolerance": (0.1, None),
    "title.fontSize": FONT_SIZE_RANGE,
    "grid.width": (0.001, None),
    "grid.gapX": (0.001, None),
    "grid.gapY": (0.001, None),
    "border.width": (0.5, 30),
    "axes.width": (0.001, None),
    "ticks.densityX": (0, None),
    "ticks.densityY": (0, None),
    "ticks.width": (0.001, 30),
    "ticks.length": (0, 100),
    "ticks.majorLength": (0, 100),
    "numbers.fontSize": FONT_SIZE_RANGE,
    "numbers.precision": (0, None),
    "labels.fontSize": FONT_SIZE_RANGE,
    "colorbar.width": (1, 100),
    "colorbar.offset": (0, 100),
    "colorbar.borderWidth": (0.5, 30),
    "colorbar.tickDensity": (0.2, 20),
    "colorbar.tickLen": (0.5, None),
    "colorbar.tickWidth": (0.5, 30),
    "colorbar.numberFontSize": FONT_SIZE_RANGE,
    "colorbar.numberPrecision": (0, 15),
    "colorbar.labelFontSize": FONT_SIZE_RANGE,
}
"""The range of each number, by the name in the frontend. CARTA checks them; ``scripts/check_frontend_values.py`` compares this copy, which is for the documentation."""


def _range(limits):
    """A number with limits which CARTA checks."""
    return Number(*limits, enforced=False)


def _given(**settings):
    """The settings which are not ``None``."""
    return {name: value for name, value in settings.items() if value is not None}


ANY_COLOR = Union(Constant(PaletteColor), Color())
"""A palette colour, which follows the GUI theme, or any HTML colour specification, such as ``"#000000"``."""


def _color(value):
    """A colour read from the frontend: a palette colour, or the HTML colour specification which the frontend stores.

    The GUI's colour picker also stores colours which are not in the palette.
    """
    try:
        return PaletteColor(value)
    except ValueError:
        return value


def _font(font_id):
    """The font family and style of a font index of the frontend's font list.

    The list has four styles of each family, in the order of :obj:`carta.constants.FontStyle`.
    """
    font_family, font_style = divmod(font_id, 4)
    return FontFamily(font_family), FontStyle(font_style)


def _font_id(font_family, font_style):
    """The index in the frontend's font list of a font family and style."""
    return 4 * font_family + font_style


if TYPE_CHECKING:
    from .image import Image
    from .session import Session


class SessionWCSOverlay(BasePathMixin):
    """Utility object for collecting functions related to the global WCS overlay settings for the session. Most functions are additionally grouped in subcomponents, which can be accessed directly by name or looked up in a mapping by `carta.constants.Overlay` enum.

    Parameters
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay object.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay object.
    global\\_ : :obj:`carta.wcs_overlay.Global` object
        The global settings subcomponent. It is also available as ``global_settings``.
    title : :obj:`carta.wcs_overlay.Title` object
        The title settings subcomponent.
    grid : :obj:`carta.wcs_overlay.Grid` object
        The grid settings subcomponent.
    border : :obj:`carta.wcs_overlay.Border` object
        The border settings subcomponent.
    ticks : :obj:`carta.wcs_overlay.Ticks` object
        The ticks settings subcomponent.
    axes : :obj:`carta.wcs_overlay.Axes` object
        The axes settings subcomponent.
    numbers : :obj:`carta.wcs_overlay.Numbers` object
        The numbers settings subcomponent.
    labels : :obj:`carta.wcs_overlay.Labels` object
        The labels settings subcomponent.
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar settings subcomponent.
    beam : :obj:`carta.wcs_overlay.Beam` object
        The beam settings subcomponent.
    """

    def __init__(self, session: Session) -> None:
        self.session = session
        self._base_path = "overlaySettings"

        # The components are assigned one by one, so that editors, type checkers and readers of the source can see them.
        self.global_ = Global(self)
        self.title = Title(self)
        self.grid = Grid(self)
        self.border = Border(self)
        self.ticks = Ticks(self)
        self.axes = Axes(self)
        self.numbers = Numbers(self)
        self.labels = Labels(self)
        self.colorbar = Colorbar(self)
        self.beam = Beam(self)

        self._components = {
            Overlay.GLOBAL: self.global_,
            Overlay.TITLE: self.title,
            Overlay.GRID: self.grid,
            Overlay.BORDER: self.border,
            Overlay.TICKS: self.ticks,
            Overlay.AXES: self.axes,
            Overlay.NUMBERS: self.numbers,
            Overlay.LABELS: self.labels,
            Overlay.COLORBAR: self.colorbar,
            Overlay.BEAM: self.beam,
        }

    @property
    def global_settings(self) -> Global:
        """The global settings subcomponent.

        This is the same object as ``global_``, under a name which is easier to find. (``global`` is a reserved word in Python.)

        Returns
        -------
        :obj:`carta.wcs_overlay.Global`
            The global settings subcomponent.
        """
        return self.global_

    @validate(Constant(Overlay))
    def get(self, component: Overlay) -> OverlayComponent:
        """Access an overlay component subobject by name.

        Parameters
        ----------
        component : {0}
            The component to access.

        Returns
        -------
        A member of :obj:`carta.wcs_overlay.OverlayComponent`
            The overlay component object.
        """
        return self._components[component]

    @validate(Constant(PaletteColor))
    def palette_to_rgb(self, color: PaletteColor) -> str:
        """Convert a palette colour to RGB.

        The RGB value depends on whether the session is using the light theme or the dark theme.

        Parameters
        ----------
        color : {0}
            The colour to convert.

        Returns
        -------
        string
            The RGB value of the palette colour in the session's current theme, as a 6-digit hexadecimal with a leading ``#``.
        """
        color = PaletteColor(color)
        if self.session.get_value("isDarkTheme"):
            return color.rgb_dark
        return color.rgb_light

    @validate(ANY_COLOR)
    def set_publication_style(self, color: PaletteColor | str = PaletteColor.BLACK) -> None:
        """Draw the whole WCS overlay in one color, for figures in publications.

        This sets the global color of the overlay, and turns off the custom colors of the title, grid, border, ticks,
        axes, numbers, labels and colorbar, and of the colorbar's border, ticks, numbers and label, so that they all
        use the global color. The custom colors themselves are kept, so they can be turned on again with the
        ``set_custom_color`` method of each component. Which components are shown, their fonts and their widths do not
        change.

        Export the figure with a background in the opposite color, because exports are transparent by default::

            session.wcs.set_publication_style()
            session.export_png("figure.png", background="white")

        For white overlays on a black background, use ``set_publication_style(PaletteColor.WHITE)`` and
        ``background="black"``.

        The style is kept when more images are opened or generated later, such as moment images.

        Other colors are not changed: the beam of each image (:obj:`carta.wcs_overlay.Beam.set_color`), contours,
        vector overlays, regions and annotations, the labels of the channel map, and the color of pixels without a
        value, which is set in the CARTA preferences.

        Parameters
        ----------
        color : {0}
            The color. The default is the palette's black, which is #111418 in both themes; use ``"#000000"`` for pure
            black.
        """
        sections = ("title", "grid", "border", "ticks", "axes", "numbers", "labels", "colorbar")
        settings: dict[str, dict[str, Any]] = {section: {"hasCustomColor": False} for section in sections}
        settings["colorbar"].update({f"has{part}CustomColor": False for part in ("Border", "Tick", "Number", "Label")})
        self.session.call_action("scripting.setWcsOverlay", {"global": {"color": color}, **settings})

    @deprecated("session.wcs.set_view_area() is deprecated; use session.set_view_size() instead.")
    @validate(Number(), Number())
    def set_view_area(self, width: float, height: float) -> None:
        """Set the dimensions of the view area.

        This method is deprecated and will be removed in 3.0. Use :obj:`carta.session.Session.set_view_size`.

        Parameters
        ----------
        width : {0}
            The new width, in pixels, divided by the device pixel ratio.
        height : {1}
            The new height, in pixels, divided by the device pixel ratio.
        """
        self.session.call_action("setImageViewDimensions", width, height)


class OverlayComponent(BasePathMixin):
    """A single WCS overlay component.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    CLASS = {}
    """Mapping of :obj:`carta.constants.Overlay` enums to component classes. This mapping is used to select the appropriate subclass when an overlay component object is constructed in the wrapper."""

    def __init_subclass__(cls, **kwargs):
        """Automatically register subclasses in mapping from overlay component enums to classes."""
        super().__init_subclass__(**kwargs)

        OverlayComponent.CLASS[cls.COMPONENT] = cls

    def __init__(self, overlay: SessionWCSOverlay) -> None:
        self._base_path = f"overlaySettings.{self.COMPONENT}"
        self.session = overlay.session

    def _set(self, **settings: Any) -> None:
        """Change settings of this component in one call. CARTA refuses all of them if one is not valid."""
        self.session.call_action("scripting.setWcsOverlay", {self.COMPONENT: settings})


class HasColor:
    """Components which inherit this class have a palette color setting."""

    @property
    def color(self) -> PaletteColor | str:
        """The color of this component.

        Returns
        -------
        a member of :obj:`carta.constants.color.PaletteColor`, or string
            The palette color, or another color as an HTML color specification.
        """
        return _color(self.get_value("color"))

    @validate(ANY_COLOR)
    def set_color(self, color: PaletteColor | str) -> None:
        """Set the color of this component.

        Parameters
        ----------
        color : {0}
            The color. A palette color changes with the GUI theme, apart from black and white.
        """
        self._set(color=color)


class HasCustomColor(HasColor):
    """Components which inherit this class have a palette color setting and a custom color flag."""

    @property
    def custom_color(self) -> bool:
        """Whether a custom color is applied to this component.

        Returns
        -------
        boolean
            Whether a custom color is applied.
        """
        return self.get_value("hasCustomColor")

    @validate(ANY_COLOR)
    def set_color(self, color: PaletteColor | str) -> None:
        """Set the color of this component.

        This automatically enables the use of a custom color.

        Parameters
        ----------
        color : {0}
            The color. A palette color changes with the GUI theme, apart from black and white.
        """
        self._set(color=color, hasCustomColor=True)

    @validate(Boolean())
    def set_custom_color(self, state: bool) -> None:
        """Set whether a custom color should be applied to this component.

        Parameters
        ----------
        state : {0}
            Whether a custom color should be applied to this component. By default the global color is applied.
        """
        self._set(hasCustomColor=state)


class HasCustomText:
    """Components which inherit this class have a custom text flag. Different components have different text properties, which are set separately."""

    @property
    def custom_text(self) -> bool:
        """Whether custom text is applied to this component.

        Returns
        -------
        boolean
            Whether custom text is applied.
        """
        return self.get_value("hasCustomText")

    @validate(Boolean())
    def set_custom_text(self, state: bool) -> None:
        """Set whether custom text should be applied to this component.

        Parameters
        ----------
        state : {0}
            Whether custom text should be applied to this component. By default the text is generated automatically.
        """
        self._set(hasCustomText=state)


class HasFont:
    """Components which inherit this class have a font setting."""

    @property
    def font(self) -> tuple[FontFamily, FontStyle]:
        """The font of this component.

        Returns
        -------
        member of :obj:`carta.constants.FontFamily`
            The font family.
        member of :obj:`carta.constants.FontStyle`
            The font style.
        """
        return _font(self.get_value("font"))

    @property
    def font_size(self) -> float:
        """The font size of this component.

        Returns
        -------
        number
            The font size, in pixels.
        """
        return self.get_value("fontSize")

    @validate(*all_optional(Constant(FontFamily), Constant(FontStyle)))
    def set_font(self, font_family: FontFamily | None, font_style: FontStyle | None) -> None:
        """Set the font of this component.

        Parameters
        ----------
        font_family : {0}
            The font family.
        font_style : {1}
            The font style.
        """
        if font_family is None or font_style is None:
            current_family, current_style = self.font
        if font_family is None:
            font_family = current_family
        if font_style is None:
            font_style = current_style
        self._set(font=_font_id(font_family, font_style))

    @validate(_range(FONT_SIZE_RANGE))
    def set_font_size(self, font_size: float) -> None:
        """Set the font size of this component.

        Parameters
        ----------
        font_size : {0}
            The font size, in pixels.
        """
        self._set(fontSize=font_size)


class HasVisibility:
    """Components which inherit this class have a visibility setting, including ``show`` and ``hide`` aliases."""

    @property
    def visible(self) -> bool:
        """The visibility of this component.

        Returns
        -------
        boolean
            Whether this component is visible.
        """
        return self.get_value("isVisible")

    @validate(Boolean())
    def set_visible(self, state: bool) -> None:
        """Set the visibility of this component.

        Parameters
        ----------
        visible : {0}
            Whether this component should be visible.
        """
        self._set(isVisible=state)

    def show(self) -> None:
        """Show this component."""
        self.set_visible(True)

    def hide(self) -> None:
        """Hide this component."""
        self.set_visible(False)


class HasWidth:
    """Components which inherit this class have a width setting."""

    @property
    def width(self) -> float:
        """The width of this component.

        Returns
        -------
        number
            The width.
        """
        return self.get_value("width")

    @validate(Number())
    def set_width(self, width: float) -> None:
        """Set the width of this component.

        Parameters
        ----------
        width : {0}
            The width, in pixels: at least 0.001 for the grid and the axes, from 0.001 to 30 for the ticks, from 0.5 to 30 for the border and for the border and the ticks of the colorbar, and from 1 to 100 for the colorbar.
        """
        self._set(width=width)


class HasRotation:
    """Components which inherit this class have a rotation setting."""

    @property
    def rotation(self) -> float:
        """The rotation of this component.

        Returns
        -------
        number
            The rotation in degrees.
        """
        return self.get_value("rotation")

    @validate(Number(min=-90, max=90, step=90, enforced=False))
    def set_rotation(self, rotation: float) -> None:
        """Set the rotation of this component.

        Parameters
        ----------
        rotation : {0}
            The rotation in degrees. The label of the colorbar cannot be 0.
        """
        self._set(rotation=rotation)


class HasCustomPrecision:
    """Components which inherit this class have a precision setting and a custom precision flag."""

    @property
    def precision(self) -> int:
        """The precision of this component.

        Returns
        -------
        number
            The precision.
        """
        return self.get_value("precision")

    @property
    def custom_precision(self) -> bool:
        """Whether a custom precision is applied to this component.

        Returns
        -------
        boolean
            Whether a custom precision is applied.
        """
        return self.get_value("hasCustomPrecision")

    @validate(Number(min=0, step=1, enforced=False))
    def set_precision(self, precision: int) -> None:
        """Set the precision of this component.

        This also automatically enables the custom precision.

        Parameters
        ----------
        precision : {0}
            The precision. The largest precision of the colorbar numbers is 15.
        """
        self._set(precision=precision, hasCustomPrecision=True)

    @validate(Boolean())
    def set_custom_precision(self, state: bool) -> None:
        """Set whether a custom precision should be applied to this component.

        Parameters
        ----------
        state : boolean
            Whether a custom precision should be applied.
        """
        self._set(hasCustomPrecision=state)


class ImageWCSConnector:
    """This is a helper mixin with functions which let a session WCS component delegate calls to image WCS components."""

    ANY_IDS = NoneOr(IterableOf(Number.ID, unordered=True))

    def _get_image_wcs_properties(self, image_ids, property_path):
        """Internal helper function for fetching wcs properties from multiple images."""
        images = self.session.images(image_ids)
        return tuple(attrgetter(property_path)(image.wcs) for image in images)

    def _call_image_wcs_functions(self, image_ids, function_path, *function_args):
        """Internal helper function for executing wcs functions on multiple images."""
        images = self.session.images(image_ids)
        for image in images:
            attrgetter(function_path)(image.wcs)(*function_args)


class Global(HasColor, OverlayComponent):
    """The global WCS overlay configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.GLOBAL
    FRONTEND_RUNTIME_TYPE = "OverlayGlobalSettings"

    @property
    def tolerance(self) -> float:
        """The tolerance.

        Returns
        -------
        number
            The tolerance, as a percentage.
        """
        return self.get_value("tolerance")

    @property
    def coordinate_system(self) -> CoordinateSystem:
        """The coordinate system.

        Returns
        -------
        a member of :obj:`carta.constants.CoordinateSystem`
            The coordinate system.
        """
        return CoordinateSystem(self.get_value("system"))

    @property
    def effective_coordinate_system(self) -> CoordinateSystem | None:
        """The coordinate system which the frontend uses for world coordinates.

        This is the same as :obj:`carta.wcs_overlay.Global.coordinate_system`, except that :obj:`carta.constants.CoordinateSystem.AUTO` is replaced by a system such as :obj:`carta.constants.CoordinateSystem.ICRS`. In AUTO, the frontend uses the system from the header which gives the session's WCS settings, usually that of the image with WCS information which was loaded last, not of the active image. This is ``None`` when the session has no WCS settings, for example after an image without WCS information is loaded (see `CARTAvis/carta-frontend#3108 <https://github.com/CARTAvis/carta-frontend/issues/3108>`_).

        Returns
        -------
        a member of :obj:`carta.constants.CoordinateSystem` or ``None``
            The coordinate system, or ``None`` if the frontend has none, for example when no image is open.
        """
        system = self.get_value("explicitSystem")
        try:
            return CoordinateSystem(system)
        except ValueError:
            return None

    def _header_sky_system(self):
        """The sky coordinate system, equinox and epoch from the header of the last image loaded.

        The frontend uses this equinox and epoch for conversions in the header's own system.

        Returns
        -------
        string or ``None``
            The coordinate system, such as ``"FK5"``.
        string or ``None``
            The equinox, as AST reports it.
        string or ``None``
            The epoch, as AST reports it.
        """
        return self.get_value("defaultSystem"), self.get_value("defaultEquinox"), self.get_value("defaultEpoch")

    @property
    def labelling(self) -> LabelType:
        """The labelling (internal or external).

        Returns
        -------
        a member of :obj:`carta.constants.LabelType`
            The type of labelling.
        """
        return LabelType(self.get_value("labelType"))

    @validate(_range(RANGES["global.tolerance"]))
    def set_tolerance(self, tolerance: float) -> None:
        """Set the tolerance.

        Parameters
        ----------
        tolerance : {0}
            The tolerance, as a percentage.
        """
        self._set(tolerance=tolerance)

    @validate(Constant(CoordinateSystem))
    def set_coordinate_system(self, coordinate_system: CoordinateSystem) -> None:
        """Set the coordinate system.

        Parameters
        ----------
        coordinate_system : {0}
            The coordinate system.
        """
        self.call_action("setSystem", coordinate_system)

    @validate(Constant(LabelType))
    def set_labelling(self, labelling: LabelType) -> None:
        """Set the type of labelling (internal or external).

        Parameters
        ----------
        labelling : {0}
            The type of labelling.
        """
        self._set(labelType=labelling)


class Title(HasCustomColor, HasCustomText, HasFont, HasVisibility, ImageWCSConnector, OverlayComponent):
    """The WCS overlay title configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.TITLE
    FRONTEND_RUNTIME_TYPE = "OverlayTitleSettings"

    @validate(ImageWCSConnector.ANY_IDS)
    def text(self, image_ids: Collection[int] | None = None) -> tuple[str, ...]:
        """The custom title text for the specified images.

        Parameters
        ----------
        image_ids : {0}
            The images to query.

        Returns
        -------
        tuple of string
            The title text of the specified images.
        """
        return self._get_image_wcs_properties(image_ids, "title.text")

    @validate(String(), ImageWCSConnector.ANY_IDS)
    def set_text(self, title_text: str, image_ids: Collection[int] | None = None) -> None:
        """Set the custom title text for the specified images.

        This also automatically enables custom title text for all images. It can be disabled with :obj:`carta.wcs_overlay.Title.set_custom_text`.

        Parameters
        ----------
        title_text : {0}
            The custom title text for the specified images.
        image_ids : {1}
            The images to configure.
        """
        self._call_image_wcs_functions(image_ids, "title.set_text", title_text)


class Grid(HasCustomColor, HasVisibility, HasWidth, OverlayComponent):
    """The WCS overlay grid configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.GRID
    FRONTEND_RUNTIME_TYPE = "OverlayGridSettings"

    @property
    def gap(self) -> tuple[float, float]:
        """The gap.

        Returns
        -------
        number
            The X gap.
        number
            The Y gap.
        """
        return self.get_value("gapX"), self.get_value("gapY")

    @property
    def custom_gap(self) -> bool:
        """Whether a custom gap is applied to this component.

        Returns
        -------
        boolean
            Whether a custom gap is applied.
        """
        return self.get_value("hasCustomGap")

    @requires_any_argument()
    @validate(*all_optional(_range(RANGES["grid.gapX"]), _range(RANGES["grid.gapY"])))
    def set_gap(self, gap_x: float | None = None, gap_y: float | None = None) -> None:
        """Set the gap.

        This also automatically enables the custom gap.

        Parameters
        ----------
        gap_x : {0}
            The X gap.
        gap_y : {1}
            The Y gap.
        """
        self._set(hasCustomGap=True, **_given(gapX=gap_x, gapY=gap_y))

    @validate(Boolean())
    def set_custom_gap(self, state: bool) -> None:
        """Set whether a custom gap should be applied to this component.

        Parameters
        ----------
        state : {0}
            Whether a custom gap should be applied.
        """
        self._set(hasCustomGap=state)


class Border(HasCustomColor, HasVisibility, HasWidth, OverlayComponent):
    """The WCS overlay border configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.BORDER
    FRONTEND_RUNTIME_TYPE = "OverlayBorderSettings"


class Axes(HasCustomColor, HasVisibility, HasWidth, OverlayComponent):
    """The WCS overlay axes configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.AXES
    FRONTEND_RUNTIME_TYPE = "OverlayAxisSettings"


class Numbers(HasCustomColor, HasFont, HasVisibility, HasCustomPrecision, OverlayComponent):
    """The WCS overlay numbers configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.NUMBERS
    FRONTEND_RUNTIME_TYPE = "OverlayNumberSettings"

    @property
    def format(self) -> tuple[NumberFormat | None, NumberFormat | None]:
        """The X and Y number format.

        If the image has no WCS information, both the X and Y formats will be ``None``.

        If a custom number format is not set, this returns the default format set by the coordinate system.

        Returns
        -------
        a member of :obj:`carta.constants.NumberFormat` or ``None``
            The X format.
        a member of :obj:`carta.constants.NumberFormat` or ``None``
            The Y format.
        """
        format_x = self.get_value("formatTypeX")
        format_y = self.get_value("formatTypeY")
        return (
            None if format_x is None else NumberFormat(format_x),
            None if format_y is None else NumberFormat(format_y),
        )

    @property
    def custom_format(self) -> bool:
        """Whether a custom format is applied to the numbers.

        Returns
        -------
        boolean
            Whether a custom format is applied.
        """
        return self.get_value("hasCustomFormat")

    @requires_any_argument()
    @validate(*all_optional(Constant(NumberFormat), Constant(NumberFormat)))
    def set_format(self, format_x: NumberFormat | None = None, format_y: NumberFormat | None = None) -> None:
        """Set the X and/or Y number format.

        This also automatically enables the custom number format, if either of the format parameters is set. If only one format is provided, the other will be set to the last previously used custom format, or to the system default.

        Parameters
        ----------
        format_x : {0}
            The X format.
        format_y : {1}
            The Y format.
        """
        self._set(hasCustomFormat=True, **_given(formatX=format_x, formatY=format_y))

    @validate(Boolean())
    def set_custom_format(self, state: bool) -> None:
        """Set whether a custom format should be applied to the numbers.

        Parameters
        ----------
        state : {0}
            Whether a custom format should be applied.
        """
        self._set(hasCustomFormat=state)


class Labels(HasCustomColor, HasCustomText, HasFont, HasVisibility, OverlayComponent):
    """The WCS overlay labels configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.LABELS
    FRONTEND_RUNTIME_TYPE = "OverlayLabelSettings"

    @property
    def text(self) -> tuple[str, str]:
        """The label text.

        If a custom label text has not been set, these values will be blank.

        Returns
        -------
        string
            The X label text.
        string
            The Y label text.
        """
        return self.get_value("customLabelX"), self.get_value("customLabelY")

    @requires_any_argument()
    @validate(*all_optional(String(), String()))
    def set_text(self, label_x: str | None = None, label_y: str | None = None) -> None:
        """Set the label text.

        This also automatically enables the custom label text.

        Parameters
        ----------
        label_x : {0}
            The X-axis label text.
        label_y : {1}
            The Y-axis label text.
        """
        self._set(hasCustomText=True, **_given(customLabelX=label_x, customLabelY=label_y))


class Ticks(HasCustomColor, HasWidth, OverlayComponent):
    """The WCS overlay ticks configuration.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.TICKS
    FRONTEND_RUNTIME_TYPE = "OverlayTickSettings"

    @property
    def density(self) -> tuple[float, float]:
        """The density.

        Returns
        -------
        number
            The X density.
        number
            The Y density.
        """
        return self.get_value("densityX"), self.get_value("densityY")

    @property
    def custom_density(self) -> bool:
        """Whether a custom density is applied to the ticks.

        Returns
        -------
        boolean
            Whether a custom density is applied.
        """
        return self.get_value("hasCustomDensity")

    @property
    def draw_on_all_edges(self) -> bool:
        """Whether the ticks are drawn on all edges.

        Returns
        -------
        boolean
            Whether the ticks are drawn on all edges.
        """
        return self.get_value("shouldDrawAll")

    @property
    def minor_length(self) -> float:
        """The minor tick length.

        Returns
        -------
        number
            The minor length, as a percentage.
        """
        return self.get_value("length")

    @property
    def major_length(self) -> float:
        """The major tick length.

        Returns
        -------
        number
            The major length, as a percentage.
        """
        return self.get_value("majorLength")

    @requires_any_argument()
    @validate(*all_optional(_range(RANGES["ticks.densityX"]), _range(RANGES["ticks.densityY"])))
    def set_density(self, density_x: float | None = None, density_y: float | None = None) -> None:
        """Set the density.

        This also automatically enables the custom density.
        """
        self._set(hasCustomDensity=True, **_given(densityX=density_x, densityY=density_y))

    @validate(Boolean())
    def set_custom_density(self, state: bool) -> None:
        """Set whether a custom density should be applied to the ticks.

        Parameters
        ----------
        state : {0}
            Whether a custom density should be applied.
        """
        self._set(hasCustomDensity=state)

    @validate(Boolean())
    def set_draw_on_all_edges(self, state: bool) -> None:
        """Set whether the ticks should be drawn on all edges.

        Parameters
        ----------
        state : {0}
            Whether the ticks should be drawn on all edges.
        """
        self._set(shouldDrawAll=state)

    @validate(_range(RANGES["ticks.length"]))
    def set_minor_length(self, length: float) -> None:
        """Set the minor tick length.

        Parameters
        ----------
        length : {0}
            The minor tick length, as a percentage.
        """
        self._set(length=length)

    @validate(_range(RANGES["ticks.majorLength"]))
    def set_major_length(self, length: float) -> None:
        """Set the major tick length.

        Parameters
        ----------
        length : {0}
            The major tick length, as a percentage.
        """
        self._set(majorLength=length)


class ColorbarComponent:
    """Base class for components of the WCS overlay colorbar.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    session : :obj:`carta.session.Session` object
        The session object associated with this colorbar component.
    """

    FRONTEND_RUNTIME_TYPE = "OverlayColorbarSettings"

    def __init__(self, colorbar: Colorbar) -> None:
        self.colorbar = colorbar
        self.session = colorbar.session

    def _set(self, **settings: Any) -> None:
        """Change settings of this component in one call, with this subcomponent's name inserted as in :obj:`carta.wcs_overlay.ColorbarComponent.get_value`."""
        self.colorbar._set(**{self._full_name(name): value for name, value in settings.items()})

    def call_action(self, path: str, *args: Any, **kwargs: Any) -> Any:
        """Convenience wrapper for the colorbar object's generic action method.

        This method calls :obj:`carta.wcs_overlay.Colorbar.call_action` after inserting this subcomponent's name prefix into the path parameter. It assumes that the action name starts with a lowercase word, and that the prefix should be inserted after this word with a leading capital letter.

        Parameters
        ----------
        path : string
            The name of an action on the colorbar object's store, with this subcomponent's name prefix omitted. Dotted paths are not supported.
        *args
            A variable-length list of parameters. These are passed unmodified to the colorbar method.
        **kwargs
            Arbitrary keyword parameters. These are passed unmodified to the colorbar method.

        Returns
        -------
        object or None
            The unmodified return value of the colorbar method.

        Raises
        ------
        CartaValidationFailed
            If the path contains a ``.``.
        """
        self._check_path(path)
        path = re.sub(r"^(.*?)([A-Z].*)", rf"\1{self.PREFIX.title()}\2", path)
        return self.colorbar.call_action(path, *args, **kwargs)

    def get_value(self, path: str, return_path: str | list[str] | dict[str, str] | None = None) -> Any:
        """Convenience wrapper for the colorbar object's generic method for retrieving attribute values.

        This method calls :obj:`carta.wcs_overlay.Colorbar.get_value` after inserting this subcomponent's name into the attribute name. For simple names, the prefix is prepended and the first letter of the attribute is capitalised, for example ``width`` becomes ``borderWidth`` for the border subcomponent.

        If the path starts with ``is`` or ``has`` followed by an uppercase letter, the capitalised prefix is inserted after it: ``isVisible`` becomes ``isBorderVisible`` and ``hasCustomColor`` becomes ``hasBorderCustomColor``.

        Parameters
        ----------
        path : string
            The name of an attribute on the colorbar object's store, with this subcomponent's name prefix omitted. Dotted paths are not supported; use ``return_path`` to select a subobject of the value.
        return_path : string, list of strings, or dictionary, optional
            Specifies a subobject of the attribute value which should be returned instead of the whole object. A list or dictionary is applied to every element of a returned list or every value of a returned map.

        Returns
        -------
        object
            The unmodified return value of the colorbar method.

        Raises
        ------
        CartaValidationFailed
            If the path contains a ``.``.
        """
        self._check_path(path)
        return self.colorbar.get_value(self._full_name(path), return_path=return_path)

    def _full_name(self, name: str) -> str:
        """The name of an attribute on the colorbar object's store."""
        match = re.match(r"^(is|has)([A-Z].*)", name)
        if match:
            return f"{match.group(1)}{self.PREFIX.title()}{match.group(2)}"
        return f"{self.PREFIX}{name[:1].upper()}{name[1:]}"

    @staticmethod
    def _check_path(path):
        if "." in path:
            raise CartaValidationFailed(f"Colorbar component paths must be a single name, not a dotted path: {path!r}.")


class ColorbarBorder(HasVisibility, HasWidth, HasCustomColor, ColorbarComponent):
    """The WCS overlay colorbar border configuration.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    """

    PREFIX = "border"


class ColorbarTicks(HasVisibility, HasWidth, HasCustomColor, ColorbarComponent):
    """The WCS overlay colorbar ticks configuration.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    """

    PREFIX = "tick"

    @property
    def density(self) -> float:
        """The colorbar ticks density.

        Returns
        -------
        number
            The density.
        """
        return self.get_value("density")

    @property
    def length(self) -> float:
        """The colorbar ticks length.

        Returns
        -------
        number
            The length.
        """
        return self.get_value("len")

    @validate(_range(RANGES["colorbar.tickDensity"]))
    def set_density(self, density: float) -> None:
        """Set the colorbar ticks density.

        Parameters
        ----------
        density : {0}
            The density.
        """
        self._set(density=density)

    @validate(_range(RANGES["colorbar.tickLen"]))
    def set_length(self, length: float) -> None:
        """Set the colorbar ticks length.

        Parameters
        ----------
        length : {0}
            The length.
        """
        self._set(len=length)


class ColorbarNumbers(HasVisibility, HasCustomPrecision, HasCustomColor, HasFont, HasRotation, ColorbarComponent):
    """The WCS overlay colorbar numbers configuration.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    """

    PREFIX = "number"


class ColorbarLabel(
    HasVisibility, HasCustomColor, HasCustomText, HasFont, HasRotation, ImageWCSConnector, ColorbarComponent
):
    """The WCS overlay colorbar label configuration.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    """

    PREFIX = "label"

    @validate(ImageWCSConnector.ANY_IDS)
    def text(self, image_ids: Collection[int] | None = None) -> tuple[str, ...]:
        """The custom colorbar label text for the specified images.

        Parameters
        ----------
        image_ids : {0}
            The images to query.

        Returns
        -------
        tuple of string
            The colorbar label text of the specified images.
        """
        return self._get_image_wcs_properties(image_ids, "colorbar.label.text")

    @validate(String(), ImageWCSConnector.ANY_IDS)
    def set_text(self, label_text: str, image_ids: Collection[int] | None = None) -> None:
        """Set the custom colorbar label text for the specified images. A hidden label stays hidden, so call ``session.wcs.colorbar.label.show()`` too.

        This also automatically enables custom colorbar label text for all images. It can be disabled with :obj:`carta.wcs_overlay.ColorbarLabel.set_custom_text`.

        Parameters
        ----------
        label_text : {0}
            The custom colorbar label text for the specified images.
        image_ids : {1}
            The images to configure.

        """
        self._call_image_wcs_functions(image_ids, "colorbar.label.set_text", label_text)


class ColorbarGradient(HasVisibility, ColorbarComponent):
    """The WCS overlay colorbar gradient configuration.

    Attributes
    ----------
    colorbar : :obj:`carta.wcs_overlay.Colorbar` object
        The colorbar object associated with this colorbar component.
    """

    PREFIX = "gradient"


class Colorbar(HasCustomColor, HasVisibility, HasWidth, OverlayComponent):
    """The WCS overlay colorbar configuration.

    This component has subcomponents which are configured separately through properties on this object.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    border : :obj:`carta.wcs_overlay.ColorbarBorder` object
        The border subcomponent.
    ticks : :obj:`carta.wcs_overlay.ColorbarTicks` object
        The ticks subcomponent.
    numbers : :obj:`carta.wcs_overlay.ColorbarNumbers` object
        The numbers subcomponent.
    label : :obj:`carta.wcs_overlay.ColorbarLabel` object
        The label subcomponent.
    gradient : :obj:`carta.wcs_overlay.ColorbarGradient` object
        The gradient subcomponent.
    """

    COMPONENT = Overlay.COLORBAR
    FRONTEND_RUNTIME_TYPE = "OverlayColorbarSettings"

    def __init__(self, overlay: SessionWCSOverlay) -> None:
        super().__init__(overlay)
        self.border = ColorbarBorder(self)
        self.ticks = ColorbarTicks(self)
        self.numbers = ColorbarNumbers(self)
        self.label = ColorbarLabel(self)
        self.gradient = ColorbarGradient(self)

    @property
    def interactive(self) -> bool:
        """Whether the colorbar is interactive.

        Returns
        -------
        boolean
            Whether the colorbar is interactive.
        """
        return self.get_value("isInteractive")

    @property
    def offset(self) -> float:
        """The colorbar offset.

        Returns
        -------
        number
            The offset, in pixels.
        """
        return self.get_value("offset")

    @property
    def position(self) -> ColorbarPosition:
        """The colorbar position.

        Returns
        -------
        a member of :obj:`carta.constants.ColorbarPosition`
            The position.
        """
        return ColorbarPosition(self.get_value("position"))

    @validate(Boolean())
    def set_interactive(self, state: bool) -> None:
        """Set whether the colorbar should be interactive.

        Parameters
        ----------
        state : {0}
            Whether the colorbar should be interactive.
        """
        self._set(isInteractive=state)

    @validate(_range(RANGES["colorbar.offset"]))
    def set_offset(self, offset: float) -> None:
        """Set the colorbar offset.

        Parameters
        ----------
        offset : {0}
            The offset, in pixels.
        """
        self._set(offset=offset)

    @validate(Constant(ColorbarPosition))
    def set_position(self, position: ColorbarPosition) -> None:
        """Set the colorbar position.

        Parameters
        ----------
        offset : {0}
            The position.
        """
        self._set(position=position)


class Beam(ImageWCSConnector, OverlayComponent):
    """The WCS overlay beam configuration.

    All beam settings are per-image. Through this object, settings can be retrieved or applied to a single image, all images, or a subset of images.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session object associated with this overlay component.
    """

    COMPONENT = Overlay.BEAM
    FRONTEND_RUNTIME_TYPE = "OverlayBeamSettings"

    @validate(ImageWCSConnector.ANY_IDS)
    def position(self, image_ids: Collection[int] | None = None) -> tuple[tuple[float, float], ...]:
        """The beam position.

        Parameters
        ----------
        image_ids : {0}
            The images to query. By default, values will be returned for all images.

        Returns
        -------
        tuple of (number, number) tuples
            The X and Y beam positions of the specified images, in pixels.
        """
        return self._get_image_wcs_properties(image_ids, "beam.position")

    @validate(ImageWCSConnector.ANY_IDS)
    def type(self, image_ids: Collection[int] | None = None) -> tuple[BeamType, ...]:
        """The beam type.

        Parameters
        ----------
        image_ids : {0}
            The images to query. By default, values will be returned for all images.

        Returns
        -------
        tuple of members of :obj:`carta.constants.BeamType`
            The beam types of the specified images.
        """
        return self._get_image_wcs_properties(image_ids, "beam.type")

    @validate(ImageWCSConnector.ANY_IDS)
    def color(self, image_ids: Collection[int] | None = None) -> tuple[PaletteColor | str, ...]:
        """The color of this component.

        Parameters
        ----------
        image_ids : {0}
            The images to query. By default, values will be returned for all images.

        Returns
        -------
        tuple of members of :obj:`carta.constants.color.PaletteColor` or strings
            The colors of the beam in the specified images. A color which is not in the palette is an HTML color specification.
        """
        return self._get_image_wcs_properties(image_ids, "beam.color")

    @validate(ImageWCSConnector.ANY_IDS)
    def visible(self, image_ids: Collection[int] | None = None) -> tuple[bool, ...]:
        """The visibility of this component.

        Parameters
        ----------
        image_ids : {0}
            The images to query. By default, values will be returned for all images.

        Returns
        -------
        tuple of boolean
            Whether the beam is visible in the specified images.
        """
        return self._get_image_wcs_properties(image_ids, "beam.visible")

    @validate(ImageWCSConnector.ANY_IDS)
    def width(self, image_ids: Collection[int] | None = None) -> tuple[float, ...]:
        """The width of this component.

        Parameters
        ----------
        image_ids : {0}
            The images to query. By default, values will be returned for all images.

        Returns
        -------
        tuple of numbers
            The width of the beam in the specified images.
        """
        return self._get_image_wcs_properties(image_ids, "beam.width")

    @requires_any_argument(ignore=("image_ids",))
    @validate(*all_optional(Number(), Number(), ImageWCSConnector.ANY_IDS))
    def set_position(
        self, position_x: float | None = None, position_y: float | None = None, image_ids: Collection[int] | None = None
    ) -> None:
        """Set the beam position.

        Parameters
        ----------
        position_x : {0}
            The X position, in pixels.
        position_y : {1}
            The Y position, in pixels.
        image_ids : {2}
            The images to configure. By default, the settings will be changed for all images.
        """
        self._call_image_wcs_functions(image_ids, "beam.set_position", position_x, position_y)

    @validate(Constant(BeamType), ImageWCSConnector.ANY_IDS)
    def set_type(self, beam_type: BeamType, image_ids: Collection[int] | None = None) -> None:
        """Set the beam type.

        Parameters
        ----------
        beam_type : {0}
            The beam type.
        image_ids : {1}
            The images to configure. By default, the settings will be changed for all images.
        """
        self._call_image_wcs_functions(image_ids, "beam.set_type", beam_type)

    @validate(ANY_COLOR, ImageWCSConnector.ANY_IDS)
    def set_color(self, color: PaletteColor | str, image_ids: Collection[int] | None = None) -> None:
        """Set the color of this component.

        Parameters
        ----------
        color : {0}
            The color. A palette color changes with the GUI theme, apart from black and white.
        image_ids : {1}
            The images to configure. By default, the settings will be changed for all images.
        """
        self._call_image_wcs_functions(image_ids, "beam.set_color", color)

    @validate(Boolean(), ImageWCSConnector.ANY_IDS)
    def set_visible(self, state: bool, image_ids: Collection[int] | None = None) -> None:
        """Set the visibility of this component.

        Parameters
        ----------
        visible : {0}
            Whether this component should be visible.
        image_ids : {1}
            The images to configure. By default, the settings will be changed for all images.
        """
        self._call_image_wcs_functions(image_ids, "beam.set_visible", state)

    @validate(ImageWCSConnector.ANY_IDS)
    def show(self, image_ids: Collection[int] | None = None) -> None:
        """Show this component.

        Parameters
        ----------
        image_ids : {0}
            The images to configure. By default, the settings will be changed for all images.
        """
        self.set_visible(True, image_ids)

    @validate(ImageWCSConnector.ANY_IDS)
    def hide(self, image_ids: Collection[int] | None = None) -> None:
        """Hide this component.

        Parameters
        ----------
        image_ids : {0}
            The images to configure. By default, the settings will be changed for all images.
        """
        self.set_visible(False, image_ids)

    @validate(Number.POSITIVE, ImageWCSConnector.ANY_IDS)
    def set_width(self, width: float, image_ids: Collection[int] | None = None) -> None:
        """Set the width of this component.

        Parameters
        ----------
        width : {0}
            The width.
        image_ids : {1}
            The images to configure. By default, the settings will be changed for all images.
        """
        self._call_image_wcs_functions(image_ids, "beam.set_width", width)


class ImageWCSOverlay(BasePathMixin):
    """Utility object for collecting functions related to the WCS overlay settings for individual images. These functions are grouped in subcomponents, which can be accessed directly by name or looked up in a mapping by `carta.constants.Overlay` enum.

    This object is only used to access WCS settings that are applied per-image. Global WCS settings are accessed through the :obj:`carta.wcs_overlay.SessionWCSOverlay` object.

    Parameters
    ----------
    image : :obj:`carta.image.Image` object
        The image object associated with this overlay object.

    Attributes
    ----------
    title : :obj:`carta.wcs_overlay.ImageWCSOverlay.ImageTitle` object
        The title settings subcomponent.
    colorbar : :obj:`carta.wcs_overlay.ImageWCSOverlay.ImageColorbar` object
        The colorbar settings subcomponent.
    beam : :obj:`carta.wcs_overlay.ImageWCSOverlay.ImageBeam` object
        The beam settings subcomponent.
    """

    class ImageTitle:
        """The image WCS overlay title configuration.

        Attributes
        ----------
        image : :obj:`carta.image.Image` object
            The image object associated with this overlay component.
        """

        def __init__(self, image: Image) -> None:
            self.image = image

        @property
        def text(self) -> str:
            """The custom title text for this image.

            Returns
            -------
            string
                The title text.
            """
            return self.image.get_value("titleCustomText")

        @validate(String())
        def set_text(self, title_text: str) -> None:
            """Set the custom title text for this image.

            This also automatically enables custom title text for all images. It can be disabled with :obj:`carta.wcs_overlay.Title.set_custom_text`.

            Parameters
            ----------
            title_text : {0}
                The custom title text.
            """
            self.image.call_action("setTitleCustomText", title_text)
            self.image.session.wcs.title.set_custom_text(True)

    class ImageColorbar:
        """The image WCS overlay colorbar configuration.

        Attributes
        ----------
        label : :obj:`carta.wcs_overlay.ImageWCSOverlay.ImageColorbar.ImageColorbarLabel` object
            The label subcomponent.
        """

        class ImageColorbarLabel:
            """The image WCS overlay colorbar label configuration.

            Attributes
            ----------
            image : :obj:`carta.image.Image` object
                The image object associated with this overlay component.
            """

            def __init__(self, image: Image) -> None:
                self.image = image

            @property
            def text(self) -> str:
                """The custom colorbar label text for this image.

                Returns
                -------
                string
                    The colorbar label text.
                """
                return self.image.get_value("colorbarLabelCustomText")

            @validate(String())
            def set_text(self, label_text: str) -> None:
                """Set the custom colorbar label text for this image. A hidden label stays hidden, so call ``session.wcs.colorbar.label.show()`` too.

                This also automatically enables custom colorbar label text for all images. It can be disabled with :obj:`carta.wcs_overlay.ColorbarLabel.set_custom_text`.

                Parameters
                ----------
                label_text : {0}
                    The custom colorbar label text.
                """
                self.image.call_action("setColorbarLabelCustomText", label_text)
                self.image.session.wcs.colorbar.label.set_custom_text(True)

        def __init__(self, image: Image) -> None:
            self.label = self.ImageColorbarLabel(image)

    class ImageBeam(HasColor, HasVisibility, HasWidth, BasePathMixin):
        """The image WCS overlay beam configuration.

        Attributes
        ----------
        session : :obj:`carta.session.Session` object
            The session object associated with this overlay component.
        """

        def __init__(self, image: Image) -> None:
            self._base_path = f"{image._base_path}.overlayBeamSettings"
            self.session = image.session

        def _set(self, **settings: Any) -> None:
            """Change the color or the visibility of this beam, as :obj:`carta.wcs_overlay.OverlayComponent` does for a component."""
            if "color" in settings:
                self.call_action("setColor", settings["color"])
            if "isVisible" in settings:
                self.call_action("setVisible", settings["isVisible"])

        @validate(Number.POSITIVE)
        def set_width(self, width: float) -> None:
            """Set the width of this component.

            Parameters
            ----------
            width : {0}
                The width.
            """
            self.call_action("setWidth", width)

        @property
        def position(self) -> tuple[float, float]:
            """The beam position.

            Returns
            -------
            number
                The X beam position, in pixels.
            number
                The Y beam position, in pixels.
            """
            return self.get_value("shiftX"), self.get_value("shiftY")

        @property
        def type(self) -> BeamType:
            """The beam type.

            Returns
            -------
            a member of :obj:`carta.constants.BeamType`
                The beam type.
            """
            return BeamType(self.get_value("type"))

        @requires_any_argument()
        @validate(*all_optional(Number(), Number()))
        def set_position(self, position_x: float | None = None, position_y: float | None = None) -> None:
            """Set the beam position.

            Parameters
            ----------
            position_x : {0}
                The X position, in pixels.
            position_y : {1}
                The Y position, in pixels.
            """
            if position_x is not None:
                self.call_action("setShiftX", position_x)
            if position_y is not None:
                self.call_action("setShiftY", position_y)

        @validate(Constant(BeamType))
        def set_type(self, beam_type: BeamType) -> None:
            """Set the beam type.

            Parameters
            ----------
            beam_type : {0}
                The beam type.
            """
            self.call_action("setType", beam_type)

    def __init__(self, image: Image) -> None:
        self.title = self.ImageTitle(image)
        self.colorbar = self.ImageColorbar(image)
        self.beam = self.ImageBeam(image)

        self._components = {
            Overlay.TITLE: self.title,
            Overlay.COLORBAR: self.colorbar,
            Overlay.BEAM: self.beam,
        }
