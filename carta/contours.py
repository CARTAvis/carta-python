"""This module contains functionality for interacting with the contours of an image. The class in this module should not be instantiated directly. When an image object is created, a contours object is automatically created as a property."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, Any, Literal, overload

from .jobs import ScriptingJob, _scripting_job_id, finish
from .util import BasePathMixin, rgba_hex
from .constants import Colormap, SmoothingMode, ContourDashMode
from .validation import (
    validate,
    Number,
    Color,
    Constant,
    Boolean,
    IterableOf,
    NoneOr,
    all_optional,
    requires_any_argument,
    vargs,
)

if TYPE_CHECKING:
    from .image import Image


class Contours(BasePathMixin):
    """Utility object for collecting image functions related to contours.

    Parameters
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this contours object.

    Attributes
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this contours object.
    session : :obj:`carta.session.Session` object
        The session object associated with this contours object.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session
        self._base_path = f"{image._base_path}.contourConfig"

    @requires_any_argument()
    @validate(*all_optional(IterableOf(Number(), unordered=True), Constant(SmoothingMode), Number(1, 33, step=1)))
    def configure(
        self,
        levels: Collection[float] | None = None,
        smoothing_mode: SmoothingMode | None = None,
        smoothing_factor: int | None = None,
    ) -> None:
        """Configure contours.

        Parameters
        ----------
        levels : {0}
            The contour levels. This may be a numeric numpy array; e.g. the output of ``arange``. If this is unset, the current configured levels will be used.
        smoothing_mode : {1}
            The smoothing mode. If this is unset, the frontend default will be used.
        smoothing_factor : {2}
            The smoothing kernel size in pixels. If this is unset, the frontend default will be used.
        """
        if levels is not None or smoothing_mode is not None or smoothing_factor is not None:
            if levels is None:
                levels = self.macro("", "levels")
            elif isinstance(levels, (set, frozenset)):
                levels = sorted(levels)
            if smoothing_mode is None:
                smoothing_mode = self.macro("", "smoothingMode")
            if smoothing_factor is None:
                smoothing_factor = self.macro("", "smoothingFactor")
            self.call_action("setContourConfiguration", levels, smoothing_mode, smoothing_factor)

    @staticmethod
    def _state(values):
        """The values of the properties, from the frontend values with the same keys as the paths the properties read."""
        colormap_enabled = values["isColormapEnabled"]
        return {
            "applied": values["isEnabled"],
            "levels": values["levels"],
            "smoothing_mode": SmoothingMode(values["smoothingMode"]),
            "smoothing_factor": values["smoothingFactor"],
            "dash_mode": ContourDashMode(values["dashMode"]),
            "thickness": values["thickness"],
            "color": None if colormap_enabled else rgba_hex(values["color"]),
            "colormap": Colormap(values["colormap"]) if colormap_enabled else None,
            "bias": values["colormapBias"],
            "contrast": values["colormapContrast"],
            "visible": values["isVisible"],
        }

    @property
    def applied(self) -> bool:
        """Whether contours have been applied.

        Contours are drawn only after they are applied, with :obj:`carta.contours.Contours.apply` or :obj:`carta.contours.Contours.plot`. Configure them again and apply them to change the contours which are drawn.

        Returns
        -------
        boolean
            Whether contours have been applied and not cleared.
        """
        return self.get_value("isEnabled")

    @property
    def levels(self) -> list[float]:
        """The configured contour levels.

        Returns
        -------
        list of floats
            The levels, in the unit of the image.
        """
        return self.get_value("levels")

    @property
    def smoothing_mode(self) -> SmoothingMode:
        """The smoothing mode.

        Returns
        -------
        a member of :obj:`carta.constants.SmoothingMode`
            The smoothing mode.
        """
        return SmoothingMode(self.get_value("smoothingMode"))

    @property
    def smoothing_factor(self) -> int:
        """The smoothing kernel size, in pixels.

        Returns
        -------
        integer
            The smoothing factor.
        """
        return self.get_value("smoothingFactor")

    @property
    def dash_mode(self) -> ContourDashMode:
        """The dash mode.

        Returns
        -------
        a member of :obj:`carta.constants.ContourDashMode`
            The dash mode.
        """
        return ContourDashMode(self.get_value("dashMode"))

    @property
    def thickness(self) -> float:
        """The contour line thickness, in pixels.

        Returns
        -------
        float
            The line thickness.
        """
        return self.get_value("thickness")

    @property
    def color(self) -> str | None:
        """The contour color, if one color is used.

        Returns
        -------
        string or None
            The color as a hex string, such as ``"#ff0000"``, or ``None`` if a colormap is used.
        """
        if self.get_value("isColormapEnabled"):
            return None
        return rgba_hex(self.get_value("color"))

    @property
    def colormap(self) -> Colormap | None:
        """The contour colormap, if a colormap is used.

        Returns
        -------
        a member of :obj:`carta.constants.Colormap` or None
            The colormap, or ``None`` if one color is used.
        """
        if not self.get_value("isColormapEnabled"):
            return None
        return Colormap(self.get_value("colormap"))

    @property
    def bias(self) -> float:
        """The bias of the contour colormap.

        Returns
        -------
        float
            The bias.
        """
        return self.get_value("colormapBias")

    @property
    def contrast(self) -> float:
        """The contrast of the contour colormap.

        Returns
        -------
        float
            The contrast.
        """
        return self.get_value("colormapContrast")

    @property
    def visible(self) -> bool:
        """Whether the contour is visible.

        Returns
        -------
        boolean
            Whether the contour is visible.
        """
        return self.get_value("isVisible")

    @validate(Constant(ContourDashMode))
    def set_dash_mode(self, dash_mode: ContourDashMode) -> None:
        """Set the contour dash mode.

        Parameters
        ----------
        dash_mode : {0}
            The dash mode.
        """
        self.call_action("setDashMode", dash_mode)

    @validate(Number(0.5, 10))
    def set_thickness(self, thickness: float) -> None:
        """Set the contour thickness.

        Parameters
        ----------
        thickness : {0}
            The thickness.
        """
        self.call_action("setThickness", thickness)

    @validate(Color())
    def set_color(self, color: str) -> None:
        """Set the contour color.

        This automatically disables use of the contour colormap.

        Parameters
        ----------
        color : {0}
            The color. The default is green.
        """
        self.call_action("setColor", color)
        self.call_action("setColormapEnabled", False)

    @validate(Constant(Colormap))
    def set_colormap(self, colormap: Colormap) -> None:
        """Set the contour colormap.

        This also automatically enables the colormap.

        Parameters
        ----------
        colormap : {0}
            The colormap. The default is :obj:`carta.constants.Colormap.VIRIDIS`.
        """
        self.call_action("setColormap", colormap)
        self.call_action("setColormapEnabled", True)

    # The same ranges as the GUI.
    @requires_any_argument()
    @validate(*all_optional(Number(-1, 1), Number(0, 3)))
    def set_bias_and_contrast(self, bias: float | None = None, contrast: float | None = None) -> None:
        """Set the contour bias and contrast.

        Parameters
        ----------
        bias : {0}
            The colormap bias. The initial value is ``0``.
        contrast : {1}
            The colormap contrast. The initial value is ``1``.
        """
        if bias is not None:
            self.call_action("setColormapBias", bias)
        if contrast is not None:
            self.call_action("setColormapContrast", contrast)

    def _start(self, settings: dict[str, Any], wait: bool, timeout: float | None) -> dict[float, int] | ScriptingJob:
        """Set the *settings* and draw in one request, so that no other script can change them in between."""
        state = self.session.call_action(
            "scripting.startContours", self.image.image_id, settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "contours",
            convert_result=lambda result: {level["level"]: level["vertices"] for level in result["levels"]},
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def apply(self, *, wait: Literal[True] = True, timeout: float | None = None) -> dict[float, int]: ...

    @overload
    def apply(self, *, wait: Literal[False], timeout: float | None = None) -> ScriptingJob: ...

    @overload
    def apply(self, *, wait: bool = True, timeout: float | None = None) -> dict[float, int] | ScriptingJob: ...

    @validate(Boolean(), NoneOr(Number.POSITIVE))
    def apply(self, *, wait: bool = True, timeout: float | None = None) -> dict[float, int] | ScriptingJob:
        """Apply the contours configuration, and wait until everything is drawn.

        Parameters
        ----------
        wait : {0}
            Whether to wait until all contours are drawn. The default is ``True``.
        timeout : {1}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        dict or :obj:`carta.jobs.ScriptingJob`
            The number of vertices of each level if *wait* is ``True``, otherwise the job. It is 0 for a level which no pixel reaches. Cancelling the job removes the contours.

        Raises
        ------
        CartaValidationFailed
            If the configuration is not valid.
        CartaActionFailed
            If the frontend cannot start, for example because an animation is playing.
        CartaJobFailed
            If the lines cannot be drawn, for example because the image was closed or set to another channel. The exception's ``reason`` says why.
        CartaJobTimeout
            If the lines are not drawn after *timeout* seconds.
        """
        return self._start({}, wait, timeout)

    @overload
    def plot(
        self,
        levels: Collection[float] | None = None,
        smoothing_mode: SmoothingMode | None = None,
        smoothing_factor: int | None = None,
        dash_mode: ContourDashMode | None = None,
        thickness: float | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        *,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> dict[float, int]: ...

    @overload
    def plot(
        self,
        levels: Collection[float] | None = None,
        smoothing_mode: SmoothingMode | None = None,
        smoothing_factor: int | None = None,
        dash_mode: ContourDashMode | None = None,
        thickness: float | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        *,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...

    @overload
    def plot(
        self,
        levels: Collection[float] | None = None,
        smoothing_mode: SmoothingMode | None = None,
        smoothing_factor: int | None = None,
        dash_mode: ContourDashMode | None = None,
        thickness: float | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        *,
        wait: bool = True,
        timeout: float | None = None,
    ) -> dict[float, int] | ScriptingJob: ...

    @requires_any_argument()
    @validate(
        *all_optional(*vargs(configure, set_dash_mode, set_thickness, set_color, set_colormap, set_bias_and_contrast)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def plot(
        self,
        levels: Collection[float] | None = None,
        smoothing_mode: SmoothingMode | None = None,
        smoothing_factor: int | None = None,
        dash_mode: ContourDashMode | None = None,
        thickness: float | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        *,
        wait: bool = True,
        timeout: float | None = None,
    ) -> dict[float, int] | ScriptingJob:
        """Configure contour levels, scaling, dash, and colour or colourmap; and apply contours; in a single step.

        If both a colour and a colourmap are provided, the colourmap will be visible.

        Parameters
        ----------
        levels : {0}
            The contour levels. This may be a numeric numpy array; e.g. the output of ``arange``. If this is unset, the current configured levels will be used.
        smoothing_mode : {1}
            The smoothing mode. If this is unset, the frontend default will be used.
        smoothing_factor : {2}
            The smoothing kernel size in pixels. If this is unset, the frontend default will be used.
        dash_mode : {3}
            The dash mode.
        thickness : {4}
            The thickness.
        color : {5}
            The color. The default is green.
        colormap : {6}
            The colormap. The default is :obj:`carta.constants.Colormap.VIRIDIS`.
        bias : {7}
            The colormap bias.
        contrast : {8}
            The colormap contrast.
        wait : {9}
            Whether to wait until all contours are drawn. The default is ``True``.
        timeout : {10}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        dict or :obj:`carta.jobs.ScriptingJob`
            The number of vertices of each level if *wait* is ``True``, otherwise the job. It is 0 for a level which no pixel reaches. Cancelling the job removes the contours.

        Raises
        ------
        CartaValidationFailed
            If the configuration is not valid.
        CartaActionFailed
            If the frontend cannot start, for example because an animation is playing.
        CartaJobFailed
            If the lines cannot be drawn, for example because the image was closed or set to another channel. The exception's ``reason`` says why.
        CartaJobTimeout
            If the lines are not drawn after *timeout* seconds.
        """
        settings = {
            "levels": sorted(levels) if isinstance(levels, set | frozenset) else levels,
            "smoothingMode": smoothing_mode,
            "smoothingFactor": smoothing_factor,
            "dashMode": dash_mode,
            "thickness": thickness,
            "color": color,
            "colormap": colormap,
            "colormapBias": bias,
            "colormapContrast": contrast,
        }
        return self._start({name: value for name, value in settings.items() if value is not None}, wait, timeout)

    def clear(self) -> None:
        """Clear the contours."""
        self.image.call_action("clearContours", True)

    @validate(Boolean())
    def set_visible(self, state: bool) -> None:
        """Set the contour visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        self.call_action("setVisible", state)

    def show(self) -> None:
        """Show the contours."""
        self.set_visible(True)

    def hide(self) -> None:
        """Hide the contours."""
        self.set_visible(False)
