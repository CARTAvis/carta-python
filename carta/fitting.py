"""This module provides the initial values and the results of fitting 2D Gaussians to an image.

:obj:`carta.image.Image.fit_gaussians` takes :obj:`carta.fitting.Gaussian` objects as initial values, and returns a :obj:`carta.fitting.ImageFit`. The result classes should not be instantiated directly.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Set
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .results import Mask, RegionShape, _origin, _plain_masks, _plain_shape, _polarization, _read, _region_shape
from .units import ANGLE, _is_finite, _is_number
from .util import CartaValidationFailed

if TYPE_CHECKING:
    from .constants import Polarization
    from .image import Image
    from .region import Region
    from ._typing import PhysicalValue

SOLVERS = ("Cholesky", "QR", "SVD")
"""The solvers which a fit can use, as the Image Fitting dialog names them."""

PARAMETERS = ("center_x", "center_y", "amplitude", "fwhm_x", "fwhm_y", "angle")
"""The parameters of a Gaussian, in the order of the backend. ``"center"`` and ``"fwhm"`` in :obj:`carta.fitting.Gaussian.fixed` stand for both of their parameters."""

_GROUPS = {"center": ("center_x", "center_y"), "fwhm": ("fwhm_x", "fwhm_y")}


def _number(value: Any) -> bool:
    """Whether a value is a finite number, such as a numpy number, but not a boolean."""
    return _is_number(value) and _is_finite(value)


def _pair(value: Any) -> tuple[Any, Any] | None:
    """The value as a tuple of two finite numbers, or ``None`` if it is not one. Sets are refused as unordered."""
    if isinstance(value, (str, bytes, Set)) or not isinstance(value, Iterable):
        return None
    try:
        pair = tuple(value)
    except TypeError:
        return None
    if len(pair) != 2 or not all(_number(v) for v in pair):
        return None
    return pair[0], pair[1]


@dataclass(frozen=True)
class Gaussian:
    """The initial values of one Gaussian component of a fit.

    Parameters
    ----------
    center : pair of numbers
        The center, as ``(x, y)`` pixel coordinates of the image.
    amplitude : number
        The amplitude, in the unit of the image.
    fwhm : pair of numbers
        The FWHM along *angle* and across it, in pixels. Both must be positive.
    angle : number, string or quantity
        The angle in the image, in degrees, counter-clockwise from the y axis. It is not a position angle on the sky if the image is rotated. A string with a unit, such as ``"30deg"``, or an astropy quantity is accepted too.
    fixed : collection of strings
        The parameters which keep their initial values, from :obj:`carta.fitting.PARAMETERS`. ``"center"`` and ``"fwhm"`` fix both coordinates. By default every parameter is fitted. They are stored as a sorted tuple, and the center and the FWHM as tuples, so components with the same values are equal whatever collections are given, and can be hashed.
    """

    center: tuple[float, float]
    amplitude: float
    fwhm: tuple[float, float]
    angle: PhysicalValue = 0
    fixed: Collection[str] = field(default=())

    def __post_init__(self):
        """Store the fixed parameters as a sorted tuple, and the center and the FWHM as tuples, so that equal components compare equal and can be hashed.

        Values which are not valid are kept as they are, so that the fit reports them.
        """
        for name in ("center", "fwhm"):
            value = getattr(self, name)
            # A set has no order, so it is not a pair, and stays as it is.
            if not isinstance(value, (str, bytes, Mapping, Set)):
                try:
                    if len(value) == 2:
                        object.__setattr__(self, name, tuple(value))
                except TypeError:
                    pass
        fixed = self.fixed
        if isinstance(fixed, Collection) and not isinstance(fixed, str) and all(isinstance(n, str) for n in fixed):
            object.__setattr__(self, "fixed", tuple(sorted(set(fixed))))

    def _settings(self, index: int) -> dict[str, Any]:
        """The component as the scripting store of the frontend reads it."""
        problems = []
        center, fwhm = _pair(self.center), _pair(self.fwhm)
        if center is None:
            problems.append("the center must be a pair of numbers")
        if not _number(self.amplitude):
            problems.append("the amplitude must be a number")
        if fwhm is None or min(fwhm) <= 0:
            problems.append("the FWHM must be a pair of positive numbers")
        angle = None
        if _is_number(self.angle) and not _is_finite(self.angle):
            problems.append("the angle must be finite")
        else:
            try:
                angle = ANGLE.value_in_unit(self.angle)
            except (TypeError, ValueError) as e:
                # The message says what is wrong, for example that strict units need a unit.
                message = re.sub(r"``(.*?)``", r"\1", str(e)).rstrip(".")
                problems.append(f"the angle is not valid: {message}")
        if isinstance(self.fixed, str) or not isinstance(self.fixed, Collection):
            problems.append("the fixed parameters must be a collection of names, such as {'center'}")
            fixed = set()
        else:
            fixed = set()
            for name in self.fixed:
                if name in _GROUPS:
                    fixed.update(_GROUPS[name])
                elif name in PARAMETERS:
                    fixed.add(name)
                else:
                    problems.append(
                        f"{name!r} is not a parameter: use {', '.join(repr(p) for p in ('center', 'fwhm') + PARAMETERS)}"
                    )
        if problems or center is None or fwhm is None:
            raise CartaValidationFailed(f"Gaussian {index} is not valid: {'; '.join(problems)}.")
        (x, y), (major, minor) = center, fwhm
        return {
            "center": {"x": float(x), "y": float(y)},
            "amplitude": float(self.amplitude),
            "fwhm": {"x": float(major), "y": float(minor)},
            "angle": angle,
            "fixed": [p in fixed for p in PARAMETERS],
        }


def _xy(value: Any) -> tuple[Any, Any]:
    return value["x"], value["y"]


def _point(value: Any) -> tuple[Any, Any] | None:
    return None if value is None else _xy(value)


@dataclass(frozen=True)
class GaussianErrors:
    """The errors of the fitted values of one Gaussian component. The errors of fixed parameters are 0, and an error which the backend cannot compute is ``None``.

    Attributes
    ----------
    center : pair of floats
        The error of the center, in pixels.
    amplitude : float or None
        The error of the amplitude.
    fwhm : pair of floats
        The errors of the FWHM along the angle and across it, in pixels.
    fwhm_arcsec : pair of floats or None
        The error of the FWHM in arcsec, or ``None`` if the image has no celestial coordinates. It follows from the errors of the values in pixels, as if these were independent.
    angle : float or None
        The error of the angle in the image, in degrees.
    pa : float or None
        The error of the position angle on the sky, in degrees, or ``None`` if the image has no celestial coordinates. It is at most 90, which means that the angle is not known, as for a circle.
    integrated_flux : float or None
        The error of the integrated flux, or ``None`` if the backend does not compute the flux.
    """

    center: tuple[float | None, float | None]
    amplitude: float | None
    fwhm: tuple[float | None, float | None]
    fwhm_arcsec: tuple[float | None, float | None] | None
    angle: float | None
    pa: float | None
    integrated_flux: float | None

    def to_dict(self) -> dict[str, Any]:
        """Return the errors as a dictionary of plain values."""
        return {
            "center": list(self.center),
            "amplitude": self.amplitude,
            "fwhm": list(self.fwhm),
            "fwhm_arcsec": None if self.fwhm_arcsec is None else list(self.fwhm_arcsec),
            "angle": self.angle,
            "pa": self.pa,
            "integrated_flux": self.integrated_flux,
        }


@dataclass(frozen=True)
class FittedGaussian:
    """The fitted values of one Gaussian component. A value which the backend cannot compute is ``None``.

    Attributes
    ----------
    center : pair of floats
        The center, as ``(x, y)`` pixel coordinates.
    center_world : pair of strings or None
        The center in world coordinates, in the system :obj:`carta.fitting.ImageFit.world_system`, formatted as the WCS overlay shows them, or ``None`` if the image has no celestial coordinates.
    amplitude : float or None
        The amplitude, in the unit of the image (:obj:`carta.fitting.ImageFit.unit`).
    fwhm : pair of floats
        The FWHM along *angle* and across it, in pixels. The first value can be the smaller one.
    angle : float or None
        The angle of the first axis of *fwhm* in the image, in degrees, counter-clockwise from the y axis, as CARTA uses it for regions.
    fwhm_arcsec : pair of floats or None
        The FWHM along the major and the minor axis on the sky, at the center of the component, in arcsec, or ``None`` if the image has no celestial coordinates.
    pa : float or None
        The position angle of the major axis on the sky, at the center of the component, in degrees from north to east, from 0 to below 180. North is the one of the coordinate system of *center_world*. It is ``None`` if the image has no celestial coordinates.
    integrated_flux : float or None
        The integrated flux, in :obj:`carta.fitting.ImageFit.flux_unit`, or ``None`` if the backend does not compute it. It computes it for images in Jy/beam and Jy/pixel.
    errors : :obj:`carta.fitting.GaussianErrors`
        The errors of the values.
    """

    center: tuple[float | None, float | None]
    center_world: tuple[str, str] | None
    amplitude: float | None
    fwhm: tuple[float | None, float | None]
    fwhm_arcsec: tuple[float | None, float | None] | None
    angle: float | None
    pa: float | None
    integrated_flux: float | None
    errors: GaussianErrors

    def to_dict(self) -> dict[str, Any]:
        """Return the component as a dictionary of plain values."""
        return {
            "center": list(self.center),
            "center_world": None if self.center_world is None else list(self.center_world),
            "amplitude": self.amplitude,
            "fwhm": list(self.fwhm),
            "fwhm_arcsec": None if self.fwhm_arcsec is None else list(self.fwhm_arcsec),
            "angle": self.angle,
            "pa": self.pa,
            "integrated_flux": self.integrated_flux,
            "errors": self.errors.to_dict(),
        }


def _component(component: Any, flux: Any) -> FittedGaussian:
    values, errors = component["values"], component["errors"]
    return FittedGaussian(
        center=_xy(values["center"]),
        center_world=_point(values["centerWorld"]),
        amplitude=values["amplitude"],
        fwhm=_xy(values["fwhm"]),
        fwhm_arcsec=_point(values["fwhmArcsec"]),
        angle=values["angle"],
        pa=values["pa"],
        integrated_flux=None if flux is None else flux["value"],
        errors=GaussianErrors(
            center=_xy(errors["center"]),
            amplitude=errors["amplitude"],
            fwhm=_xy(errors["fwhm"]),
            fwhm_arcsec=_point(errors["fwhmArcsec"]),
            angle=errors["angle"],
            pa=errors["pa"],
            integrated_flux=None if flux is None else flux["error"],
        ),
    )


@dataclass(frozen=True, eq=False)
class ImageFit:
    """The result of fitting 2D Gaussians to an image, in one channel.

    It is a sequence of the fitted components: ``len(fit)``, ``fit[0]`` and ``for component in fit`` work.

    Attributes
    ----------
    image_id : integer
        The ID of the fitted image.
    region_id : integer or None
        The ID of the fitted region, or ``None`` for the whole image.
    channel : integer
        The channel.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    components : list of :obj:`carta.fitting.FittedGaussian`
        The fitted components. The backend may fit fewer components than were asked for; :obj:`carta.fitting.ImageFit.message` then says so.
    offset : float or None
        The background offset, in the unit of the image.
    offset_error : float or None
        The error of the background offset. It is 0 if the offset was fixed.
    unit : string
        The unit of the amplitudes and of the offset, which is the unit of the image, such as ``"Jy/beam"``.
    flux_unit : string or None
        The unit of the integrated fluxes, such as ``"Jy"``, or ``None`` if the backend does not compute them.
    initial_values : list of :obj:`carta.fitting.Gaussian`
        The initial values which the fit started from, also when the backend chose them.
    model_image : :obj:`carta.image.Image` or None
        The model image, if one was asked for.
    residual_image : :obj:`carta.image.Image` or None
        The residual image, if one was asked for.
    log : string
        The log of the backend, as the Image Fitting dialog shows it.
    message : string or None
        The notes of the frontend and the backend on the fit, or ``None``.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    masks : tuple of :obj:`carta.results.Mask`
        The masks of the image which were used, at most one for each polarization.
    region_shape : :obj:`carta.results.RegionShape` or None
        The shape of the region which was used, or ``None`` for the whole image.
    world_system : string or None
        The coordinate system of the *center_world* of the components, such as ``"ICRS"``, or ``None`` if the image has no celestial coordinates.
    """

    image_id: int
    region_id: int | None
    channel: int
    polarization: Polarization | None
    components: list[FittedGaussian]
    offset: float | None
    offset_error: float | None
    unit: str
    flux_unit: str | None
    initial_values: list[Gaussian]
    model_image: Image | None
    residual_image: Image | None
    log: str
    message: str | None
    axis_indices: dict[str, int] = field(default_factory=dict)
    masks: tuple[Mask, ...] = ()
    region_shape: RegionShape | None = None
    world_system: str | None = None
    _image: Image | None = field(default=None, repr=False)

    @classmethod
    def _from_frontend(cls, result: Any, image_of: Callable[[int], Image]) -> ImageFit:
        def read(result):
            fluxes = result["integratedFlux"]
            components = result["components"]
            if fluxes and len(fluxes) != len(components):
                raise ValueError("the fluxes do not match the components")
            model, residual = result["modelImage"], result["residualImage"]
            return cls(
                image_id=result["fileId"],
                region_id=None if result["regionId"] == -1 else result["regionId"],
                channel=result["channel"],
                polarization=_polarization(result["stokes"]),
                components=[_component(c, fluxes[i] if fluxes else None) for i, c in enumerate(components)],
                offset=result["offset"]["value"],
                offset_error=result["offset"]["error"],
                unit=result["units"]["amplitude"],
                flux_unit=fluxes[0]["unit"] if fluxes else None,
                initial_values=[
                    Gaussian(_xy(value["center"]), value["amplitude"], _xy(value["fwhm"]), value["angle"])
                    for value in result["initialValues"]
                ],
                model_image=None if model is None else image_of(model),
                residual_image=None if residual is None else image_of(residual),
                log=result["log"],
                message=result["message"],
                **_origin(result),
                region_shape=_region_shape(result),
                world_system=result.get("worldSystem"),
                _image=image_of(result["fileId"]),
            )

        return _read("fit result", read, result)

    def show(self, name: str = "Fit") -> list[Region]:
        """Draw the fitted components on the image, each as an ellipse with the size of its FWHM.

        CARTA cannot rotate an ellipse on an image whose pixels are not square. There, a tilted ellipse is drawn as a polygon. If the image is matched to another one, the ellipses are converted to the pixels of that image, which owns the regions of both (see :obj:`carta.region.RegionSet.owner`).

        The ellipses are annotations, so the user can hide, change or delete them, and :obj:`carta.session.Session.remove_added` removes them. A component with a value which the backend could not compute is left out.

        Parameters
        ----------
        name : string
            The start of the name of each ellipse, such as ``"Fit 1"``.

        Returns
        -------
        list of :obj:`carta.region.Region`
            The ellipses, for example to change their color.

        Raises
        ------
        CartaValidationFailed
            If the fit does not come from a session, or if the image to which the fitted image is matched has no place for an ellipse.
        """
        from .region import Region

        if self._image is None:
            raise CartaValidationFailed("This fit has no image.")
        ellipses = []
        for i, component in enumerate(self.components, 1):
            values = [*component.center, *component.fwhm, component.angle]
            if any(value is None for value in values):
                continue
            x, y, along, across, angle = values
            ellipses.append(
                {
                    "center": {"x": x, "y": y},
                    "radii": {"x": along / 2, "y": across / 2},
                    "rotation": angle,
                    "name": f"{name} {i}",
                }
            )
        session = self._image.session
        added = session.call_action("scripting.addEllipses", self._image.image_id, ellipses)
        regions = self._image.regions
        return [Region._existing(region["regionType"], regions, region["regionId"]) for region in added]

    def __len__(self) -> int:
        """The number of fitted components."""
        return len(self.components)

    def __getitem__(self, index: int) -> FittedGaussian:
        """The fitted component with this index."""
        return self.components[index]

    def __iter__(self) -> Iterator[FittedGaussian]:
        """Iterate over the fitted components."""
        return iter(self.components)

    def to_dict(self) -> dict[str, Any]:
        """Return the result as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with the IDs of the model and residual images instead of image objects.
        """
        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "channel": self.channel,
            "polarization": None if self.polarization is None else self.polarization.name,
            "components": [c.to_dict() for c in self.components],
            "offset": self.offset,
            "offset_error": self.offset_error,
            "unit": self.unit,
            "flux_unit": self.flux_unit,
            "initial_values": [
                {"center": list(g.center), "amplitude": g.amplitude, "fwhm": list(g.fwhm), "angle": g.angle}
                for g in self.initial_values
            ],
            "model_image": None if self.model_image is None else self.model_image.image_id,
            "residual_image": None if self.residual_image is None else self.residual_image.image_id,
            "log": self.log,
            "message": self.message,
            "axis_indices": self.axis_indices,
            "masks": _plain_masks(self.masks),
            "region_shape": _plain_shape(self.region_shape),
            "world_system": self.world_system,
        }
