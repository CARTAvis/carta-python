"""This module contains functionality for making images from an image in the background, such as moment images and PV images.

The classes in this module should not be instantiated directly. When an image object is created, a moment images object and a PV images object are automatically created as properties.
"""

from __future__ import annotations

import numbers
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, overload

from .constants import (
    ImageType,
    Moment,
    MomentMask,
    Polarization,
    RegionType,
    SpectralSystem,
    SpectralType,
    SpectralUnit,
)
from .jobs import ScriptingJob, _scripting_job_id, finish
from .region import Region
from .results import Mask, _origin, _polarization, _polarization_name
from .util import CartaActionFailed, CartaBadResponse, CartaTimeout, CartaValidationFailed
from .validation import validate, Number, Constant, Boolean, IterableOf, NoneOr, InstanceOf, Union
from .view import View

if TYPE_CHECKING:
    from .image import Image
    from .session import Session

CLOSED_REGION_TYPES = (RegionType.RECTANGLE, RegionType.ELLIPSE, RegionType.ANNULUS, RegionType.POLYGON)
"""The region types that moments can be made over."""

LINE_REGION_TYPES = (RegionType.LINE, RegionType.POLYLINE)
"""The region types that a PV image can be made along."""

# These members exist to match the frontend contract, but using them for a
# spectral range through the wrapper is not supported yet.
UNSUPPORTED_SPECTRAL_TYPES = (SpectralType.CHANNEL, SpectralType.NATIVE)
UNSUPPORTED_SPECTRAL_UNITS = (
    SpectralUnit.M_SQUARE,
    SpectralUnit.MM_SQUARE,
    SpectralUnit.UM_SQUARE,
    SpectralUnit.NM_SQUARE,
    SpectralUnit.ANGSTROM_SQUARE,
)


def _image(session: Session, file_id: int) -> Image:
    """Return an image object for an open image.

    The class is looked up in the registry of view classes, because :obj:`carta.image` imports this module.
    """
    return View.view_class(ImageType.FRAME)(session, file_id)


CHANNEL_RANGE = Union(
    InstanceOf(range),
    IterableOf(Union(InstanceOf(numbers.Integral), description="an integer"), min_size=2, max_size=2),
    description="a range of consecutive channels, or a pair (first, last) in which last is included",
)
"""The validator of a channel range: a ``range`` of consecutive channels, or ``(first, last)`` with *last* included."""


def _channel_range(image: Image, channels: range | Sequence[int]) -> tuple[int, int]:
    """Return the first and last channel of a channel range, checked against the channels of *image*.

    *channels* is a ``range`` of consecutive channels, or ``(first, last)`` in which *last* is included. A reversed pair is refused, not swapped.
    """
    if isinstance(channels, range):
        if len(channels) == 0 or channels.step != 1:
            # The backend uses every channel from the first to the last.
            raise CartaValidationFailed(f"The channels must be a range of consecutive channels, not {channels}.")
        first, last = channels[0], channels[-1]
    else:
        if any(isinstance(c, bool) for c in channels):
            raise CartaValidationFailed(f"The channels must be channel numbers, not {channels!r}.")
        first, last = (int(c) for c in channels)
    if not 0 <= first <= last < image.depth:
        raise CartaValidationFailed(
            f"The channels from {first} to {last} are not a range of the {image.depth} channels of the image."
        )
    return first, last


def channel_settings(spectral_range, spectral_type, spectral_unit, spectral_system, channels):
    """Return the channel settings of a job, as the frontend reads them.

    This is an internal helper function which should not be used directly.

    Parameters
    ----------
    spectral_range : iterable of two numbers or None
        The first and last spectral value.
    spectral_type : :obj:`carta.constants.SpectralType` or None
        The spectral type of the values.
    spectral_unit : :obj:`carta.constants.SpectralUnit` or None
        The unit of the values.
    spectral_system : :obj:`carta.constants.SpectralSystem` or None
        The spectral system of the values.
    channels : iterable of two integers or None
        The first and last channel, as channel indices.

    Returns
    -------
    dict
        The settings. The dictionary is empty when neither a spectral range nor channels are given.

    Raises
    ------
    CartaValidationFailed
        If both a spectral range and channels are given, if a spectral type, unit or system is given without a spectral range, or if the unit is not a unit of the spectral type.
    """
    if spectral_range is not None and channels is not None:
        raise CartaValidationFailed("Give either a spectral range or channels, not both.")
    if spectral_range is None and (
        spectral_type is not None or spectral_unit is not None or spectral_system is not None
    ):
        raise CartaValidationFailed("A spectral type, unit or system needs a spectral range.")
    if channels is not None:
        first, last = channels
        return {"channels": {"min": first, "max": last}}
    if spectral_range is None:
        return {}
    first, last = spectral_range
    spectral = {"min": first, "max": last}
    if spectral_type is not None:
        spectral_type = SpectralType(spectral_type)
        if spectral_unit is not None and SpectralUnit(spectral_unit) not in spectral_type.units:
            raise CartaValidationFailed(f"{spectral_unit} is not a unit of the spectral type {spectral_type}.")
        spectral["type"] = spectral_type
    if spectral_unit is not None:
        spectral["unit"] = SpectralUnit(spectral_unit)
    if spectral_system is not None:
        spectral["system"] = SpectralSystem(spectral_system)
    return {"spectralRange": spectral}


