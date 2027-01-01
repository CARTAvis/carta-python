"""This module contains functionality for interacting with the vector overlay of an image. The class in this module should not be instantiated directly. When an image object is created, a vector overlay object is automatically created as a property."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, overload

from .units import ANGLE
from .jobs import ScriptingJob, _scripting_job_id, finish
from .util import logger, Macro, BasePathMixin, CartaValidationFailed, rgba_hex
from .constants import Colormap, VectorOverlaySource, Polarization, Auto
from .validation import (
    PhysicalQuantity,
    validate,
    NoneOr,
    Number,
    Color,
    Constant,
    Boolean,
    OneOf,
    all_optional,
    requires_any_argument,
    Union,
    vargs,
)

if TYPE_CHECKING:
    from ._typing import PhysicalValue
    from .image import Image


class VectorOverlay(BasePathMixin):
    """Utility object for collecting image functions related to the vector overlay.

    Parameters
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this vector overlay.

    Attributes
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this vector overlay.
    session : :obj:`carta.session.Session` object
        The session object associated with this vector overlay.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session
        self._base_path = f"{image._base_path}.vectorOverlayConfig"

    @staticmethod
    def _deduced(
        threshold_enabled: bool | None,
        threshold: float | None,
        debiasing: bool | None,
        q_error: float | None,
        u_error: float | None,
    ) -> tuple[bool | None, bool | None]:
        """Whether the threshold and the debiasing are on, which the values can say too."""
        # Boolean() also accepts numpy booleans, so send Python booleans to the frontend.
        threshold_enabled = (
            (None if threshold is None else True) if threshold_enabled is None else bool(threshold_enabled)
        )
        if (q_error is None) != (u_error is None):
            logger.warning("The Stokes Q error and Stokes U error must both be set to enable debiasing.")
            return threshold_enabled, False
        if debiasing is None:
            return threshold_enabled, None if q_error is None else True
        return threshold_enabled, bool(debiasing)

    @requires_any_argument()
    @validate(
        *all_optional(
            Constant(VectorOverlaySource),
            Constant(VectorOverlaySource),
            Number(min=1, step=1),
            Boolean(),
            Boolean(),
            Number(),
            OneOf(Polarization.I, Polarization.PLINEAR),
            Boolean(),
            Number(),
            Number(),
        )
    )
    def configure(
        self,
        *,
        angular_source: VectorOverlaySource | None = None,
        intensity_source: VectorOverlaySource | None = None,
        pixel_averaging: int | None = None,
        fractional_intensity: bool | None = None,
        threshold_enabled: bool | None = None,
        threshold: float | None = None,
        threshold_option: Polarization | None = None,
        debiasing: bool | None = None,
        q_error: float | None = None,
        u_error: float | None = None,
    ) -> None:
        """Configure vector overlay.

        All parameters are optional. For each option that is not provided, the value currently set in the frontend will be preserved. Initial frontend settings are noted below.

        All parameters are keyword-only.

        We deduce some boolean options. For example, providing an explicit threshold will automatically enable thresholding unless **threshold_enabled** is also explicitly set to ``False``. Providing both Stokes error values will automatically enable debiasing unless **debiasing** is explicitly set to ``False``.

        Parameters
        ----------
        angular_source : {0}
            The angular source. This is initially set to computed PA if the image contains Stokes information, otherwise to the current image.
        intensity_source : {1}
            The intensity source. This is initially set to computed PI if the image contains Stokes information, otherwise to the current image.
        pixel_averaging : {2}
            The pixel averaging width in pixels. Set this to ``1`` to disable pixel averaging. The initial value can be configured in the frontend preferences (the default is ``4``).
        fractional_intensity : {3}
            Enable fractional polarization intensity. The initial value can be configured in the frontend preferences. By default this is disabled and the absolute polarization intensity is used.
        threshold_enabled : {4}
            Enable threshold. Initially the threshold is disabled.
        threshold : {5}
            The threshold, in the unit of the image. The initial value is zero.
        threshold_option : {6}
            Select whether the threshold applies to Stokes I or computed linear polarization. If omitted, the current frontend setting is preserved.
        debiasing : {7}
            Enable debiasing. This is initially disabled.
        q_error : {8}
            The Stokes Q error, in the unit of the image. Set both this and ``u_error`` to enable debiasing. Initially set to zero.
        u_error : {9}
            The Stokes U error, in the unit of the image. Set both this and ``q_error`` to enable debiasing. Initially set to zero.
        """

        # Avoid doing a lot of needless work for a no-op
        args = (
            angular_source,
            intensity_source,
            pixel_averaging,
            fractional_intensity,
            threshold_enabled,
            threshold,
            threshold_option,
            debiasing,
            q_error,
            u_error,
        )
        if any(a is not None for a in args):
            fractional_intensity = None if fractional_intensity is None else bool(fractional_intensity)
            threshold_enabled, debiasing = self._deduced(threshold_enabled, threshold, debiasing, q_error, u_error)

            args = []

            for value, attr_name in (
                (angular_source, "angularSource"),
                (intensity_source, "intensitySource"),
                (pixel_averaging, "pixelAveraging"),
                (fractional_intensity, "isFractionalIntensity"),
                (threshold_enabled, "isThresholdEnabled"),
                (threshold, "threshold"),
                (debiasing, "isDebiasing"),
                (q_error, "qError"),
                (u_error, "uError"),
                (threshold_option, "thresholdOption"),
            ):
                if value is None:
                    args.append(self.macro("", attr_name))
                else:
                    args.append(value)

            self.call_action("setVectorOverlayConfiguration", *args)

    @staticmethod
    def _state(values):
        """The values of the properties, from the frontend values with the same keys as the paths the properties read."""
        colormap_enabled = values["isColormapEnabled"]
        return {
            "applied": values["isEnabled"],
            "angular_source": VectorOverlaySource(values["angularSource"]),
            "intensity_source": VectorOverlaySource(values["intensitySource"]),
            "pixel_averaging": values["pixelAveraging"],
            "fractional_intensity": values["isFractionalIntensity"],
            "threshold": values["threshold"] if values["isThresholdEnabled"] else None,
            "threshold_option": Polarization(values["thresholdOption"]),
            "debiasing": (values["qError"], values["uError"]) if values["isDebiasing"] else None,
            "intensity_range": tuple(
                Auto.AUTO if values[key] is None else values[key] for key in ("intensityMin", "intensityMax")
            ),
            "length_range": (values["lengthMin"], values["lengthMax"]),
            "rotation_offset": values["rotationOffset"],
            "thickness": values["thickness"],
            "color": None if colormap_enabled else rgba_hex(values["color"]),
            "colormap": Colormap(values["colormap"]) if colormap_enabled else None,
            "bias": values["colormapBias"],
            "contrast": values["colormapContrast"],
            "visible": values["isVisible"],
        }

    @property
    def applied(self) -> bool:
        """Whether the vector overlay has been applied.

        The vector overlay is drawn only after it is applied, with :obj:`carta.vector_overlay.VectorOverlay.apply` or :obj:`carta.vector_overlay.VectorOverlay.plot`.

        Returns
        -------
        boolean
            Whether the vector overlay has been applied and not cleared.
        """
        return self.get_value("isEnabled")

    @property
    def angular_source(self) -> VectorOverlaySource:
        """The angular source.

        Returns
        -------
        a member of :obj:`carta.constants.VectorOverlaySource`
            The angular source.
        """
        return VectorOverlaySource(self.get_value("angularSource"))

    @property
    def intensity_source(self) -> VectorOverlaySource:
        """The intensity source.

        Returns
        -------
        a member of :obj:`carta.constants.VectorOverlaySource`
            The intensity source.
        """
        return VectorOverlaySource(self.get_value("intensitySource"))

    @property
    def pixel_averaging(self) -> int:
        """The pixel averaging width, in pixels.

        Returns
        -------
        integer
            The width. ``1`` means no averaging.
        """
        return self.get_value("pixelAveraging")

    @property
    def fractional_intensity(self) -> bool:
        """Whether the fractional polarization intensity is used.

        Returns
        -------
        boolean
            Whether the fractional intensity is used.
        """
        return self.get_value("isFractionalIntensity")

    @property
    def threshold(self) -> float | None:
        """The threshold, if thresholding is enabled.

        Returns
        -------
        float or None
            The threshold, in the unit of the image, or ``None`` if thresholding is disabled.
        """
        return self.get_value("threshold") if self.get_value("isThresholdEnabled") else None

    @property
    def threshold_option(self) -> Polarization:
        """The polarization which the threshold applies to.

        Returns
        -------
        a member of :obj:`carta.constants.Polarization`
            ``Polarization.I`` or ``Polarization.PLINEAR``.
        """
        return Polarization(self.get_value("thresholdOption"))

    @property
    def debiasing(self) -> tuple[float, float] | None:
        """The Stokes Q and U errors, if debiasing is enabled.

        Returns
        -------
        tuple of two floats or None
            The Stokes Q and U errors, in the unit of the image, or ``None`` if debiasing is disabled.
        """
        if not self.get_value("isDebiasing"):
            return None
        return self.get_value("qError"), self.get_value("uError")

    @property
    def intensity_range(self) -> tuple[float | Auto, float | Auto]:
        """The intensity range.

        Returns
        -------
        tuple of two elements, each a float or :obj:`carta.constants.Auto.AUTO`
            The intensity minimum and maximum, in the unit of the image (or in percent with fractional intensity). Each is :obj:`carta.constants.Auto.AUTO` if the frontend calculates it automatically, so that the tuple can be passed back to :obj:`carta.vector_overlay.VectorOverlay.set_intensity_range`.
        """
        values = self.image.get_value("vectorOverlayConfig", return_path={"min": "intensityMin", "max": "intensityMax"})
        return tuple(Auto.AUTO if values[key] is None else values[key] for key in ("min", "max"))

    @property
    def length_range(self) -> tuple[float, float]:
        """The line length range, in pixels.

        Returns
        -------
        tuple of two floats
            The minimum and maximum line length.
        """
        return self.get_value("lengthMin"), self.get_value("lengthMax")

    @property
    def rotation_offset(self) -> float:
        """The rotation offset, in degrees.

        Returns
        -------
        float
            The rotation offset.
        """
        return self.get_value("rotationOffset")

    @property
    def thickness(self) -> float:
        """The vector overlay line thickness, in pixels.

        Returns
        -------
        float
            The line thickness.
        """
        return self.get_value("thickness")

    @property
    def color(self) -> str | None:
        """The vector overlay color, if one color is used.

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
        """The vector overlay colormap, if a colormap is used.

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
        """The bias of the vector overlay colormap.

        Returns
        -------
        float
            The bias.
        """
        return self.get_value("colormapBias")

    @property
    def contrast(self) -> float:
        """The contrast of the vector overlay colormap.

        Returns
        -------
        float
            The contrast.
        """
        return self.get_value("colormapContrast")

    @property
    def visible(self) -> bool:
        """Whether the vector overlay is visible.

        Returns
        -------
        boolean
            Whether the vector overlay is visible.
        """
        return self.get_value("isVisible")

    @validate(Number(0.5, 10))
    def set_thickness(self, thickness: float) -> None:
        """Set the vector overlay line thickness.

        Parameters
        ----------
        thickness : {0}
            The line thickness in pixels. The initial value is ``1``.
        """
        self.call_action("setThickness", thickness)

    @requires_any_argument()
    @validate(*all_optional(Union(Number(), Constant(Auto)), Union(Number(), Constant(Auto))))
    def set_intensity_range(
        self, intensity_min: float | Auto | None = None, intensity_max: float | Auto | None = None
    ) -> None:
        """Set the vector overlay intensity range.

        Parameters
        ----------
        intensity_min : {0}
            The minimum intensity, in the unit of the image (or in percent with fractional intensity). Use :obj:`carta.constants.Auto.AUTO` to clear the custom value and calculate it automatically.
        intensity_max : {1}
            The maximum intensity, in the unit of the image (or in percent with fractional intensity). Use :obj:`carta.constants.Auto.AUTO` to clear the custom value and calculate it automatically.
        """
        if intensity_min is not None or intensity_max is not None:
            if intensity_min is None:
                intensity_min = self.macro("", "intensityMin")
            elif intensity_min is Auto.AUTO:
                intensity_min = Macro.UNDEFINED

            if intensity_max is None:
                intensity_max = self.macro("", "intensityMax")
            elif intensity_max is Auto.AUTO:
                intensity_max = Macro.UNDEFINED

            self.call_action("setIntensityRange", intensity_min, intensity_max)

    @validate(Number(min=0), Number(min=0))
    def set_length_range(self, length_min: float, length_max: float) -> None:
        """Set the vector overlay length range.

        Parameters
        ----------
        length_min : {0}
            The minimum value of line length in pixels. The initial value is ``0``.
        length_max : {1}
            The maximum value of line length in pixels. It must not be smaller than *length_min*. The initial value is ``20``.

        Raises
        ------
        CartaValidationFailed
            If *length_min* is greater than *length_max*.
        """
        if length_min > length_max:
            raise CartaValidationFailed(
                f"The minimum length {length_min} is greater than the maximum length {length_max}."
            )
        self.call_action("setLengthRange", length_min, length_max)

    @validate(PhysicalQuantity(ANGLE))
    def set_rotation_offset(self, rotation_offset: PhysicalValue) -> None:
        """Set the vector overlay rotation offset.

        Parameters
        ----------
        rotation_offset : {0}
            The rotation offset in degrees. The initial value is ``0``.
        """
        self.call_action("setRotationOffset", ANGLE.value_in_unit(rotation_offset))

    @validate(Color())
    def set_color(self, color: str) -> None:
        """Set the vector overlay color.

        This automatically disables the colormap.

        Parameters
        ----------
        color : {0}
            The color. The initial value is ``#238551`` (a shade of green).
        """
        self.call_action("setColor", color)
        self.call_action("setColormapEnabled", False)

    @validate(Constant(Colormap))
    def set_colormap(self, colormap: Colormap) -> None:
        """Set the vector overlay colormap.

        This also automatically enables the colormap.

        Parameters
        ----------
        colormap : {0}
            The colormap. The initial value is :obj:`carta.constants.Colormap.VIRIDIS`.
        """
        self.call_action("setColormap", colormap)
        self.call_action("setColormapEnabled", True)

    # The same ranges as the GUI.
    @requires_any_argument()
    @validate(*all_optional(Number(-1, 1), Number(0, 3)))
    def set_bias_and_contrast(self, bias: float | None = None, contrast: float | None = None) -> None:
        """Set the vector overlay bias and contrast.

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

    def _start(self, settings: dict[str, Any], wait: bool, timeout: float | None) -> None | ScriptingJob:
        """Set the *settings* and draw in one request, so that no other script can change them in between."""
        state = self.session.call_action(
            "scripting.startVectorOverlay", self.image.image_id, settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "vector overlay",
            convert_result=lambda result: None,
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def apply(self, *, wait: Literal[True] = True, timeout: float | None = None) -> None: ...

    @overload
    def apply(self, *, wait: Literal[False], timeout: float | None = None) -> ScriptingJob: ...

    @overload
    def apply(self, *, wait: bool = True, timeout: float | None = None) -> None | ScriptingJob: ...

    @validate(Boolean(), NoneOr(Number.POSITIVE))
    def apply(self, *, wait: bool = True, timeout: float | None = None) -> None | ScriptingJob:
        """Apply the vector overlay configuration, and wait until everything is drawn.

        Parameters
        ----------
        wait : {0}
            Whether to wait until all vectors are drawn. The default is ``True``.
        timeout : {1}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        None or :obj:`carta.jobs.ScriptingJob`
            Nothing if *wait* is ``True``, otherwise the job. Cancelling the job removes the vector overlay.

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
        *,
        angular_source: VectorOverlaySource | None = None,
        intensity_source: VectorOverlaySource | None = None,
        pixel_averaging: int | None = None,
        fractional_intensity: bool | None = None,
        threshold_enabled: bool | None = None,
        threshold: float | None = None,
        threshold_option: Polarization | None = None,
        debiasing: bool | None = None,
        q_error: float | None = None,
        u_error: float | None = None,
        thickness: float | None = None,
        intensity_min: float | Auto | None = None,
        intensity_max: float | Auto | None = None,
        length_min: float | None = None,
        length_max: float | None = None,
        rotation_offset: PhysicalValue | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> None: ...

    @overload
    def plot(
        self,
        *,
        angular_source: VectorOverlaySource | None = None,
        intensity_source: VectorOverlaySource | None = None,
        pixel_averaging: int | None = None,
        fractional_intensity: bool | None = None,
        threshold_enabled: bool | None = None,
        threshold: float | None = None,
        threshold_option: Polarization | None = None,
        debiasing: bool | None = None,
        q_error: float | None = None,
        u_error: float | None = None,
        thickness: float | None = None,
        intensity_min: float | Auto | None = None,
        intensity_max: float | Auto | None = None,
        length_min: float | None = None,
        length_max: float | None = None,
        rotation_offset: PhysicalValue | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...

    @overload
    def plot(
        self,
        *,
        angular_source: VectorOverlaySource | None = None,
        intensity_source: VectorOverlaySource | None = None,
        pixel_averaging: int | None = None,
        fractional_intensity: bool | None = None,
        threshold_enabled: bool | None = None,
        threshold: float | None = None,
        threshold_option: Polarization | None = None,
        debiasing: bool | None = None,
        q_error: float | None = None,
        u_error: float | None = None,
        thickness: float | None = None,
        intensity_min: float | Auto | None = None,
        intensity_max: float | Auto | None = None,
        length_min: float | None = None,
        length_max: float | None = None,
        rotation_offset: PhysicalValue | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> None | ScriptingJob: ...

    @requires_any_argument()
    @validate(
        *all_optional(
            *configure.VARGS,
            *vargs(
                set_thickness,
                set_intensity_range,
                set_length_range,
                set_rotation_offset,
                set_color,
                set_colormap,
                set_bias_and_contrast,
            ),
        ),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def plot(
        self,
        *,
        angular_source: VectorOverlaySource | None = None,
        intensity_source: VectorOverlaySource | None = None,
        pixel_averaging: int | None = None,
        fractional_intensity: bool | None = None,
        threshold_enabled: bool | None = None,
        threshold: float | None = None,
        threshold_option: Polarization | None = None,
        debiasing: bool | None = None,
        q_error: float | None = None,
        u_error: float | None = None,
        thickness: float | None = None,
        intensity_min: float | Auto | None = None,
        intensity_max: float | Auto | None = None,
        length_min: float | None = None,
        length_max: float | None = None,
        rotation_offset: PhysicalValue | None = None,
        color: str | None = None,
        colormap: Colormap | None = None,
        bias: float | None = None,
        contrast: float | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> None | ScriptingJob:
        """Configure, style, and apply the vector overlay in a single step.

        If both a color and a colormap are provided, the colormap will be enabled. All parameters are keyword-only.

        Parameters
        ----------
        angular_source : {0}
            The angular source. This is initially set to computed PA if the image contains Stokes information, otherwise to the current image.
        intensity_source : {1}
            The intensity source. This is initially set to computed PI if the image contains Stokes information, otherwise to the current image.
        pixel_averaging : {2}
            The pixel averaging width in pixels. Set this to ``1`` to disable pixel averaging. The initial value can be configured in the frontend preferences (the default is ``4``).
        fractional_intensity : {3}
            Enable fractional polarization intensity. The initial value can be configured in the frontend preferences. By default this is disabled and the absolute polarization intensity is used.
        threshold_enabled : {4}
            Enable threshold. Initially the threshold is disabled.
        threshold : {5}
            The threshold, in the unit of the image. The initial value is zero.
        threshold_option : {6}
            Select whether the threshold applies to Stokes I or computed linear polarization. If omitted, the current frontend setting is preserved.
        debiasing : {7}
            Enable debiasing. This is initially disabled.
        q_error : {8}
            The Stokes Q error, in the unit of the image. Set both this and ``u_error`` to enable debiasing. Initially set to zero.
        u_error : {9}
            The Stokes U error, in the unit of the image. Set both this and ``q_error`` to enable debiasing. Initially set to zero.
        thickness : {10}
            The line thickness in pixels. The initial value is ``1``.
        intensity_min : {11}
            The minimum intensity, in the unit of the image (or in percent with fractional intensity). Use :obj:`carta.constants.Auto.AUTO` to clear the custom value and calculate it automatically.
        intensity_max : {12}
            The maximum intensity, in the unit of the image (or in percent with fractional intensity). Use :obj:`carta.constants.Auto.AUTO` to clear the custom value and calculate it automatically.
        length_min : {13}
            The minimum value of line length in pixels. The initial value is ``0``.
        length_max : {14}
            The maximum value of line length in pixels. The initial value is ``20``.
        rotation_offset : {15}
            The rotation offset in degrees. The initial value is ``0``.
        color : {16}
            The color. The initial value value is ``#238551`` (a shade of green).
        colormap : {17}
            The colormap. The initial value is :obj:`carta.constants.Colormap.VIRIDIS`.
        bias : {18}
            The colormap bias. The initial value is ``0``.
        contrast : {19}
            The colormap contrast. The initial value is ``1``.
        wait : {20}
            Whether to wait until all vectors are drawn. The default is ``True``.
        timeout : {21}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        None or :obj:`carta.jobs.ScriptingJob`
            Nothing if *wait* is ``True``, otherwise the job. Cancelling the job removes the vector overlay.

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
        threshold_enabled, debiasing = self._deduced(threshold_enabled, threshold, debiasing, q_error, u_error)
        if length_min is not None and length_max is not None and length_min > length_max:
            raise CartaValidationFailed(
                f"The minimum length {length_min} is greater than the maximum length {length_max}."
            )
        settings = {
            "angularSource": angular_source,
            "intensitySource": intensity_source,
            "pixelAveraging": pixel_averaging,
            "fractionalIntensity": None if fractional_intensity is None else bool(fractional_intensity),
            "isThresholdEnabled": threshold_enabled,
            "threshold": threshold,
            "thresholdOption": threshold_option,
            "isDebiasing": debiasing,
            "qError": q_error,
            "uError": u_error,
            "thickness": thickness,
            "lengthMin": length_min,
            "lengthMax": length_max,
            "rotationOffset": None if rotation_offset is None else ANGLE.value_in_unit(rotation_offset),
            "color": color,
            "colormap": colormap,
            "colormapBias": bias,
            "colormapContrast": contrast,
        }
        given: dict[str, Any] = {name: value for name, value in settings.items() if value is not None}
        for name, value in (("intensityMin", intensity_min), ("intensityMax", intensity_max)):
            if value is not None:
                given[name] = None if value is Auto.AUTO else value
        return self._start(given, wait, timeout)

    def clear(self) -> None:
        """Clear the vector overlay configuration."""
        self.image.call_action("clearVectorOverlay", True)

    @validate(Boolean())
    def set_visible(self, state: bool) -> None:
        """Set the vector overlay visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        self.call_action("setVisible", state)

    def show(self) -> None:
        """Show the vector overlay."""
        self.set_visible(True)

    def hide(self) -> None:
        """Hide the vector overlay."""
        self.set_visible(False)
