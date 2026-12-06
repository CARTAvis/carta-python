"""This module contains functionality for interacting with the raster component of an image. The class in this module should not be instantiated directly. When an image object is created, a raster object is automatically created as a property."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .util import BasePathMixin, CartaValidationFailed
from .constants import Colormap, Scaling, Auto, PaletteColor
from .validation import validate, Number, Constant, Boolean, all_optional, requires_any_argument, Union
from .wcs_overlay import _color

if TYPE_CHECKING:
    from .image import Image
    from .session import Session


# The frontend does not implement these scaling types; setScaling ignores them.
UNSUPPORTED_SCALINGS = (Scaling.EXP, Scaling.CUSTOM)


_ALPHA_RANGES = {
    Scaling.LOG: (0.1, 1000000),
    Scaling.POWER: (0.000001, 1000000),
    Scaling.SINH: (0.05, 3),
    Scaling.ASINH: (0.000001, 3),
}
"""The ranges of the alpha values of the scaling types which use one, as in the frontend."""

_GAMMA_RANGE = (0.01, 10)
"""The range of the gamma value, as in the frontend."""


class Raster(BasePathMixin):
    """Utility object for collecting image functions related to the raster component.

    Parameters
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this raster component.

    Attributes
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this raster component.
    session : :obj:`carta.session.Session` object
        The session object associated with this raster component.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session
        self._base_path = f"{image._base_path}.renderConfig"

    @staticmethod
    def _state(values):
        """The values of the properties, from the frontend values with the same keys as the paths the properties read."""
        rank = values["selectedPercentileVal"]
        return {
            "colormap": None if values["colorMap"] == "custom" else Colormap(values["colorMap"]),
            "colormap_inverted": values["isInverted"],
            "scaling": Scaling(values["scaling"]),
            "alpha": values["alpha"],
            "gamma": values["gamma"],
            "clip": (values["scaleMinVal"], values["scaleMaxVal"]),
            "clip_rank": None if rank is None or rank < 0 else rank,
            "bias": values["bias"],
            "contrast": values["contrast"],
            "visible": values["isVisible"],
        }

    @property
    def colormap(self) -> Colormap | None:
        """The colormap.

        Returns
        -------
        a member of :obj:`carta.constants.Colormap` or None
            The colormap, or ``None`` if the image uses a custom colormap made from one color. The frontend uses one for the layers of a color blending, and it can also be selected in the frontend.
        """
        colormap = self.get_value("colorMap")
        return None if colormap == "custom" else Colormap(colormap)

    @property
    def colormap_inverted(self) -> bool:
        """Whether the colormap is inverted.

        Returns
        -------
        boolean
            Whether the colormap is inverted.
        """
        return self.get_value("isInverted")

    @property
    def scaling(self) -> Scaling:
        """The scaling type.

        Returns
        -------
        a member of :obj:`carta.constants.Scaling`
            The scaling type.
        """
        return Scaling(self.get_value("scaling"))

    @property
    def alpha(self) -> float:
        """The alpha value of the current scaling type.

        This is the value used by the ``LOG``, ``POWER``, ``SINH`` and ``ASINH`` scaling types; the frontend keeps one for each of them. For the other scaling types, which do not use an alpha value, this is the value of the ``LOG`` scaling type.

        Returns
        -------
        float
            The alpha value.
        """
        return self.get_value("alpha")

    @property
    def gamma(self) -> float:
        """The gamma value, used by the ``GAMMA`` scaling type.

        Returns
        -------
        float
            The gamma value.
        """
        return self.get_value("gamma")

    @property
    def clip(self) -> tuple[float, float]:
        """The clip range in effect.

        This is the range computed from the percentile rank, or the custom range.

        Returns
        -------
        tuple of two floats
            The clip minimum and maximum, in the unit of the image.
        """
        return self.get_value("scaleMinVal"), self.get_value("scaleMaxVal")

    @property
    def clip_rank(self) -> float | None:
        """The clip percentile rank.

        Returns
        -------
        float or None
            The percentile rank, or ``None`` if the clip range is custom. A rank which is not one of the frontend's preset ranks also gives ``None``, because the frontend shows it as a custom range.
        """
        rank = self.get_value("selectedPercentileVal")
        return None if rank is None or rank < 0 else rank

    @property
    def bias(self) -> float:
        """The bias.

        Returns
        -------
        float
            The bias.
        """
        return self.get_value("bias")

    @property
    def contrast(self) -> float:
        """The contrast.

        Returns
        -------
        float
            The contrast.
        """
        return self.get_value("contrast")

    @property
    def visible(self) -> bool:
        """Whether the raster is visible.

        Returns
        -------
        boolean
            Whether the raster is visible.
        """
        return self.get_value("isVisible")

    @validate(Constant(Colormap), Boolean())
    def set_colormap(self, colormap: Colormap, invert: bool = False) -> None:
        """Set the raster colormap.

        Parameters
        ----------
        colormap : {0}
            The colormap.
        invert : {1}
            Whether the colormap should be inverted. This is false by default.
        """
        self.call_action("setColorMap", colormap)
        self.call_action("setInverted", invert)

    @requires_any_argument()
    @validate(
        *all_optional(Constant(Scaling, exclude=UNSUPPORTED_SCALINGS), Number(0.000001, 1000000), Number(*_GAMMA_RANGE))
    )
    def set_scaling(
        self, scaling: Scaling | None = None, alpha: float | None = None, gamma: float | None = None
    ) -> None:
        """Set the raster colormap scaling options.

        Parameters
        ----------
        scaling : {0}
            The scaling type.
        alpha : {1}
            The alpha value of the scaling type which will be in use: *scaling* if it is given, and the current scaling type otherwise. Only ``LOG`` (0.1 to 1000000), ``POWER`` (0.000001 to 1000000), ``SINH`` (0.05 to 3) and ``ASINH`` (0.000001 to 3) use an alpha value; the frontend keeps one for each of them.
        gamma : {2}
            The gamma value, which is used by the ``GAMMA`` scaling type. It is set whichever scaling type is in use.

        Raises
        ------
        CartaValidationFailed
            If *alpha* is given for a scaling type which does not use an alpha value, or is outside the range of the scaling type.
        """
        if alpha is not None:
            in_use = Scaling(scaling) if scaling is not None else self.scaling
            if in_use not in _ALPHA_RANGES:
                users = ", ".join(s.name for s in _ALPHA_RANGES)
                raise CartaValidationFailed(
                    f"The {in_use.name} scaling type does not use an alpha value; only {users} do. "
                    "Set the gamma of the GAMMA scaling type with gamma."
                )
            low, high = _ALPHA_RANGES[in_use]
            if not low <= alpha <= high:
                raise CartaValidationFailed(
                    f"The alpha value of the {in_use.name} scaling type must be between {low:g} and {high:g}, not {alpha!r}."
                )

        if scaling is not None:
            self.call_action("setScaling", scaling)

        if alpha is not None:
            self.call_action("setAlpha", alpha)

        if gamma is not None:
            self.call_action("setGamma", gamma)

    @requires_any_argument()
    @validate(*all_optional(Number(0, 100), Number(), Number()))
    def set_clip(self, rank: float | None = None, min: float | None = None, max: float | None = None) -> None:
        """Set the raster clip options.

        Parameters
        ----------
        rank : {0}
            The clip percentile rank. If this is set, *min* and *max* are ignored, and will be calculated automatically.
        min : {1}
            Custom clip minimum. Must be given together with *max*. Ignored if *rank* is set.
        max : {2}
            Custom clip maximum. Must be given together with *min*. Ignored if *rank* is set.

        Raises
        ------
        CartaValidationFailed
            If no parameter is given, or if only one of *min* and *max* is given without *rank*.
        """
        if rank is None and (min is None) != (max is None):
            raise CartaValidationFailed(
                "Raster.set_clip() needs both min and max for a custom clip range; only one of them was given."
            )

        preset_ranks = [90, 95, 99, 99.5, 99.9, 99.95, 99.99, 100]

        if rank is not None:
            self.call_action("setPercentileRank", rank)
            if rank not in preset_ranks:
                self.call_action("setPercentileRank", -1)  # select 'custom' rank button

        elif min is not None and max is not None:
            self.call_action("setCustomScale", min, max)

    @requires_any_argument()
    @validate(*all_optional(Union(Number(-1, 1), Constant(Auto)), Union(Number(0, 2), Constant(Auto))))
    def set_bias_and_contrast(self, bias: float | Auto | None = None, contrast: float | Auto | None = None) -> None:
        """Set the raster bias and contrast.

        Parameters
        ----------
        bias : {0}
            A custom bias. Use :obj:`carta.constants.Auto.AUTO` to reset the bias to the frontend default of ``0``.
        contrast : {1}
            A custom contrast. Use :obj:`carta.constants.Auto.AUTO` to reset the contrast to the frontend default of ``1``.
        """
        if bias is Auto.AUTO:
            self.call_action("resetBias")
        elif bias is not None:
            self.call_action("setBias", bias)

        if contrast is Auto.AUTO:
            self.call_action("resetContrast")
        elif contrast is not None:
            self.call_action("setContrast", contrast)

    @validate(Boolean())
    def set_visible(self, state: bool) -> None:
        """Set the raster component visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        self.call_action("setVisible", state)

    def show(self) -> None:
        """Show the raster component."""
        self.set_visible(True)

    def hide(self) -> None:
        """Hide the raster component."""
        self.set_visible(False)


class SessionRaster:
    """Utility object for collecting global raster image settings.

    Parameters
    ----------
    session : :obj:`carta.session.Session` object
        The session associated with these settings.

    Attributes
    ----------
    session : :obj:`carta.session.Session` object
        The session associated with these settings.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    @property
    def pixel_grid_visible(self) -> bool:
        """Whether the pixel grid is visible.

        Returns
        -------
        boolean
            The visibility.
        """
        return self.session.get_value("preferenceStore.isPixelGridVisible")

    @property
    def pixel_grid_color(self) -> PaletteColor | str:
        """The pixel grid color.

        Returns
        -------
        a member of :obj:`carta.constants.color.PaletteColor`, or string
            The palette color, or another color as an HTML color specification, which the GUI's color picker can store.
        """
        return _color(self.session._preferences.get("pixelGridColor"))

    @validate(Boolean())
    def set_pixel_grid_visible(self, visible: bool) -> None:
        """Set the visibility of the pixel grid.

        Parameters
        ----------
        visible : {0}
            Whether the pixel grid should be visible.
        """
        self.session._preferences.set("pixelGridVisible", visible)

    def show_pixel_grid(self) -> None:
        """Show the pixel grid."""
        self.set_pixel_grid_visible(True)

    def hide_pixel_grid(self) -> None:
        """Hide the pixel grid."""
        self.set_pixel_grid_visible(False)

    @validate(Constant(PaletteColor))
    def set_pixel_grid_color(self, color: PaletteColor) -> None:
        """Set the color of the pixel grid.

        Parameters
        ----------
        color : {0}
            The color.
        """
        self.session._preferences.set("pixelGridColor", color)

    @requires_any_argument()
    @validate(*all_optional(Boolean(), Constant(PaletteColor)))
    def set_pixel_grid(self, visible: bool | None = None, color: PaletteColor | None = None) -> None:
        """Set the pixel grid properties.

        Parameters
        ----------
        visible : {0}
            Whether the pixel grid should be visible.
        color : {1}
            The pixel grid color.
        """
        if visible is not None:
            self.set_pixel_grid_visible(visible)
        if color is not None:
            self.set_pixel_grid_color(color)