def _range(value: dict[str, float]) -> tuple[Any, Any]:
    """Return a frontend ``{min, max}`` dictionary as a tuple."""
    return (value["min"], value["max"])


@dataclass(frozen=True)
class MomentSettings:
    """The settings that a moment job uses, after the frontend has filled in its defaults.

    The :obj:`carta.generation.GenerationJob.settings` of a moment job are this object. It should not be instantiated directly.

    Attributes
    ----------
    region_id : integer or None
        The ID of the region that the moments are made over, or ``None`` for the whole image.
    moments : tuple of :obj:`carta.constants.Moment`
        The moments that the job makes.
    channels : tuple of two integers
        The first and last channel, as channel indices. Spectral values are converted to channels.
    mask : :obj:`carta.constants.MomentMask`
        How the pixel range masks the cube.
    pixel_range : tuple of two numbers or None
        The pixel range of the mask, from low to high, or ``None`` when there is no mask.
    keep : boolean
        Whether the moment images made from the image before are kept.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    rest_frequency : float or None
        The rest frequency of the velocities, in Hz, or ``None`` if the image has none.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    masks : tuple of :obj:`carta.results.Mask`
        The masks of the image which were used, at most one for each polarization.
    """

    region_id: int | None
    moments: tuple[Moment, ...]
    channels: tuple[int, int]
    mask: MomentMask
    pixel_range: tuple[float, float] | None
    keep: bool
    polarization: Polarization | None = None
    rest_frequency: float | None = None
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)
    masks: tuple[Mask, ...] = ()

    @classmethod
    def _from_frontend(cls, request: dict[str, Any]) -> MomentSettings:
        mask = MomentMask(request["mask"])
        return cls(
            region_id=None if request["regionId"] == -1 else request["regionId"],
            moments=tuple(Moment(m) for m in request["moments"]),
            channels=_range(request["channelRange"]),
            mask=mask,
            pixel_range=None if mask == MomentMask.NONE else _range(request["pixelRange"]),
            keep=bool(request["keep"]),
            polarization=_polarization(request["stokes"]),
            rest_frequency=request["restFreq"],
            **_origin(request),
        )


@dataclass(frozen=True)
class PvSettings:
    """The settings that a PV job uses, after the frontend has filled in its defaults.

    The :obj:`carta.generation.GenerationJob.settings` of a PV job are this object. It should not be instantiated directly.

    Attributes
    ----------
    region_id : integer
        The ID of the line or polyline region that the PV image follows.
    width : integer
        The number of pixels that the cut is averaged over.
    channels : tuple of two integers or None
        The first and last channel, as channel indices, or ``None`` when all channels are used. Spectral values are converted to channels.
    reverse : boolean
        Whether the position axis is drawn vertically and the spectral axis horizontally.
    keep : boolean
        Whether the PV images made from the image before are kept.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    masks : tuple of :obj:`carta.results.Mask`
        The masks of the image which were used, at most one for each polarization.
    """

    region_id: int
    width: int
    channels: tuple[int, int] | None
    reverse: bool
    keep: bool
    polarization: Polarization | None = None
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)
    masks: tuple[Mask, ...] = ()

    @classmethod
    def _from_frontend(cls, request: dict[str, Any]) -> PvSettings:
        channel_range = request["channelRange"]
        return cls(
            region_id=request["regionId"],
            width=request["width"],
            channels=None if channel_range is None else _range(channel_range),
            reverse=bool(request["reverse"]),
            keep=bool(request["keep"]),
            polarization=_polarization(request["stokes"]),
            **_origin(request),
        )


class GenerationJob(ScriptingJob):
    """A job which makes images from an image, such as moment images.

    This class should not be instantiated directly. Methods such as :obj:`carta.generation.MomentImages.generate` return a job when they are called with ``wait=False``. It is a :obj:`carta.jobs.ScriptingJob`: read its status and progress, wait for it, or cancel it. :obj:`carta.generation.GenerationJob.cancel` also waits until the image can start another job.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session of the job.
    job_id : integer
        The ID of the job in the frontend.
    kind : string
        A short description of the images, such as ``"moment images"``, used in messages.
    convert_images : callable
        A function which converts the list of new images in the result of the job into the result of :obj:`carta.jobs.Job.wait`.
    settings_class : class
        :obj:`carta.generation.MomentSettings` or :obj:`carta.generation.PvSettings`, the form of :obj:`carta.generation.GenerationJob.settings`.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session of the job.
    """

    def __init__(
        self,
        session: Session,
        job_id: int,
        kind: str,
        convert_images: Callable[[list[dict[str, Any]]], Any],
        settings_class: type[MomentSettings] | type[PvSettings],
    ) -> None:
        self._settings_class = settings_class
        super().__init__(session, job_id, kind, convert_result=convert_images)

    @property
    def settings(self) -> MomentSettings | PvSettings | None:
        """The settings that the job uses, after the frontend has filled in its defaults.

        Use this to see the values that the job really uses, such as the default width of a PV image. The settings are the same while the job runs and after it ends.

        Returns
        -------
        :obj:`carta.generation.MomentSettings`, :obj:`carta.generation.PvSettings` or None
            The settings, in the form for this kind of job. ``None`` if the frontend does not give the settings.

        Raises
        ------
        CartaBadResponse
            If the frontend returns settings that this wrapper cannot read.
        """
        request = self.state().get("settings")
        if request is None:
            return None
        try:
            return self._settings_class._from_frontend(request)
        except (KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The frontend returned job settings that cannot be read: {request!r}.") from e

    @property
    def failed_moments(self) -> dict[Moment, str]:
        """The moments that could not be made, with the reason for each. The other moment images are made all the same.

        Returns
        -------
        dict of :obj:`carta.constants.Moment` to string
            The reasons. The dictionary is empty while the job runs, and for a PV image.

        Raises
        ------
        CartaBadResponse
            If the frontend returns failed moments that this wrapper cannot read.
        """
        result = self.state().get("result") or {}
        try:
            return {Moment(failed["moment"]): failed["error"] for failed in result.get("failedMoments") or ()}
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The frontend returned a job result that cannot be read: {result!r}.") from e

    @validate(Number.POSITIVE)
    def cancel(self, timeout: float = 60) -> None:
        """Cancel the job, and wait until its image is free again.

        The job is cancelled at once. The backend can take some time to stop, and until then the image cannot start another job of the same kind. This method waits for that, so that a new job can be started on the image as soon as it returns.

        Images that the backend still makes for the job are closed without being shown. Nothing is cancelled when the job has already ended. If the image was still busy with the job when it ended, this method waits for the image all the same.

        Parameters
        ----------
        timeout : {0}
            The number of seconds to wait for the image to be free. The default is ``60``.

        Raises
        ------
        CartaTimeout
            If the image is still busy after *timeout* seconds. The job is cancelled all the same.
        """
        if self._final_state is None:
            try:
                super().cancel()
            except CartaActionFailed as e:
                # The frontend forgets old jobs only after they have ended.
                if _is_unknown_job(e):
                    return
                raise
        elif not _is_image_busy(self._final_state.get("result")):
            # The image is never busy again once it is free, so the frontend is not asked.
            return
        end = time.monotonic() + timeout
        while self._image_busy():
            if time.monotonic() > end:
                raise CartaTimeout(
                    f"The {self.kind} job {self.job_id} was cancelled, but its image is still busy after {timeout} seconds. "
                    "Wait before starting another job on it."
                )
            time.sleep(0.2)

    def _image_busy(self) -> bool:
        """Whether the image of the job is still busy with it, read from the frontend.

        The state which the job keeps after it ends does not change, so the frontend is asked each time.
        """
        try:
            state = self._fetch_state()
        except CartaActionFailed as e:
            if _is_unknown_job(e):
                return False
            raise
        return isinstance(state, dict) and _is_image_busy(state.get("result"))


def _is_unknown_job(error: CartaActionFailed) -> bool:
    """Whether the frontend refused a request because it does not know the job."""
    return error.code == "ERROR_NOT_FOUND"


def _is_unknown_preview(error: CartaActionFailed) -> bool:
    """Whether the frontend refused a request because it does not know the PV preview."""
    return error.code == "ERROR_NOT_FOUND"


def _is_image_busy(result: Any) -> bool:
    """Whether the result of a job says that its image is still busy with it. A frontend which does not say so is not waited for."""
    return isinstance(result, dict) and bool(result.get("isImageBusy", False))


def _new_images(result: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return the new images in the result of an image generation job."""
    try:
        return list((result or {}).get("images") or [])
    except (AttributeError, TypeError) as e:
        raise CartaBadResponse(f"The frontend returned a job result that cannot be read: {result!r}.") from e


def _moment_images(session: Session, images: list[dict[str, Any]] | None) -> dict[Moment, Image]:
    """Return the moment images of a job by the moment which each image shows."""
    images = images or []
    try:
        if any("moment" not in image for image in images):
            raise CartaBadResponse("The frontend could not tell which moment each new image shows.")
        return {Moment(image["moment"]): _image(session, image["fileId"]) for image in images}
    except (KeyError, TypeError, ValueError) as e:
        raise CartaBadResponse(f"The frontend returned new images that cannot be read: {images!r}.") from e


class DerivedImages:
    """Base class for the images of one kind that are made from an image.

    This class should not be instantiated directly.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image that the images are made from.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image that the images are made from.
    session : :obj:`carta.session.Session`
        The session object associated with this object.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session

    def _check_region(self, region: Region, region_types: tuple[RegionType, ...], description: str) -> None:
        if region.region_type not in region_types:
            raise CartaValidationFailed(f"{description}, not a region of the type {region.region_type.name}.")
        # The frontend checks that the image has the region. An image that is spatially matched to another image shares the regions of that image.
        if region.session is not self.session:
            raise CartaValidationFailed("The region belongs to another session.")

    def _file_ids(self) -> list[int]:
        raise NotImplementedError  # pragma: no cover

    def _open_images(self, file_ids: list[int]) -> list[Image]:
        # The frontend keeps a closed image in the list of the image that it was made from.
        open_ids = set(self.session.get_value("frames", return_path="frameInfo.fileId"))
        return [_image(self.session, file_id) for file_id in file_ids if file_id in open_ids]

    def images(self) -> list[Image]:
        """Return the images of this kind made from this image that are still open.

        Returns
        -------
        list of :obj:`carta.image.Image`
            The images.
        """
        return self._open_images(self._file_ids())

    def close_all(self) -> None:
        """Close the images of this kind made from this image."""
        for image in self.images():
            image.close()


class MomentImages(DerivedImages):
    """Utility object for collecting image functions related to moment images.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image that the moment images are made from.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image that the moment images are made from.
    session : :obj:`carta.session.Session`
        The session object associated with this object.
    """

    def _file_ids(self) -> list[int]:
        return self.image.get_value("momentImages", return_path="frameInfo.fileId")

    @overload
    def generate(
        self,
        moments: Collection[Moment],
        region: Region | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        mask: MomentMask = MomentMask.NONE,
        pixel_range: Collection[float] | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> dict[Moment, Image]: ...
    @overload
    def generate(
        self,
        moments: Collection[Moment],
        region: Region | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        mask: MomentMask = MomentMask.NONE,
        pixel_range: Collection[float] | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> GenerationJob: ...
    @overload
    def generate(
        self,
        moments: Collection[Moment],
        region: Region | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        mask: MomentMask = MomentMask.NONE,
        pixel_range: Collection[float] | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> dict[Moment, Image] | GenerationJob: ...

    @validate(
        IterableOf(Constant(Moment), min_size=1, unordered=True),
        NoneOr(InstanceOf(Region)),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        NoneOr(Constant(SpectralType, exclude=UNSUPPORTED_SPECTRAL_TYPES)),
        NoneOr(Constant(SpectralUnit, exclude=UNSUPPORTED_SPECTRAL_UNITS)),
        NoneOr(Constant(SpectralSystem)),
        NoneOr(CHANNEL_RANGE),
        Constant(MomentMask),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        Boolean(),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def generate(
        self,
        moments: Collection[Moment],
        region: Region | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        mask: MomentMask = MomentMask.NONE,
        pixel_range: Collection[float] | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> dict[Moment, Image] | GenerationJob:
        """Make moment images of this image.

        By default this waits until the images are made, and returns them. A large cube can take minutes. With ``wait=False`` it returns a :obj:`carta.generation.GenerationJob` at once, which a script can wait for, or cancel, later.

        Give the channels either as spectral values with *spectral_range*, or as channel indices with *channels*. Give neither to use all channels. The spectral type, unit and system of the values default to those that the image shows. Giving them does not change what the image shows.

        Parameters
        ----------
        moments : {0}
            The moments to make.
        region : {1}
            A rectangle, ellipse, annulus or polygon region of this image, or of the image that it is spatially matched to. The moments are made over the region. The default is the whole image.
        spectral_range : {2}
            The first and last spectral value.
        spectral_type : {3}
            The spectral type of *spectral_range*. The default is the type that the image shows.
        spectral_unit : {4}
            The unit of *spectral_range*. The default is the unit that the image shows, when *spectral_type* is not given or is the type that the image shows. Otherwise the default is the first unit that the image supports for *spectral_type*.
        spectral_system : {5}
            The spectral system of *spectral_range*. The default is the system that the image shows.
        channels : {6}
            The channels, as a ``range`` of consecutive channels, such as ``range(10, 20)``, or as ``(first, last)``, in which *last* is included. They must be channels of the image, and *first* must not be after *last*.
        mask : {7}
            How *pixel_range* masks the cube. The default is no mask.
        pixel_range : {8}
            The pixel range of the mask, in the brightness unit of the image. It is needed when *mask* is set, and only then.
        keep : {9}
            Whether to keep the moment images made from this image before. The default is ``True``. With ``False``, the earlier moment images are closed when the job starts, as in the GUI. They stay closed if the job fails or is cancelled.
        polarization : {10}
            The polarization, stored or computed. The default is the polarization that the image shows.
        wait : {11}
            Whether to wait until the images are made. The default is ``True``.
        timeout : {12}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        dict of :obj:`carta.constants.Moment` to :obj:`carta.image.Image`, or :obj:`carta.generation.GenerationJob`
            The new images, by the moment which each image shows, if *wait* is ``True``. A moment that could not be made is left out, and the reason is logged as a warning; :obj:`carta.generation.GenerationJob.failed_moments` of the job gives it too. Otherwise the job, whose :obj:`carta.jobs.Job.wait` returns the images in the same form.

        Raises
        ------
        CartaValidationFailed
            If the region is not a rectangle, ellipse, annulus or polygon region of this session, if both *spectral_range* and *channels* are given, if the channels are not a range of channels of the image, or if only one of a mask and a pixel range is given.
        CartaActionFailed
            If the frontend cannot start the job, for example when this image has no such region, or already makes moment images.
        CartaJobFailed
            If the job fails.
        CartaJobCancelled
            If the job is cancelled, for example by the user in the GUI.
        CartaJobTimeout
            If the job is still running after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        CartaBadResponse
            If the frontend does not say which moment each new image shows, or returns new images that cannot be read. The new images are open all the same, and :meth:`carta.generation.MomentImages.images` lists them.
        """
        # Ask for each moment once. The images are returned by moment, so a second image of the same moment would be lost.
        if isinstance(moments, (set, frozenset)):
            moments = sorted(moments)
        settings = {"moments": list(dict.fromkeys(Moment(m) for m in moments)), "mask": mask, "keep": bool(keep)}
        if region is not None:
            self._check_region(
                region, CLOSED_REGION_TYPES, "Moments are made over a rectangle, ellipse, annulus or polygon region"
            )
            settings["regionId"] = region.region_id
        if mask != MomentMask.NONE and pixel_range is None:
            raise CartaValidationFailed("A mask needs a pixel range.")
        if mask == MomentMask.NONE and pixel_range is not None:
            raise CartaValidationFailed("A pixel range needs a mask.")
        if pixel_range is not None:
            first, last = pixel_range
            settings["pixelRange"] = {"min": first, "max": last}
        if channels is not None and spectral_range is None:
            channels = _channel_range(self.image, channels)
        settings.update(channel_settings(spectral_range, spectral_type, spectral_unit, spectral_system, channels))
        if polarization is not None:
            settings["stokes"] = _polarization_name(Polarization(polarization))
        session = self.session
        job_id = _scripting_job_id(
            session.call_action("scripting.startMoments", self.image.image_id, settings, response_expected=True)
        )
        job = GenerationJob(
            session,
            job_id,
            "moment images",
            lambda result: _moment_images(session, _new_images(result)),
            MomentSettings,
        )
        return finish(job, wait, timeout)


def _pv_image(session: Session, images: list[dict[str, Any]] | None) -> Image | None:
    """Return the PV image of a job, or ``None`` if the backend made none."""
    if not images:
        return None
    try:
        return _image(session, images[0]["fileId"])
    except (KeyError, TypeError) as e:
        raise CartaBadResponse(f"The frontend returned a new image that cannot be read: {images!r}.") from e


class PvImages(DerivedImages):
    """Utility object for collecting image functions related to PV images.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image that the PV images are made from.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image that the PV images are made from.
    session : :obj:`carta.session.Session`
        The session object associated with this object.
    """

    def _file_ids(self) -> list[int]:
        return self.image.get_value("pvImages", return_path="frameInfo.fileId")

    @overload
    def generate(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> Image | None: ...
    @overload
    def generate(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> GenerationJob: ...
    @overload
    def generate(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Image | None | GenerationJob: ...

    @validate(
        InstanceOf(Region),
        NoneOr(Number(1, 20, step=1)),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        NoneOr(Constant(SpectralType, exclude=UNSUPPORTED_SPECTRAL_TYPES)),
        NoneOr(Constant(SpectralUnit, exclude=UNSUPPORTED_SPECTRAL_UNITS)),
        NoneOr(Constant(SpectralSystem)),
        NoneOr(CHANNEL_RANGE),
        NoneOr(Boolean()),
        Boolean(),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def generate(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        keep: bool = True,
        *,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Image | None | GenerationJob:
        """Make a PV image of this image along a line or polyline region.

        The position axis of a line goes from its end point to its start point, and the offset is 0 at its center. That of a polyline goes the other way, from its first point to its last, and the distance is 0 at the first point. :obj:`carta.image.Image.spatial_profile` has the same direction.

        By default this waits until the image is made, and returns it. With ``wait=False`` it returns a :obj:`carta.generation.GenerationJob` at once, which a script can wait for, or cancel, later.

        Give the channels either as spectral values with *spectral_range*, or as channel indices with *channels*. Give neither to use all channels. The spectral type, unit and system of the values default to those that the image shows. Giving them does not change what the image shows.

        Parameters
        ----------
        line_region : {0}
            A line or polyline region of this image, or of the image that it is spatially matched to. The PV image follows this cut.
        width : {1}
            The number of pixels that the cut is averaged over. The default is the default of the GUI (``3`` at the time of writing). The ``width`` of the job's :obj:`carta.generation.GenerationJob.settings` shows the width that it uses.
        spectral_range : {2}
            The first and last spectral value.
        spectral_type : {3}
            The spectral type of *spectral_range*. The default is the type that the image shows.
        spectral_unit : {4}
            The unit of *spectral_range*. The default is the unit that the image shows, when *spectral_type* is not given or is the type that the image shows. Otherwise the default is the first unit that the image supports for *spectral_type*.
        spectral_system : {5}
            The spectral system of *spectral_range*. The default is the system that the image shows.
        channels : {6}
            The channels, as a ``range`` of consecutive channels, such as ``range(10, 20)``, or as ``(first, last)``, in which *last* is included. They must be channels of the image, and *first* must not be after *last*.
        reverse : {7}
            Whether to draw the position axis vertically and the spectral axis horizontally. The default follows the PV axes order in the user's preferences, as in the GUI. Give it to get the same result for every user.
        keep : {8}
            Whether to keep the PV images made from this image before. The default is ``True``. With ``False``, the earlier PV images are closed when the job starts, as in the GUI. They stay closed if the job fails or is cancelled.
        polarization : {9}
            The polarization, stored or computed. The default is the polarization that the image shows.
        wait : {10}
            Whether to wait until the image is made. The default is ``True``.
        timeout : {11}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.image.Image`, None or :obj:`carta.generation.GenerationJob`
            The new image, or ``None`` when the backend made no image, if *wait* is ``True``. Otherwise the job, whose :obj:`carta.jobs.Job.wait` returns the image in the same form.

        Raises
        ------
        CartaValidationFailed
            If the region is not a line or polyline region of this session, if both *spectral_range* and *channels* are given, or if the channels are not a range of channels of the image.
        CartaActionFailed
            If the frontend cannot start the job, for example when this image has no such region, or already makes a PV image.
        CartaJobFailed
            If the job fails.
        CartaJobCancelled
            If the job is cancelled, for example by the user in the GUI.
        CartaJobTimeout
            If the job is still running after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        CartaBadResponse
            If the frontend returns a new image that cannot be read. The image is open all the same, and :meth:`carta.generation.PvImages.images` lists it.
        """
        self._check_region(line_region, LINE_REGION_TYPES, "A PV image is made along a line or polyline region")
        # Leave out the settings that are not given, so that the frontend uses the same defaults as the GUI.
        settings: dict[str, Any] = {"regionId": line_region.region_id, "keep": bool(keep)}
        if width is not None:
            settings["width"] = width
        if reverse is not None:
            settings["reverse"] = bool(reverse)
        if channels is not None and spectral_range is None:
            channels = _channel_range(self.image, channels)
        settings.update(channel_settings(spectral_range, spectral_type, spectral_unit, spectral_system, channels))
        if polarization is not None:
            settings["stokes"] = _polarization_name(Polarization(polarization))
        session = self.session
        job_id = _scripting_job_id(
            session.call_action("scripting.startPv", self.image.image_id, settings, response_expected=True)
        )
        job = GenerationJob(
            session, job_id, "PV image", lambda result: _pv_image(session, _new_images(result)), PvSettings
        )
        return finish(job, wait, timeout)

    @overload
    def preview(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        *,
        region: Region | None = None,
        xy_rebin: int = 1,
        z_rebin: int = 1,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> PvPreview: ...
    @overload
    def preview(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        *,
        region: Region | None = None,
        xy_rebin: int = 1,
        z_rebin: int = 1,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def preview(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        *,
        region: Region | None = None,
        xy_rebin: int = 1,
        z_rebin: int = 1,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> PvPreview | ScriptingJob: ...

    @validate(
        InstanceOf(Region),
        NoneOr(Number(1, 20, step=1)),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        NoneOr(Constant(SpectralType, exclude=UNSUPPORTED_SPECTRAL_TYPES)),
        NoneOr(Constant(SpectralUnit, exclude=UNSUPPORTED_SPECTRAL_UNITS)),
        NoneOr(Constant(SpectralSystem)),
        NoneOr(CHANNEL_RANGE),
        NoneOr(Boolean()),
        NoneOr(InstanceOf(Region)),
        Number(min=1, step=1),
        Number(min=1, step=1),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def preview(
        self,
        line_region: Region,
        width: int | None = None,
        spectral_range: Collection[float] | None = None,
        spectral_type: SpectralType | None = None,
        spectral_unit: SpectralUnit | None = None,
        spectral_system: SpectralSystem | None = None,
        channels: range | Sequence[int] | None = None,
        reverse: bool | None = None,
        *,
        region: Region | None = None,
        xy_rebin: int = 1,
        z_rebin: int = 1,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> PvPreview | ScriptingJob:
        """Show a PV preview along a line or polyline region, as the Preview button of the PV generator does.

        A preview is a fast PV image which follows the line or polyline when it moves, for example with :obj:`carta.region.Region.set_control_points`, without making a new image. It is shown in a floating PV Preview Viewer; the PV generator widget is not opened, and the active image does not change. Use it to find a cut, then make the PV image with :obj:`carta.generation.PvImages.generate`. Look at it with :obj:`carta.session.Session.screenshot` with ``whole_window=True``.

        The parameters up to *reverse* are those of :obj:`carta.generation.PvImages.generate`.

        Parameters
        ----------
        line_region : {0}
            A line or polyline region of this image, or of the image that it is spatially matched to.
        width : {1}
            The number of pixels that the cut is averaged over. The default is the default of the GUI.
        spectral_range : {2}
            The first and last spectral value.
        spectral_type : {3}
            The spectral type of *spectral_range*. The default is the type that the image shows.
        spectral_unit : {4}
            The unit of *spectral_range*.
        spectral_system : {5}
            The spectral system of *spectral_range*.
        channels : {6}
            The channels, as a ``range`` of consecutive channels, such as ``range(10, 20)``, or as ``(first, last)``, in which *last* is included. They must be channels of the image, and *first* must not be after *last*.
        reverse : {7}
            Whether to draw the position axis vertically and the spectral axis horizontally. The default follows the user's preferences.
        region : {8}
            A rectangle region which limits the part of the cube that the preview reads, which makes it faster. The default is the whole image.
        xy_rebin : {9}
            How many pixels the preview bins in x and y. The default is 1.
        z_rebin : {10}
            How many channels the preview bins. The default is 1.
        polarization : {11}
            The polarization, stored or computed. The default is the polarization that the image shows.
        wait : {12}
            Whether to wait until the preview is shown. The default is ``True``.
        timeout : {13}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.generation.PvPreview` or :obj:`carta.jobs.ScriptingJob`
            The preview if *wait* is ``True``, otherwise the job. Cancelling the job while the preview is starting stops it. After the job is done, cancelling does nothing, so stop the preview with :obj:`carta.generation.PvPreview.stop`.

        Raises
        ------
        CartaValidationFailed
            If a region is not of the right type or belongs to another session, if both *spectral_range* and *channels* are given, or if the channels are not a range of channels of the image.
        CartaActionFailed
            If the frontend cannot start the preview, for example if the image is still starting another PV image or preview, or if the preview would read more data than the limit in the preferences (bin it or limit it with *region*).
        CartaJobFailed
            If the preview fails, for example if the image was closed.
        CartaJobTimeout
            If the preview is not shown after *timeout* seconds. The preview is still starting, and until it starts, the image refuses another preview. Wait for it with ``e.job.wait()``, or stop it with ``e.job.cancel()``; :obj:`carta.generation.PvImages.previews` also lists it, and :obj:`carta.generation.PvPreview.stop` stops it.
        """
        self._check_region(line_region, LINE_REGION_TYPES, "A PV preview is made along a line or polyline region")
        settings: dict[str, Any] = {"regionId": line_region.region_id, "xyRebin": xy_rebin, "zRebin": z_rebin}
        if region is not None:
            self._check_region(region, (RegionType.RECTANGLE,), "A PV preview is limited by a rectangle region")
            settings["previewRegionId"] = region.region_id
        if width is not None:
            settings["width"] = width
        if reverse is not None:
            settings["reverse"] = bool(reverse)
        if channels is not None and spectral_range is None:
            channels = _channel_range(self.image, channels)
        settings.update(channel_settings(spectral_range, spectral_type, spectral_unit, spectral_system, channels))
        if polarization is not None:
            settings["stokes"] = _polarization_name(Polarization(polarization))
        session = self.session
        state = session.call_action("scripting.startPvPreview", self.image.image_id, settings, response_expected=True)

        def convert(result: Any) -> PvPreview:
            try:
                return PvPreview(session, int(result["previewId"]))
            except (KeyError, TypeError, ValueError) as e:
                raise CartaBadResponse(f"The frontend returned a PV preview which cannot be read: {result!r}.") from e

        job = ScriptingJob(
            session, _scripting_job_id(state), "PV preview", convert_result=convert, delete_when_done=True
        )
        return finish(job, wait, timeout)

    def previews(self) -> list[PvPreview]:
        """The PV previews of this image which scripts started and have not stopped.

        This includes the previews which are still starting, and the previews whose viewer was closed.

        Returns
        -------
        list of :obj:`carta.generation.PvPreview`
            The previews.

        Raises
        ------
        CartaBadResponse
            If the frontend returns a list which cannot be read.
        """
        result = self.session.call_action("scripting.listPvPreviews", response_expected=True)
        try:
            return [PvPreview(self.session, int(p["previewId"])) for p in result if p["fileId"] == self.image.image_id]
        except (KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The frontend returned PV previews which cannot be read: {result!r}.") from e


class PvPreview:
    """A PV preview, which :obj:`carta.generation.PvImages.preview` starts.

    It is shown until :obj:`carta.generation.PvPreview.stop` stops it, or until the user closes its viewer or the image. A preview whose viewer or image was closed is no longer running, but it is listed by :obj:`carta.generation.PvImages.previews` until it is stopped. Used as a context manager, it stops when the block ends.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session.
    preview_id : integer
        The ID of the preview in the frontend.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session.
    preview_id : integer
        The ID of the preview in the frontend.
    """

    def __init__(self, session: Session, preview_id: int) -> None:
        self.session = session
        self.preview_id = preview_id

    def __repr__(self) -> str:
        """A representation with the preview ID."""
        return f"{self.__class__.__name__}(preview_id={self.preview_id})"

    def __eq__(self, other: object) -> bool:
        """Whether *other* is the same preview of the same session."""
        if not isinstance(other, PvPreview):
            return NotImplemented
        return other.session is self.session and other.preview_id == self.preview_id

    def __hash__(self) -> int:
        """A hash of the session and the preview ID."""
        return hash((id(self.session), self.preview_id))

    def __enter__(self) -> PvPreview:
        """Return the preview."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Stop the preview, unless it was already stopped."""
        try:
            self.stop()
        except CartaActionFailed as e:
            if not _is_unknown_preview(e):
                raise

    def describe(self) -> dict[str, Any]:
        """The state of the preview, as the frontend describes it.

        Returns
        -------
        dict
            The keys are ``previewId``, ``fileId``, ``regionId``, ``isRunning``, ``isUpdating``, ``updateCount`` (the number of preview images shown so far), ``width`` and ``height`` (the size of the preview image in pixels) and ``settings``.

        Raises
        ------
        CartaActionFailed
            If the preview was stopped. The ``code`` of the exception is ``"ERROR_NOT_FOUND"``.
        """
        return self.session.call_action("scripting.getPvPreview", self.preview_id, response_expected=True)

    @property
    def is_running(self) -> bool:
        """Whether the preview is shown. It is ``False`` after it was stopped, or after the user closed its viewer or the image."""
        try:
            return bool(self.describe()["isRunning"])
        except CartaActionFailed as e:
            if _is_unknown_preview(e):
                return False
            raise

    @property
    def size(self) -> tuple[int, int] | None:
        """The size of the preview image, as ``(width, height)`` in pixels, or ``None`` before it is shown and after it ended (for example after its viewer was closed)."""
        description = self.describe()
        if description["width"] is None:
            return None
        return description["width"], description["height"]

    @property
    def update_count(self) -> int:
        """The number of preview images shown so far, the first image included.

        Read it before moving the line, and pass it to :obj:`carta.generation.PvPreview.wait_for_update` as *after*.
        """
        return int(self.describe()["updateCount"])

    @validate(NoneOr(Number.POSITIVE), NoneOr(Number(min=0, step=1)))
    def wait_for_update(self, timeout: float | None = None, *, after: int | None = None) -> None:
        """Wait until the preview shows the current line, after the line moved.

        The preview counts as updating from the moment the line moves until the new preview image is shown, so this method waits for the move which was made before the call.

        To be sure that a new image was shown, read :obj:`carta.generation.PvPreview.update_count` before moving the line, and pass it as *after*. With *after*, this method waits until *timeout* if no new image comes: for example after a move to a line which is outside the image. Without a timeout it then waits forever, so give a timeout with *after*.

        A preview which is still starting is not running yet, but it is updating, so this method waits until its first image is shown. If the preview ends while this method waits, it stops with an error.

        Parameters
        ----------
        timeout : {0}
            The longest time to wait, in seconds. By default (``None``) there is no limit.
        after : {1}
            A value of :obj:`carta.generation.PvPreview.update_count` which was read earlier. If it is given, also wait until more preview images than this were shown.

        Raises
        ------
        CartaActionFailed
            If the preview is not running and not starting, because it was stopped, or because its viewer or image was closed.
        CartaTimeout
            If the preview is still updating after *timeout* seconds.
        """
        start = time.monotonic()
        while True:
            description = self.describe()
            if not description["isRunning"] and not description["isUpdating"]:
                raise CartaActionFailed(
                    f"The PV preview {self.preview_id} is not running: its viewer or its image was closed.",
                    path="scripting.getPvPreview",
                    parameters=(self.preview_id,),
                )
            if not description["isUpdating"] and (after is None or description["updateCount"] > after):
                return
            if timeout is not None and time.monotonic() - start > timeout:
                raise CartaTimeout(f"The PV preview {self.preview_id} was still updating after {timeout} seconds.")
            time.sleep(0.1)

    def stop(self) -> None:
        """Stop the preview and close its viewer. If the job which starts it is still running, the job is cancelled.

        Raises
        ------
        CartaActionFailed
            If the preview was already stopped.
        """
        self.session.call_action("scripting.stopPvPreview", self.preview_id)
