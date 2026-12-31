"""This module contains an image class which represents a single image open in the session.

Image objects should not be instantiated directly, and should only be created through methods on the :obj:`carta.session.Session` object.
"""

from __future__ import annotations

import copy
import math
import os
import posixpath
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, overload

from .constants import (
    CoordinateSystem,
    FileType,
    FrequencyUnit,
    ImageType,
    Polarization,
    RegionType,
    SpatialAxis,
    SpectralSystem,
    SpectralType,
    SpectralUnit,
    Statistic,
)
from ._paths import split_server_path
from .view import View, ViewBounds, _image_point
from .export import _check_output_file
from .util import (
    Macro,
    logger,
    cached,
    json_value,
    none_if_null,
    sub_values,
    BasePathMixin,
    CartaBadResponse,
    CartaJobTimeout,
    CartaScriptingException,
    CartaTimeout,
    CartaValidationFailed,
    Point as Pt,
)
from .units import (
    FREQUENCY,
    VELOCITY,
    WorldValue,
    _ASTROPY_FRAMES,
    _is_number,
    _astropy_frame,
    _system_name,
    angular_size_arcsec,
    format_world_degrees,
    frontend_world_degrees,
    is_skycoord,
    skycoord_degrees,
    world_value_degrees,
)
from .validation import (
    LocalPath,
    validate,
    Color,
    Number,
    Constant,
    Boolean,
    Evaluate,
    Attr,
    Attrs,
    OneOf,
    Size,
    NoneOr,
    IterableOf,
    Point,
    PhysicalQuantity,
    String,
    Coordinate,
    SkyCoordParameter,
    Union,
    InstanceOf,
    AxisValue,
)
from .axes import ImageAxis, _axes, _axis_indices, _axis_ranges, _axis_roles, _AxisValues
from .metadata import parse_header
from .spectral import SpectralAxis, _frequency_range, _nearest_channel
from .raster import Raster
from .contours import Contours
from .vector_overlay import VectorOverlay
from .wcs_overlay import ImageWCSOverlay
from . import scale_bar as _scale_bar
from .region import Region, RegionSet
from .jobs import ScriptingJob, _scripting_job_id, finish
from .fitting import SOLVERS, Gaussian, ImageFit
from .lines import LineList, _search
from .catalog import ImageCatalogs
from .results import (
    Histogram,
    Photometry,
    PixelValue,
    RegionStatistics,
    SpatialProfile,
    SpectralProfile,
    _PHOTOMETRY_METHODS,
    _aperture_settings,
    _polarization_name,
)
from .generation import CHANNEL_RANGE, MomentImages, PvImages, _channel_range

if TYPE_CHECKING:
    from astropy.coordinates import SkyCoord
    from astropy.units import Quantity

    from ._typing import AngleValue, CoordinateValue, PhysicalValue, WorldPointValue
    from .export import ExportResult
    from .scale_bar import ScaleBar
    from .session import Session


PHOTOMETRY_STATISTICS = (Statistic.MEAN, Statistic.MAX)
"""The statistics of a region which :obj:`carta.image.Image.photometry` can measure. The method ``"aperture"`` gives the sum and the flux density."""

_FREQUENCY_UNITS = ((FrequencyUnit.GHZ, 1e9), (FrequencyUnit.MHZ, 1e6), (FrequencyUnit.KHZ, 1e3))
"""The frequency units of the rest frequency field, with their factors to Hz, largest first."""


def _positive_frequency(value: PhysicalValue, name: str) -> float:
    """Convert a frequency to Hz, and refuse a value which is not positive."""
    hz = FREQUENCY.value_in_unit(value)
    if not hz > 0:
        raise CartaValidationFailed(f"The {name} must be a positive frequency, not {value!r}.")
    return hz


# These members exist to match the frontend contract, but setting them through
# the wrapper is not supported yet.
UNSUPPORTED_SPECTRAL_TYPES = (SpectralType.CHANNEL, SpectralType.NATIVE)
UNSUPPORTED_SPECTRAL_UNITS = (
    SpectralUnit.M_SQUARE,
    SpectralUnit.MM_SQUARE,
    SpectralUnit.UM_SQUARE,
    SpectralUnit.NM_SQUARE,
    SpectralUnit.ANGSTROM_SQUARE,
)


_AST_BAD_LIMIT = 1e300
"""Coordinates at least this large are AST's marker for an undefined position."""


class RestoringBeam(NamedTuple):
    """The restoring beam of an image, from the beam table of the image file."""

    major: float
    """The full width at half maximum of the major axis, in arcseconds."""
    minor: float
    """The full width at half maximum of the minor axis, in arcseconds."""
    position_angle: float
    """The position angle of the major axis, in degrees."""


class Mask(NamedTuple):
    """Which pixels of an image are masked. See :obj:`carta.image.Image.set_mask`."""

    min: float | None
    """The lower limit, in the unit of the image, or ``None`` for no limit. It belongs to the range."""
    max: float | None
    """The upper limit, in the unit of the image, or ``None`` for no limit. It belongs to the range."""
    hide: Literal["outside", "inside"]
    """Whether the pixels outside or inside the range are masked."""
    polarization: Polarization | None
    """The polarization which is masked, or ``None`` for an image without a polarization axis."""


def _shape_of(width: int, height: int, depth: int, num_polarizations: int, ndim: int) -> tuple[int, ...]:
    """The shape of an image, with the width last. The third axis can be that of the polarizations."""
    if ndim == 3 and depth == 1 and num_polarizations > 1:
        return (num_polarizations, height, width)
    return tuple(reversed([width, height, depth, num_polarizations][:ndim]))


def _masks_of(masks: list[dict[str, Any]], numbers: list[int], polarizations: list[int]) -> tuple[Mask, ...]:
    """Convert the masks of the frontend, which name a polarization by its number in the list of *numbers*."""
    names = dict(zip(numbers, polarizations))
    return tuple(
        Mask(
            mask.get("min"),
            mask.get("max"),
            "inside" if mask["isInsideHidden"] else "outside",
            Polarization(names[mask["stokes"]]) if mask["stokes"] in names else None,
        )
        for mask in masks
    )


class Image(View, BasePathMixin):
    """This object corresponds to an image open in a CARTA frontend session.

    This class should not be instantiated directly. Instead, use the session object's methods for opening new images or retrieving existing images.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session object associated with this image.
    image_id : integer
        The ID identifying this image within the session. This is a unique number which is not reused, not the index of the image within the list of currently open images.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session object associated with this image.
    image_id : integer
        The ID identifying this image within the session.
    raster : :obj:`carta.raster.Raster`
        Sub-object with functions related to the raster image.
    contours : :obj:`carta.contours.Contours`
        Sub-object with functions related to the contours.
    vectors : :obj:`carta.vector_overlay.VectorOverlay`
        Sub-object with functions related to the vector overlay.
    wcs :  :obj:`carta.wcs_overlay.ImageWCSOverlay`
        Sub-object with functions related to the WCS overlay.
    regions : :obj:`carta.region.RegionSet` object
        Functions for manipulating regions associated with this image.
    moments : :obj:`carta.generation.MomentImages` object
        Functions for making moment images of this image.
    pv : :obj:`carta.generation.PvImages` object
        Functions for making PV images of this image.
    catalogs : :obj:`carta.catalog.ImageCatalogs`
        Sub-object with functions related to catalogs.
    """

    VIEW_TYPE = ImageType.FRAME

    def __init__(self, session: Session, image_id: int) -> None:
        super().__init__(session)
        self.image_id = image_id

        self._base_path = f"frameMap[{image_id}]"
        self._frame = Macro("", self._base_path)

        # Sub-objects grouping related functions
        self.raster = Raster(self)
        self.contours = Contours(self)
        self.vectors = VectorOverlay(self)
        self.wcs = ImageWCSOverlay(self)
        self.regions = RegionSet(self)
        self.moments = MomentImages(self)
        self.pv = PvImages(self)
        self.catalogs = ImageCatalogs(self)

    @property
    def _stable_id(self):
        return self.image_id

    @property
    def _navigation_image(self):
        return self

    @classmethod
    def new(
        cls,
        session: Session,
        directory: str,
        file_name: str,
        hdu: str,
        append: bool,
        image_arithmetic: bool,
        make_active: bool = True,
        update_directory: bool = False,
        axes: Mapping[str, str | None] | None = None,
        axis_indices: Mapping[str, int] | None = None,
    ) -> Image:
        """Open or append a new image in the session and return an image object associated with it.

        This method should not be used directly. It is wrapped by :obj:`carta.session.Session.open_image`, :obj:`carta.session.Session.open_complex_image` and :obj:`carta.session.Session.open_lel_image`.

        Parameters
        ----------
        session : :obj:`carta.session.Session`
            The session object.
        directory : string
            The directory containing the image file or the base directory for the LEL arithmetic expression, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        file_name : string
            The name of the image file, or a LEL arithmetic expression.
        hdu : string
            The HDU to open.
        append : boolean
            Whether the image should be appended.
        image_arithmetic : boolean
            Whether the file name should be interpreted as a LEL expression.
        make_active : boolean
            Whether the image should be made active in the frontend. This only applies if an image is being appended. The default is ``True``.
        update_directory : boolean
            Whether the starting directory of the frontend file browser should be updated to the directory provided. The default is ``False``.
        axes : mapping of strings to strings
            Which axis of the file is used for what, as in :obj:`carta.session.Session.open_image`.
        axis_indices : mapping of strings to integers
            The indices on the axes with a slider, as in :obj:`carta.session.Session.open_image`.

        Returns
        -------
        :obj:`carta.image.Image`
            A new image object.
        """
        command = "appendFile" if append else "openFile"
        directory = session.resolve_file_path(directory)

        if axes or axis_indices:
            settings = {
                "append": append,
                "makeActive": make_active,
                "updateDirectory": update_directory,
                "axes": _axis_roles(axes or {}),
                "axisIndices": _axis_indices(axis_indices or {}),
            }
            image_id = session.call_action(
                "scripting.openImageWithAxes", directory, file_name, hdu, settings, return_path="fileId"
            )
            return cls(session, image_id)

        params = [directory, file_name, hdu, image_arithmetic]
        if append:
            params.append(make_active)
        params.append(update_directory)

        image_id = session.call_action(command, *params, return_path="frameInfo.fileId")
        return cls(session, image_id)

    def __repr__(self):
        """A representation with the image ID, and the file name if it is already cached. It sends no request to the frontend."""
        cached_name = getattr(self, "_cache", {}).get("file_name")
        name_part = f", file_name={cached_name!r}" if cached_name is not None else ""
        return f"{type(self).__name__}(image_id={self.image_id}{name_part})"

    # METADATA

    @property
    @cached
    def file_name(self) -> str:
        """The name of the image.

        Returns
        -------
        string
            The image name.
        """
        return self.get_value("frameInfo.fileInfo.name")

    @property
    @cached
    def directory(self) -> str:
        """The path to the directory containing the image.

        Returns
        -------
        string
            The directory path.
        """
        return self.get_value("frameInfo.directory")

    @cached
    def _header(self) -> dict[str, Any]:
        """The parsed header, which is cached and must not be changed."""
        raw_header = self.get_value("frameInfo.fileInfoExtended.headerEntries")
        return parse_header(raw_header)

    @property
    def header(self) -> dict[str, Any]:
        """The header of the image, parsed from the raw frontend data (see :obj:`carta.metadata.parse_header`).

        The header is read from the frontend once and then cached. Each call returns a new copy, so changing the returned dictionary does not change the cached header. Keep the result in a variable to read several values, instead of copying the header for each one.

        Returns
        -------
        dict of string to string, integer, float, boolean, ``None`` or list of strings
            The header of the image, with field names as keys.
        """
        return copy.deepcopy(self._header())

    @property
    @cached
    def shape(self) -> tuple[int, ...]:
        """The shape of the image.

        Returns
        -------
        tuple of integers
            The shape of the image; dimensions ordered with width last.

        """
        return _shape_of(self.width, self.height, self.depth, self.num_polarizations, self.ndim)

    @property
    @cached
    def width(self) -> int:
        """The width of the image in pixels.

        Returns
        -------
        integer
            The width.
        """
        return self.get_value("frameInfo.fileInfoExtended.width")

    @property
    @cached
    def height(self) -> int:
        """The height of the image in pixels.

        Returns
        -------
        integer
            The height.
        """
        return self.get_value("frameInfo.fileInfoExtended.height")

    @property
    @cached
    def depth(self) -> int:
        """The depth of the image.

        Returns
        -------
        integer
            The depth.
        """
        return self.get_value("frameInfo.fileInfoExtended.depth")

    @property
    @cached
    def num_polarizations(self) -> int:
        """The number of polarizations of the image, excluding computed polarizations.

        Returns
        -------
        integer
            The number of polarizations.
        """
        return self.get_value("frameInfo.fileInfoExtended.stokes")

    @property
    @cached
    def ndim(self) -> int:
        """The number of dimensions of the image.

        Returns
        -------
        integer
            The number of dimensions.
        """
        return self.get_value("frameInfo.fileInfoExtended.dimensions")

    @property
    @cached
    def polarizations(self) -> tuple[Polarization, ...]:
        """The available polarizations of the image.

        This includes Stokes parameters, correlations, and computed components.

        Returns
        -------
        tuple of members of :obj:`carta.constants.Polarization`
            The available polarizations.
        """
        return tuple(Polarization(p) for p in self.get_value("polarizations"))

    @property
    def unit(self) -> str | None:
        """The unit of the pixel values for the current polarization.

        This is the unit of :obj:`carta.raster.Raster.clip` and :obj:`carta.contours.Contours.levels`. Computed polarizations have their own units, such as ``"degree"`` for the polarization angle.

        Returns
        -------
        string or None
            The unit, or ``None`` if the image has none.
        """
        return self.get_value("requiredUnit") or None

    @property
    def restoring_beam(self) -> RestoringBeam | None:
        """The restoring beam for the current channel and polarization.

        An image with one beam per channel gives the beam of the current channel. This is the beam size from the image file. How the beam is drawn is set with ``image.wcs.beam``.

        Returns
        -------
        :obj:`carta.image.RestoringBeam` or None
            The beam, or ``None`` if the image has no beam or no spatial axes in arcseconds, as in a PV image.
        """
        beam = none_if_null(
            lambda: self.get_value(
                "beamProperties", return_path={"major": "majorAxis", "minor": "minorAxis", "position_angle": "angle"}
            )
        )
        return None if beam is None else RestoringBeam(**beam)

    @property
    def rest_frequency(self) -> float | None:
        """The rest frequency, in Hz.

        This is the rest frequency used to convert between frequencies and velocities. It is the value in the image header unless it was changed, for example in the GUI.

        Returns
        -------
        float or None
            The rest frequency, or ``None`` if the image header has none and none was set.
        """
        return self.get_value("restFreqStore.restFreqInHz")

    # STATE

    def describe(self) -> dict[str, Any]:
        """The current state of the image, in one dictionary.

        The keys are the names of the properties of the image, such as ``"channel"``, ``"zoom_level"`` and ``"is_active"``, and of its :obj:`carta.image.Image.raster`, :obj:`carta.image.Image.contours` and :obj:`carta.image.Image.vectors` objects, which are nested under ``"raster"``, ``"contours"`` and ``"vectors"``. The values are those of the properties, converted to plain JSON values: an enum member becomes its name, such as ``"LOG"`` for :obj:`carta.constants.Scaling.LOG`, a named tuple becomes a dictionary, and other tuples become lists.

        Some properties are left out: the header, the lists of polarizations and of supported spectral values, the spectral axis with the value of each channel, the axes of the file (see :obj:`carta.image.Image.axes`), and the sizes which ``"shape"`` already gives (``width``, ``height``, ``depth``, ``num_polarizations`` and ``ndim``).

        ``"regions"`` lists the regions and annotations, those which are selected first, and at most 100 of them; ``"num_regions"`` is their number, and ``"selected_regions"`` has the IDs of those which the user or a script has selected. Images which are spatially matched have the same regions, in the pixels of the spatial reference; ``"regions_shared_with"`` has the IDs of the other images.

        This reads the state in three requests, so a view which is opened or closed between them can give a ``"view_index"`` of ``None``.

        Returns
        -------
        dict
            The state of the image.

        Raises
        ------
        CartaBadID
            If the image is no longer open.
        """
        frame = self.session._frame_states(self.image_id)
        regions = self.session._script_state(True)["regions"].get(self.image_id, {})
        return json_value({**self._state(frame, self.session._app_state()), **regions})

    @staticmethod
    def _state(frame, app):
        """The values of the properties of an image, from the values read by :obj:`carta.session.Session._frame_states` and :obj:`carta.session.Session._app_state`."""
        image_id = frame["frameInfo.fileId"]
        ndim = frame["frameInfo.fileInfoExtended.dimensions"]
        sizes = [frame[f"frameInfo.fileInfoExtended.{key}"] for key in ("width", "height", "depth", "stokes")]
        polarization = frame["requiredPolarization"]
        spectral_system = frame["spectralSystem"]
        spectral_type = frame["spectralType"]
        spectral_unit = frame["spectralUnit"]
        reference_zoom = frame["spatialReference.zoomLevel"]
        bounds = frame["requiredFrameView"]
        beam = frame["beamProperties.majorAxis"]
        offset_center = frame["offsetCenter"]
        active = app["active_view"]

        state = {
            "image_id": image_id,
            "view_index": app["view_indices"].get((ImageType.FRAME, image_id)),
            "file_name": frame["frameInfo.fileInfo.name"],
            "directory": frame["frameInfo.directory"],
            "shape": list(_shape_of(*sizes, ndim)),
            "unit": frame["requiredUnit"] or None,
            "restoring_beam": None
            if beam is None
            else RestoringBeam(beam, frame["beamProperties.minorAxis"], frame["beamProperties.angle"]),
            "rest_frequency": frame["restFreqStore.restFreqInHz"],
            "is_active": active == (ImageType.FRAME, image_id),
            "channel": frame["requiredChannel"],
            "polarization": None if polarization is None else Polarization(polarization),
            "spectral_system": SpectralSystem(spectral_system) if spectral_system else None,
            "spectral_coordinate": (
                (SpectralType(spectral_type), SpectralUnit(spectral_unit) if spectral_unit else None)
                if spectral_type
                else None
            ),
            "valid_wcs": frame["isValidWcs"],
            "is_pv": frame["isPVImage"],
            "masks": _masks_of(frame["masks"], frame["stokesNumbers"], frame["polarizations"]),
            "center": (frame["center"]["x"], frame["center"]["y"]),
            "zoom_level": frame["zoomLevel"] if reference_zoom is None else reference_zoom,
            "view_bounds": ViewBounds(bounds["xMin"], bounds["xMax"], bounds["yMin"], bounds["yMax"]),
            "offset_coordinates": frame["isOffsetCoord"],
            "offset_center": (offset_center["x"], offset_center["y"])
            if frame["isOffsetCoord"] and offset_center is not None
            else None,
        }
        for name, path, reference in (
            ("spatial", "spatialReference", app["spatial_reference"]),
            ("spectral", "spectralReference", app["spectral_reference"]),
            ("raster_scaling", "rasterScalingReference", app["raster_scaling_reference"]),
        ):
            is_reference = reference == image_id
            state[f"is_{name}_reference"] = is_reference
            state[f"{name}_matching"] = is_reference or frame[f"{path}.frameInfo.fileId"] is not None

        state["raster"] = Raster._state(sub_values(frame, "renderConfig."))
        state["contours"] = Contours._state(sub_values(frame, "contourConfig."))
        state["vectors"] = VectorOverlay._state(sub_values(frame, "vectorOverlayConfig."))
        return state

    # SELECTION

    def make_spatial_reference(self) -> None:
        """Make this image the spatial reference."""
        self.session.call_action("setSpatialReference", self._frame, False)

    @validate(Boolean())
    def set_spatial_matching(self, state: bool) -> None:
        """Enable or disable spatial matching.

        Parameters
        ----------
        state : boolean
            The desired spatial matching state.
        """
        self.session.call_action("setSpatialMatchingEnabled", self._frame, state)

    def make_spectral_reference(self) -> None:
        """Make this image the spectral reference."""
        self.session.call_action("setSpectralReference", self._frame)

    @validate(Boolean())
    def set_spectral_matching(self, state: bool) -> None:
        """Enable or disable spectral matching.

        Parameters
        ----------
        state : boolean
            The desired spectral matching state.
        """
        self.session.call_action("setSpectralMatchingEnabled", self._frame, state)

    @validate(Boolean())
    def set_cube_matching(self, state: bool) -> None:
        """Enable or disable spatial and spectral matching.

        Parameters
        ----------
        state : boolean
            The desired spatial and spectral matching state.
        """
        self.set_spatial_matching(state)
        self.set_spectral_matching(state)

    def make_raster_scaling_reference(self) -> None:
        """Make this image the raster scaling reference."""
        self.session.call_action("setRasterScalingReference", self._frame)

    @validate(Boolean())
    def set_raster_scaling_matching(self, state: bool) -> None:
        """Enable or disable raster scaling matching.

        If the images have different units, such as Jy/beam and K, the clip range is converted. If one of them has no unit, both use the same numbers.

        Parameters
        ----------
        state : boolean
            The desired raster scaling matching state.

        Raises
        ------
        CartaActionFailed
            If the units of this image and of the raster scaling reference cannot be converted. The ``reason`` is ``"no_unit_conversion"``.
        """
        self.session.call_action("setRasterScalingMatchingEnabled", self._frame, state)

    @property
    def is_spatial_reference(self) -> bool:
        """Whether this image is the spatial reference.

        Returns
        -------
        boolean
            Whether this image is the spatial reference.
        """
        reference = self.session.spatial_reference
        return reference is not None and reference.image_id == self.image_id

    @property
    def spatial_matching(self) -> bool:
        """Whether this image is spatially matched.

        This is true if the image follows the spatial reference, or is the spatial reference. :obj:`carta.image.Image.set_spatial_matching` can fail without an error, for example if no transformation to the reference is found, so this shows whether it took effect.

        Returns
        -------
        boolean
            Whether this image is spatially matched.
        """
        if none_if_null(lambda: self.get_value("spatialReference", return_path="frameInfo.fileId")) is not None:
            return True
        return self.is_spatial_reference

    @property
    def is_spectral_reference(self) -> bool:
        """Whether this image is the spectral reference.

        Returns
        -------
        boolean
            Whether this image is the spectral reference.
        """
        reference = self.session.spectral_reference
        return reference is not None and reference.image_id == self.image_id

    @property
    def spectral_matching(self) -> bool:
        """Whether this image is spectrally matched.

        This is true if the image follows the spectral reference, or is the spectral reference.

        Returns
        -------
        boolean
            Whether this image is spectrally matched.
        """
        if none_if_null(lambda: self.get_value("spectralReference", return_path="frameInfo.fileId")) is not None:
            return True
        return self.is_spectral_reference

    @property
    def is_raster_scaling_reference(self) -> bool:
        """Whether this image is the raster scaling reference.

        Returns
        -------
        boolean
            Whether this image is the raster scaling reference.
        """
        reference = self.session.raster_scaling_reference
        return reference is not None and reference.image_id == self.image_id

    @property
    def raster_scaling_matching(self) -> bool:
        """Whether the raster scaling of this image is matched.

        This is true if the image follows the raster scaling reference, or is the raster scaling reference.

        Returns
        -------
        boolean
            Whether the raster scaling of this image is matched.
        """
        if none_if_null(lambda: self.get_value("rasterScalingReference", return_path="frameInfo.fileId")) is not None:
            return True
        return self.is_raster_scaling_reference

    # OFFSET COORDINATES

    @property
    def offset_coordinates(self) -> bool:
        """Whether the axes show offsets from a center instead of world coordinates.

        Returns
        -------
        boolean
            Whether offset coordinates are shown.
        """
        return self.get_value("isOffsetCoord")

    @property
    def offset_center(self) -> tuple[float, float] | None:
        """The center of the offset coordinates.

        Returns
        -------
        tuple of two floats or None
            The center, in image coordinates (pixels), or ``None`` if offset coordinates are not shown.
        """
        offset = self.session.get_value(f"frameMap[{self.image_id}]", return_path=["isOffsetCoord", "offsetCenter?"])
        center = offset["offsetCenter"]
        return (center["x"], center["y"]) if offset["isOffsetCoord"] and center is not None else None

    @validate(Boolean(), NoneOr(Union(Coordinate(), SkyCoordParameter())), NoneOr(Coordinate()))
    def set_offset_coordinates(
        self,
        enabled: bool = True,
        x: CoordinateValue | SkyCoord | None = None,
        y: CoordinateValue | None = None,
    ) -> None:
        """Show offsets from a center on the axes, such as arcseconds from a source, or show world coordinates again.

        This works like the offset switch in the GUI. Images which are spatially matched share the setting and the center.

        The center is given like the position of :obj:`carta.view.View.set_center`: numbers are image coordinates, in pixels, and world coordinates can be strings with a unit, :obj:`carta.units.WorldValue` objects or astropy angle quantities, or a single astropy ``SkyCoord`` as *x*. Without a center, the previous center is kept, and the first time the center of the view is used, as in the GUI.

        Parameters
        ----------
        enabled : {0}
            Whether to show offset coordinates. The default is ``True``.
        x : {1}
            The X position of the center, or a ``SkyCoord``.
        y : {2}
            The Y position of the center. Omit it if *x* is a ``SkyCoord``.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information, or is a PV, UV or swapped-axis image (the GUI also disables offset coordinates for these); if a center is given with *enabled* set to ``False``; or if the center is not on the sky, or invalid as for :obj:`carta.view.View.set_center`.
        CartaActionFailed
            If no center is given, and the previous center or the center of the view is not on the sky. Then move the view, or give a center.
        """
        if not enabled and (x is not None or y is not None):
            raise CartaValidationFailed("A center can only be given when offset coordinates are enabled.")
        settings: dict[str, Any] = {"isShown": bool(enabled)}
        if x is not None or y is not None:
            center = _image_point(lambda: self, x, y, "set_offset_coordinates")
            settings["center"] = {"x": center[0], "y": center[1]}
        self.session.call_action("scripting.setOffsetCoordinates", self.image_id, settings)

    # SCALE BAR

    @validate(
        NoneOr(_scale_bar.ScaleBarLength()),
        NoneOr(OneOf(*_scale_bar.CORNERS)),
        NoneOr(String()),
        NoneOr(PhysicalQuantity(_scale_bar.DISTANCE)),
        NoneOr(Color()),
        NoneOr(Number(0.5, 10)),
        NoneOr(Number(6, 40)),
    )
    def add_scale_bar(
        self,
        length: str | Quantity | None = None,
        *,
        corner: Literal["bottom-left", "bottom-right", "top-left", "top-right"] | None = None,
        label: str | None = None,
        distance: PhysicalValue | None = None,
        color: str | None = None,
        line_width: float | None = None,
        font_size: float | None = None,
    ) -> ScaleBar:
        """Show a scale bar in a corner of the view.

        An image has one scale bar, so another call changes it. The bar stays in its corner when the image is panned, and its length on the screen follows the zoom level. It is also in the pictures which are saved.

        The length on the screen comes from the pixel scale of the image at its reference pixel. For a wide field, the scale at the bar can differ from it.

        Parameters
        ----------
        length : {0}
            The length. By default, a round length which fits the view and changes with the zoom level: an angle, or a physical length if a distance is given.
        corner : {1}
            The corner of the view. By default, it stays where it is, at first in the corner which the user prefers.
        label : {2}
            The label. By default, the length, such as ``1"`` or ``100 au``. It can have several lines, and an empty string hides it.
        distance : {3}
            The distance of the source, needed for a physical length. For a distant galaxy, give the angular diameter distance.
        color : {4}
            The color of the line and the label. By default, it does not change.
        line_width : {5}
            The line width, in screen pixels. By default, it does not change.
        font_size : {6}
            The font size of the label, in screen pixels. By default, it does not change.

        Returns
        -------
        :obj:`carta.scale_bar.ScaleBar`
            The scale bar.

        Raises
        ------
        CartaValidationFailed
            If a physical length is given without a distance or an angle with one; if the image has no pixel size on the sky, such as a PV image; or if the bar is longer than the view. Then the image keeps the scale bar which it had.
        """
        return _scale_bar._add_scale_bar(self, length, corner, label, distance, color, line_width, font_size)

    @property
    def scale_bar(self) -> ScaleBar | None:
        """The scale bar of this image.

        Returns
        -------
        :obj:`carta.scale_bar.ScaleBar` or None
            The scale bar, or ``None`` if the image shows none.
        """
        return _scale_bar.ScaleBar(self) if self._scale_bar_state()["settings"]["isVisible"] else None

    def _scale_bar_state(self) -> dict[str, Any]:
        """The settings of the scale bar, what is drawn, and why nothing is drawn."""
        return self.session.call_action("scripting.getScaleBar", self.image_id, response_expected=True)

    def _set_scale_bar(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Change settings of the scale bar. This returns the new state."""
        return self.session.call_action("scripting.setScaleBar", self.image_id, settings, response_expected=True)

    # MASK

    @validate(
        NoneOr(Number()),
        NoneOr(Number()),
        OneOf("outside", "inside"),
        NoneOr(Constant(Polarization)),
    )
    def set_mask(
        self,
        min: float | None = None,
        max: float | None = None,
        *,
        hide: Literal["outside", "inside"] = "outside",
        polarization: Polarization | None = None,
    ) -> None:
        """Mask pixels of this image by their value.

        A masked pixel counts as NaN in the image and in everything which is calculated from it afterwards, such as statistics, histograms, spectra, contours, moment images, PV images and fits. The file does not change, and images which are made already do not change either.

        Both limits belong to the range. A pixel of exactly 0.5 is kept by ``set_mask(0.5, 2)``, and is masked by ``set_mask(0.5, 2, hide="inside")``. The limits are compared with the pixels with all digits which the file has, not with the rounded numbers on the screen. For an image with 32-bit pixels, they are first rounded to 32 bits, so that the limit 0.3 includes the pixels which the file stores as 0.3.

        Each polarization has its own mask, and another call replaces it. This function returns when the backend uses the mask.

        Parameters
        ----------
        min : {0}
            The lower limit, in the unit of the image. A pixel of exactly this value is in the range. By default, there is no lower limit.
        max : {1}
            The upper limit, in the unit of the image. A pixel of exactly this value is in the range. By default, there is no upper limit.
        hide : {2}
            Which pixels to mask: those outside the range, or those inside it. The default is ``"outside"``, so that ``set_mask(0.01)`` keeps the pixels from 0.01 up.
        polarization : {3}
            The polarization to mask. The default is the current one. The values of a computed polarization, such as the polarized intensity, are compared after the calculation, which uses the other polarizations without their masks.

        Raises
        ------
        CartaValidationFailed
            If no limit is given, if a limit is not finite, if *min* is larger than *max*, or if the image does not have the polarization.
        """
        if min is None and max is None:
            raise CartaValidationFailed("Image.set_mask() needs min or max. Image.clear_mask() removes a mask.")
        self._set_mask(polarization, {"min": min, "max": max, "hides": hide})

    @validate(NoneOr(Constant(Polarization)))
    def clear_mask(self, polarization: Polarization | None = None) -> None:
        """Remove the mask of a polarization. This does nothing if there is none.

        Parameters
        ----------
        polarization : {0}
            The polarization. The default is the current one.
        """
        self._set_mask(polarization, None)

    @property
    def mask(self) -> Mask | None:
        """The mask of the current polarization.

        :obj:`carta.image.Image.masks` gives those of all polarizations.

        Returns
        -------
        :obj:`carta.image.Mask` or None
            The mask, or ``None`` if there is none.
        """
        current = self.polarization
        return next((mask for mask in self.masks if mask.polarization == current), None)

    @property
    def masks(self) -> tuple[Mask, ...]:
        """The masks of this image, at most one for each polarization.

        Returns
        -------
        tuple of :obj:`carta.image.Mask`
            The masks.
        """
        masks = self.get_value("masks")
        if not masks:
            return ()
        return _masks_of(masks, self.get_value("stokesNumbers"), self.get_value("polarizations"))

    def _set_mask(self, polarization: Polarization | None, settings: dict[str, Any] | None) -> None:
        """Replace the mask of a polarization, or remove it."""
        self.session.call_action("scripting.setMask", self.image_id, polarization, settings, response_expected=True)

    # AXES

    @property
    def axes(self) -> tuple[ImageAxis, ...]:
        """The axes of the image file, in the order of the file, with what each is used for and the index which is shown.

        :obj:`carta.image.Image.shape` has only the axes which are used, and not the others.

        Returns
        -------
        tuple of :obj:`carta.axes.ImageAxis`
            The axes.
        """
        return _axes(self.session.call_action("scripting.getImageAxes", self.image_id, response_expected=True))

    @validate(
        String(),
        NoneOr(Number(min=0, interval=Number.INCLUDE, step=1)),
        NoneOr(InstanceOf((datetime, str))),
        NoneOr(AxisValue()),
    )
    def set_axis_index(
        self,
        axis: str,
        index: int | None = None,
        *,
        time: datetime | str | None = None,
        value: PhysicalValue | None = None,
    ) -> int:
        """Show another place on an axis with a slider, such as another time.

        These are the axes of the file which are neither shown nor used for the channels or the polarizations.

        Everything which is calculated afterwards is of the new place. A moment or another job which is running keeps the place with which it started. Images which are matched to this one keep their places.

        Give the index, a time or a value. A time or a value selects the nearest index.

        Parameters
        ----------
        axis : {0}
            The name of the axis, as :obj:`carta.image.Image.axes` gives it.
        index : {1}
            The index on the axis, from 0.
        time : {2}
            A time, instead of *index*, only for a time axis: a ``datetime`` or an ISO string, such as ``"2026-11-09T11:58"``. It is in UTC if it has no time zone.
        value : {3}
            A value on the axis, instead of *index*: a number in the unit of the axis, a string with a unit, such as ``"3.5 keV"``, or an astropy quantity.

        Returns
        -------
        integer
            The index which is shown now.

        Raises
        ------
        CartaValidationFailed
            If not exactly one of *index*, *time* and *value* is given. If the image has no such axis, or if it is a shown axis, the channel axis or the polarization axis, for which there are :obj:`carta.image.Image.set_channel` and :obj:`carta.image.Image.set_polarization`. Also if the index, the time or the value is outside of the axis, or if a time is given and the file does not say when its times begin.
        """
        if sum(given is not None for given in (index, time, value)) != 1:
            raise CartaValidationFailed("Give one of index, time and value.")
        if time is not None:
            index = self._axis_values(axis).nearest_to_time(time)
        elif value is not None:
            index = self._axis_values(axis).nearest_to_value(value)
        return self.session.call_action(
            "scripting.setAxisIndex", self.image_id, axis, int(index or 0), response_expected=True
        )

    @validate(String())
    def axis_values(self, axis: str) -> tuple[float | None, ...]:
        """The value of each pixel of an axis, in the unit which :obj:`carta.image.Image.axes` gives.

        They are the values of the file. For the channels in the spectral coordinate which the image uses, see :obj:`carta.image.Image.spectral_axis`, and for the times of a time axis, see :obj:`carta.image.Image.times`.

        Parameters
        ----------
        axis : {0}
            The name of the axis.

        Returns
        -------
        tuple of floats
            The values. A pixel without a value has ``None``.

        Raises
        ------
        CartaValidationFailed
            If the image has no such axis, or if it is a sky or polarization axis. Sky coordinates depend on both axes: use :obj:`carta.image.Image.to_world_coordinate_points`. For the polarizations, use :obj:`carta.image.Image.polarizations`.
        """
        return self._axis_values(axis).values

    def times(self) -> tuple[datetime | None, ...]:
        """The time of each pixel of the time axis, in UTC.

        Returns
        -------
        tuple of ``datetime``
            The times, with their time zone (UTC), to the microsecond. A pixel without a time has ``None``. :obj:`carta.image.Image.axis_values` gives the values of the file.

        Raises
        ------
        CartaValidationFailed
            If the image has no time axis, or if the file does not say when its times begin.
        """
        return self._axis_values("time").times()

    def _axis_values(self, axis: str) -> _AxisValues:
        return _AxisValues.read(
            axis, self.session.call_action("scripting.getAxisValues", self.image_id, axis, response_expected=True)
        )

    # NAVIGATION

    @property
    def channel(self) -> int:
        """The current channel.

        This is the channel requested by the last change, which the image shows once its data has arrived.

        Returns
        -------
        integer
            The channel.
        """
        return self.get_value("requiredChannel")

    @property
    def polarization(self) -> Polarization | None:
        """The current polarization.

        Returns
        -------
        a member of :obj:`carta.constants.Polarization` or ``None``
            The polarization, or ``None`` if the image has no polarization axis.
        """
        polarization = self.get_value("requiredPolarization")
        return None if polarization is None else Polarization(polarization)

    @validate(
        NoneOr(Evaluate(Number, 0, Attr("depth"), Number.INCLUDE_MIN, step=1)),
        Boolean(),
        NoneOr(PhysicalQuantity(VELOCITY)),
        NoneOr(PhysicalQuantity(FREQUENCY)),
    )
    def set_channel(
        self,
        channel: int | None = None,
        recursive: bool = True,
        *,
        velocity: PhysicalValue | None = None,
        frequency: PhysicalValue | None = None,
    ) -> int:
        """Set the channel.

        Give the channel index, or a velocity or a frequency. A velocity or frequency selects the nearest channel, as :obj:`carta.image.Image.find_channel` describes.

        Parameters
        ----------
        channel : {0}
            The desired channel.
        recursive : {1}
            Whether to perform the same change on all spectrally matched images. Defaults to True.
        velocity : {2}
            A velocity, instead of *channel*.
        frequency : {3}
            A frequency, instead of *channel*.

        Returns
        -------
        integer
            The channel.

        Raises
        ------
        CartaValidationFailed
            If not exactly one of *channel*, *velocity* and *frequency* is given, or if :obj:`carta.image.Image.find_channel` cannot find a channel for the velocity or frequency.
        """
        given = [
            name
            for name, value in (("channel", channel), ("velocity", velocity), ("frequency", frequency))
            if value is not None
        ]
        if len(given) != 1:
            raise CartaValidationFailed(
                f"Give exactly one of channel, velocity and frequency, not {' and '.join(given) if given else 'none'}."
            )
        if channel is None:
            channel = self.find_channel(velocity=velocity, frequency=frequency)
        channel = int(channel)
        self.call_action("setChannel", channel, recursive)
        return channel

    @validate(NoneOr(PhysicalQuantity(VELOCITY)), NoneOr(PhysicalQuantity(FREQUENCY)))
    def find_channel(self, *, velocity: PhysicalValue | None = None, frequency: PhysicalValue | None = None) -> int:
        """The channel nearest to a velocity or a frequency.

        The velocity or frequency is converted to the spectral coordinate and unit which the image uses (see :obj:`carta.image.Image.spectral_axis`), and the channel whose value is nearest is returned. The spectral settings of the image are not changed.

        - A velocity is a radio velocity, unless the spectral coordinate of the image is the optical velocity: then it is an optical velocity.
        - Velocities and frequencies are converted to each other with the rest frequency of the image (:obj:`carta.image.Image.rest_frequency`).
        - They are in the spectral system of the image (:obj:`carta.image.Image.spectral_system`), which can be changed with :obj:`carta.image.Image.set_spectral_system`.

        Parameters
        ----------
        velocity : {0}
            A velocity.
        frequency : {1}
            A frequency.

        Returns
        -------
        integer
            The channel.

        Raises
        ------
        CartaValidationFailed
            If not exactly one of *velocity* and *frequency* is given; if the image has only one channel, or its channels are not along its spectral axis; if it has no spectral axis which CARTA can convert; if its spectral coordinate is not a velocity, a frequency or a vacuum wavelength (see :obj:`carta.image.Image.set_spectral_coordinate`); if a conversion needs a rest frequency and the image has none; or if the value lies more than half a channel outside the spectral axis.
        """
        if (velocity is None) == (frequency is None):
            raise CartaValidationFailed("Give exactly one of velocity and frequency.")
        axis, reason = self._spectral_axis()
        if axis is None:
            raise CartaValidationFailed(f"Cannot find a channel, because {reason}.")
        if axis.spectral_type in (None, SpectralType.CHANNEL) and not self.spectral_coordinate_types_supported:
            raise CartaValidationFailed(
                "Cannot find a channel, because this image has no spectral axis which CARTA can convert to velocities or frequencies."
            )
        plain_number = frequency is not None and _is_number(frequency)
        velocity = None if velocity is None else VELOCITY.value_in_unit(velocity)
        frequency = None if frequency is None else FREQUENCY.value_in_unit(frequency)
        return _nearest_channel(axis, velocity, frequency, plain_number)

    @validate(Evaluate(OneOf, Attrs("polarizations")), Boolean())
    def set_polarization(self, polarization: Polarization, recursive: bool = True) -> None:
        """Set the polarization.

        Parameters
        ----------
        polarization : {0}
            The desired polarization.
        recursive : {1}
            Whether to perform the same change on all spectrally matched images. Defaults to True.
        """
        self.call_action("setStokes", polarization, recursive)

    @property
    @cached
    def valid_wcs(self) -> bool:
        """Whether the image contains valid WCS information.

        Returns
        -------
        boolean
            Whether the image has WCS information.
        """
        return self.get_value("isValidWcs")

    # SPECTRAL CONVERSION

    @property
    @cached
    def is_pv(self) -> bool:
        """Whether this is a spatial-spectral image.

        Returns
        -------
        boolean
            Whether this is a spatial-spectral image.
        """
        return self.get_value("isPVImage")

    @property
    @cached
    def spectral_systems_supported(self) -> frozenset[SpectralSystem]:
        """The spectral systems supported by this image.

        Returns
        -------
        frozenset of :obj:`carta.constants.SpectralSystem`
            The supported spectral systems. The set is empty if the image has no spectral axis, or none which CARTA can convert.
        """
        return frozenset(SpectralSystem(s) for s in self.get_value("spectralSystemsSupported") or ())

    @property
    @cached
    def spectral_coordinate_types_supported(self) -> frozenset[SpectralType]:
        """The spectral coordinate types supported by this image.

        Returns
        -------
        frozenset of :obj:`carta.constants.SpectralType`
            The supported spectral coordinate types. The set is empty if the image has no spectral axis, or none which CARTA can convert.
        """
        supported = self.get_value("spectralCoordsSupported") or {}
        types = {v["type"] for v in supported.values()} - {"CHANNEL", "NATIVE", None}
        return frozenset(SpectralType(t) for t in types)

    @property
    def spectral_system(self) -> SpectralSystem | None:
        """The coordinate system used for the spectral axis.

        Returns
        -------
        a member of :obj:`carta.constants.SpectralSystem` or ``None``
            The spectral system, or ``None`` if the image has none.
        """
        spectral_system = self.get_value("spectralSystem")
        return SpectralSystem(spectral_system) if spectral_system else None

    @property
    def spectral_coordinate(self) -> tuple[SpectralType, SpectralUnit | None] | None:
        """The coordinate type and unit used for the spectral axis.

        Returns
        -------
        tuple of a member of :obj:`carta.constants.SpectralType` and a member of :obj:`carta.constants.SpectralUnit` or ``None``, or ``None``
            The spectral type and unit, or ``None`` if the image uses its native spectral coordinate or has no spectral axis. The unit is ``None`` for a type without units.
        """
        spectral_type = self.get_value("spectralType")
        if not spectral_type:
            return None
        spectral_unit = self.get_value("spectralUnit")
        return SpectralType(spectral_type), SpectralUnit(spectral_unit) if spectral_unit else None

    @property
    def spectral_axis(self) -> SpectralAxis | None:
        """The spectral axis: the value of each channel, with its coordinate type, unit and system, and the rest frequency.

        The values are in the spectral coordinate and system which the image uses, as the GUI shows them for the channels. They change with :obj:`carta.image.Image.set_spectral_coordinate`, :obj:`carta.image.Image.set_spectral_system` and the rest frequency.

        Returns
        -------
        :obj:`carta.spectral.SpectralAxis` or ``None``
            The spectral axis, or ``None`` if the image has only one channel, or if its channels are not along its spectral axis, as in a cube with permuted axes like ``FREQ-RA-DEC``.
        """
        return self._spectral_axis()[0]

    def _spectral_axis(self):
        """The spectral axis, or ``None`` and the reason why the image has none."""
        state = self.session.get_value(
            f"frameMap[{self.image_id}]",
            return_path=[
                "frameInfo.fileInfoExtended.depth",
                "channelValues",
                "spectralType",
                "spectralUnit",
                "spectralSystem",
                "restFreqStore.restFreqInHz?",
                "spectral",
            ],
        )
        if state["frameInfo.fileInfoExtended.depth"] <= 1:
            return None, "this image has only one channel"
        # The number of the spectral axis among the axes without the Stokes axis: 0 if there is none, and 3 if the
        # channels are along it. It is 1 or 2 in a cube like RA-FREQ-DEC, and in a position-velocity cube.
        if state["spectral"] in (1, 2):
            return None, "the channels of this image are not along its spectral axis"
        spectral_type = state["spectralType"]
        spectral_unit = state["spectralUnit"]
        spectral_system = state["spectralSystem"]
        return SpectralAxis(
            values=tuple(
                None if value is None or abs(value) >= _AST_BAD_LIMIT else value for value in state["channelValues"]
            ),
            spectral_type=SpectralType(spectral_type) if spectral_type else None,
            unit=SpectralUnit(spectral_unit) if spectral_type and spectral_unit else None,
            system=SpectralSystem(spectral_system) if spectral_system else None,
            rest_frequency=state["restFreqStore.restFreqInHz"],
        ), None

    @validate(Constant(SpectralSystem))
    def set_spectral_system(self, spectral_system: SpectralSystem) -> None:
        """Set the spectral system of the image.

        It is used for the channel values, which the GUI shows, for example in the animator, and which :obj:`carta.image.Image.spectral_axis` gives and :obj:`carta.image.Image.find_channel` uses. It is also used for the spectral axis of a position-velocity image or of a cube with permuted axes like ``RA-FREQ-DEC``. The spectral profiler of the GUI shows and changes the same setting. The frontend applies the change to the spectrally matched images too.

        Parameters
        ----------
        spectral_system : {0}
            The spectral system to use.

        Raises
        ------
        CartaValidationFailed
            If the image has no spectral axis which CARTA can convert, or the system is not supported.
        """
        self.session.call_action("scripting.setSpectralSystem", self.image_id, SpectralSystem(spectral_system))

    @validate(
        Constant(SpectralType, exclude=UNSUPPORTED_SPECTRAL_TYPES),
        NoneOr(Constant(SpectralUnit, exclude=UNSUPPORTED_SPECTRAL_UNITS)),
    )
    def set_spectral_coordinate(self, spectral_type: SpectralType, spectral_unit: SpectralUnit | None = None) -> None:
        """Set the spectral coordinate type and unit of the image.

        It is used for the channel values, which the GUI shows, for example in the animator, and which :obj:`carta.image.Image.spectral_axis` gives and :obj:`carta.image.Image.find_channel` uses. It is also used for the spectral axis of a position-velocity image or of a cube with permuted axes like ``RA-FREQ-DEC``. The spectral profiler of the GUI shows and changes the same setting. The frontend applies the change to the spectrally matched images too.

        Parameters
        ----------
        spectral_type : {0}
            The spectral type to use.
        spectral_unit : {1}
            The spectral unit to use. If this is omitted, the default unit for the type will be used.

        Raises
        ------
        CartaValidationFailed
            If the image has no spectral axis which CARTA can convert, or the type or the unit is not supported.
        """
        arguments = [SpectralType(spectral_type)] + ([] if spectral_unit is None else [SpectralUnit(spectral_unit)])
        self.session.call_action("scripting.setSpectralCoordinate", self.image_id, *arguments)

    @validate(PhysicalQuantity(FREQUENCY))
    def set_rest_frequency(self, value: PhysicalValue) -> None:
        """Set the rest frequency of this image.

        This works like the rest frequency field in the GUI. The rest frequency is used to convert between frequencies and velocities, for example for a velocity range of moments or for velocity moments. A workspace saves the rest frequency with the image.

        Parameters
        ----------
        value : {0}
            The rest frequency: a number in Hz, like every other frequency in carta-python, a string with a unit, such as ``"230.538 GHz"``, or an astropy quantity. It must be positive.

        Raises
        ------
        CartaValidationFailed
            If the value is not a positive frequency.
        """
        hz = _positive_frequency(value, "rest frequency")
        # The GUI shows the value in the largest unit in which it is at least 1, as a user would type it.
        unit, factor = next(((u, f) for u, f in _FREQUENCY_UNITS if hz >= f), (FrequencyUnit.HZ, 1))
        self.call_action("restFreqStore.setCustomUnit", unit)
        self.call_action("restFreqStore.setCustomVal", hz / factor)

    def reset_rest_frequency(self) -> None:
        """Reset the rest frequency of this image to the value in the image header."""
        self.call_action("restFreqStore.restoreDefaults")

    # EXPORT

    @validate(
        LocalPath(),
        NoneOr(IterableOf(Number.ID)),
        Number(min=1, max=10, step=1),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number.POSITIVE),
        NoneOr(Number.POSITIVE),
        NoneOr(Number.POSITIVE),
        NoneOr(Color()),
        Boolean(),
        Boolean(),
    )
    def export_channels(
        self,
        path_pattern: str | os.PathLike[str],
        channels: Collection[int] | None = None,
        *,
        scale: int = 1,
        width: int | None = None,
        height: int | None = None,
        width_cm: float | None = None,
        height_cm: float | None = None,
        dpi: float | None = None,
        background: str | None = None,
        strict: bool = False,
        overwrite: bool = False,
    ) -> list[ExportResult]:
        """Export one PNG file per channel, for example for an animation or a figure with one panel per channel.

        The image is made the active view, and each channel is exported as with :obj:`carta.session.Session.export_png`. The view size, the zoom and the resolution scale are set once before the first channel and restored once after the last one. The channel which was shown before is shown again at the end, and the view which was active before is made active again, also when an export fails.

        Parameters
        ----------
        path_pattern : {0}
            The path of each file, as a string or a path object, with ``{{channel}}`` where the channel number goes, for example ``"frames/channel_{{channel:03d}}.png"``.
        channels : {1}
            The channels to export. By default every channel is exported.
        scale : {2}
            The resolution scale, as in :obj:`carta.session.Session.export_png`.
        width : {3}
            The width of each image, in pixels, as in :obj:`carta.session.Session.export_png`.
        height : {4}
            The height of each image, in pixels, as in :obj:`carta.session.Session.export_png`.
        width_cm : {5}
            The physical width of each image, in centimetres, as in :obj:`carta.session.Session.export_png`. This needs *dpi*.
        height_cm : {6}
            The physical height of each image, in centimetres, as in :obj:`carta.session.Session.export_png`. This needs *dpi*.
        dpi : {7}
            The resolution to write into each file, in dots per inch.
        background : {8}
            The background color. By default the background is transparent.
        strict : {9}
            Raise an error, instead of giving a warning, if the frontend lowers the scale, as in :obj:`carta.session.Session.export_png`.
        overwrite : {10}
            Whether to replace files which exist. The default is ``False``; then no channel is exported if one of the files exists.

        Returns
        -------
        list of :obj:`carta.export.ExportResult`
            The result of each export, in the order of *channels*.

        Raises
        ------
        CartaValidationFailed
            If *path_pattern* does not contain ``{{channel}}``, if a channel is outside the image, if the directory of an output file does not exist or an output path is a directory, if a file exists and *overwrite* is not set, or for the reasons given in :obj:`carta.session.Session.export_png`.
        CartaBadResponse
            If the frontend returned image data which is not a PNG image.
        """
        path_pattern = os.fspath(path_pattern)
        try:
            distinct = path_pattern.format(channel=0) != path_pattern.format(channel=1)
        except (KeyError, IndexError, ValueError, AttributeError, TypeError) as e:
            raise CartaValidationFailed(f"path_pattern can only contain the {{channel}} field: {e}") from e
        if not distinct:
            raise CartaValidationFailed(
                "path_pattern must contain {channel}, so that each channel is written to its own file."
            )
        channels = list(range(self.depth)) if channels is None else [int(channel) for channel in channels]
        if any(channel >= self.depth for channel in channels):
            raise CartaValidationFailed(
                f"The image has {self.depth} channels; channel numbers must be smaller than that."
            )
        for channel in channels or [0]:
            # The pattern can put channels in different directories, so each file is checked before the first one is written.
            _check_output_file(path_pattern.format(channel=channel), overwrite, "path_pattern")

        session = self.session
        width, height = session._export_size(width, height, width_cm, height_cm, dpi)

        original_view = none_if_null(
            lambda: session.get_value("activeImage", return_path={"type": "type", "id": "store.id"})
        )
        original_channel = self.get_value("requiredChannel")
        results = []
        try:
            self.make_active()
            with session._export_view(scale, width, height) as device_pixel_ratio:
                for channel in channels:
                    self.set_channel(channel)
                    path = path_pattern.format(channel=channel)
                    results.append(session._export_view_png(path, scale, dpi, background, strict, device_pixel_ratio))
        except BaseException:
            self._restore_after_export(original_channel, original_view, failed=True)
            raise
        self._restore_after_export(original_channel, original_view, failed=False)
        return results

    def _restore_after_export(self, channel, view, failed):
        """Show the channel and make the view active again after :obj:`export_channels`.

        Both steps are tried. If the export failed, an error here is only logged, so that it does not hide the error which stopped the export.
        """
        errors = []
        try:
            self.set_channel(channel)
        except CartaScriptingException as e:
            errors.append(e)
        if view is not None:
            try:
                self.session.call_action("setActiveImageById", view["type"], view["id"])
            except CartaScriptingException as e:
                errors.append(e)
        if not errors:
            return
        if failed:
            logger.warning(
                f"Could not show channel {channel} and the active view again after the export failed: {errors}"
            )
        else:
            raise errors[0]

    # COORDINATE AND SIZE CONVERSIONS

    def _require_wcs_for_angular_sizes(self):
        """Raise :obj:`carta.util.CartaValidationFailed` if the image has no valid WCS information.

        Without it, the frontend's angular size conversions give NaN, which would reach Python as ``None``.
        """
        if not self.valid_wcs:
            raise CartaValidationFailed(
                "This image has no valid WCS information, so angular sizes cannot be used. Use sizes in pixels instead."
            )

    @staticmethod
    def _converted_angular_size(value):
        """Return a value from a frontend angular size conversion, or raise if the frontend could not convert it.

        The frontend gives NaN, which reaches Python as ``None``, if it does not know the angular size of a pixel, even for an image with valid WCS information.
        """
        if value is None:
            raise CartaValidationFailed(
                "The angular size of a pixel of this image is not known, so angular sizes cannot be used. Use sizes in pixels instead."
            )
        return value

    def _world_settings(self):
        """The number formats and the coordinate system which the frontend uses for world coordinates.

        Returns
        -------
        a member of :obj:`carta.constants.NumberFormat`
            The X number format.
        a member of :obj:`carta.constants.NumberFormat`
            The Y number format.
        a member of :obj:`carta.constants.CoordinateSystem` or ``None``
            The coordinate system, or ``None`` if the frontend has none.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information, or the session uses image coordinates as its coordinate system.
        """
        if not self.valid_wcs:
            raise CartaValidationFailed(
                "This image has no valid WCS information, so world coordinates cannot be used. Use image coordinates in pixels instead."
            )
        system = self.session.wcs.global_.effective_coordinate_system
        if system == CoordinateSystem.IMAGE:
            # The frontend keeps converting with the previous sky system, so the values could not be labelled correctly.
            raise CartaValidationFailed(
                "The session's coordinate system is image coordinates, so world coordinates cannot be used. "
                "Set a sky coordinate system with session.wcs.global_.set_coordinate_system(), or use image coordinates in pixels."
            )
        try:
            format_x, format_y = self.session.wcs.numbers.format
        except ValueError:
            format_x = format_y = None
        if system is None or format_x is None or format_y is None:
            # The frontend keeps one set of WCS settings for the session, and clears it when an image without WCS is loaded.
            raise CartaValidationFailed(
                "The session has no world coordinate settings, although this image has WCS information. "
                "This happens after an image without WCS information is opened, or when the image's coordinate system is not one carta-python supports. "
                "Open images without WCS information before the images with WCS information, or close them and then open an image with WCS information again; "
                "closing them alone does not always restore the settings. Image coordinates in pixels still work. "
                "See https://github.com/CARTAvis/carta-frontend/issues/3108."
            )
        return format_x, format_y, system

    def _sky_frame(self, system):
        """The astropy frame which matches the frontend's conversions in a coordinate system.

        The frontend keeps one header system, equinox and epoch for the session, usually from the header of the image with WCS information which was loaded last, and uses them for every image. When the system is that header system, it uses the header's equinox, and for FK4 also its epoch; otherwise J2000 for FK5 and B1950 for FK4.

        Parameters
        ----------
        system : a member of :obj:`carta.constants.CoordinateSystem`
            The coordinate system.

        Returns
        -------
        astropy frame object or ``None``
            The frame, or ``None`` if the system has no astropy equivalent.
        """
        name = _ASTROPY_FRAMES.get(_system_name(system))
        if name not in ("fk5", "fk4"):
            return None if name is None else _astropy_frame(name)
        header_system, equinox, epoch = self.session.wcs.global_._header_sky_system()
        if _system_name(header_system) != _system_name(system):
            return _astropy_frame(name)
        return _astropy_frame(name, equinox, epoch)

    def _world_strings(self, points):
        """Convert world coordinate points in any accepted form to strings in the frontend's current number format.

        Parameters
        ----------
        points : iterable of world coordinate points
            Pairs of world coordinates, or astropy ``SkyCoord`` objects.

        Returns
        -------
        list of :obj:`carta.util.Point` objects
            Points with string values which the frontend can parse.

        Raises
        ------
        CartaValidationFailed
            If a value cannot be converted.
        """
        format_x, format_y, system = self._world_settings()
        converted = []
        sky_frame = None
        try:
            for point in points:
                if is_skycoord(point):
                    if sky_frame is None:
                        sky_frame = self._sky_frame(system)
                    x, y = skycoord_degrees(point, system, sky_frame)
                else:
                    x_value, y_value = point
                    x = world_value_degrees(x_value, SpatialAxis.X, format_x, system)
                    y = world_value_degrees(y_value, SpatialAxis.Y, format_y, system)
                converted.append(
                    Pt(
                        format_world_degrees(x, format_x, SpatialAxis.X),
                        format_world_degrees(y, format_y, SpatialAxis.Y),
                    )
                )
        except ValueError as e:
            raise CartaValidationFailed(str(e)) from e
        return converted

    @validate(IterableOf(Point.WorldCoordinatePoint()))
    def from_world_coordinate_points(self, points: Collection[WorldPointValue]) -> list[tuple[float, float]]:
        """Convert world coordinate points to image coordinate points.

        World coordinates do not depend on the session's number format. They can be strings with a unit (``"187.5deg"``, ``"12h30m00s"``, ``"-30d00m00s"``), values with colons (``"12:30:00"``, read in the session's number format for the axis if it is H:M:S or D:M:S, and otherwise as hours for the right ascension of an equatorial system and as degrees for everything else), :obj:`carta.units.WorldValue` objects returned by :obj:`carta.image.Image.to_world_coordinate_points`, or astropy angle quantities. A point can also be a single astropy ``SkyCoord``, which is converted to the session's coordinate system with the equinox which CARTA uses. CARTA takes it from the header which gives the session's WCS settings, usually that of the image with WCS information which was loaded last, which can be another image, when the session's system is that header's system, and otherwise uses J2000 for FK5 and B1950 for FK4.

        Parameters
        ----------
        points : {0}
            The world coordinate points.

        Returns
        -------
        list of tuples of two floats
            The image coordinates of the points, in pixels.

        Raises
        ------
        CartaValidationFailed
            If a world coordinate cannot be converted, the image has no valid WCS information, the session uses image coordinates as its coordinate system, or the frontend cannot convert a point to image coordinates.
        """
        points = list(points)
        if not points:
            return []
        world_points = self._world_strings(points)
        converted_points = self.call_action("getImagePosFromWCS", world_points)
        if len(converted_points) != len(world_points):
            raise CartaValidationFailed(
                "Could not convert all world coordinate points to image coordinates. Check that the image has valid WCS information and that the points are inside the coordinate range."
            )
        pixels = [Pt(**p).as_tuple() for p in converted_points]
        # Since CARTAvis/carta-frontend#3107, the frontend returns NaN for such a point, which arrives as None.
        # Older frontends return AST's marker, -DBL_MAX.
        if any(v is None or not math.isfinite(v) or abs(v) >= _AST_BAD_LIMIT for p in pixels for v in p):
            raise CartaValidationFailed(
                "A world coordinate point has no position in this image, because it is outside the range of its projection."
            )
        return pixels

    @overload
    def to_world_coordinate_points(
        self, points: Collection[tuple[float, float]], output: Literal["values"] = "values"
    ) -> list[tuple[WorldValue, WorldValue]]: ...
    @overload
    def to_world_coordinate_points(
        self, points: Collection[tuple[float, float]], output: Literal["strings"]
    ) -> list[tuple[str, str]]: ...
    @overload
    def to_world_coordinate_points(
        self, points: Collection[tuple[float, float]], output: Literal["skycoord"]
    ) -> list[SkyCoord]: ...

    @validate(IterableOf(Point.NumericPoint()), OneOf("values", "strings", "skycoord"))
    def to_world_coordinate_points(
        self, points: Collection[tuple[float, float]], output: Literal["values", "strings", "skycoord"] = "values"
    ) -> list[Any]:
        """Convert image coordinate points to world coordinate points.

        Parameters
        ----------
        points : {0}
            Points with numeric values which are image coordinates, in pixels.
        output : {1}
            The form of the result. ``"values"`` (the default) returns pairs of :obj:`carta.units.WorldValue` objects in degrees, which can be passed to any method that accepts world coordinates. ``"strings"`` returns the strings formatted by the frontend in the session's number format. ``"skycoord"`` returns astropy ``SkyCoord`` objects, and needs astropy.

        Returns
        -------
        list
            The world coordinates of the points, in the form selected by *output*.

        Raises
        ------
        CartaValidationFailed
            If the frontend cannot convert a point or a point has no world position, if the image has no valid WCS information, if the session uses image coordinates as its coordinate system, or if *output* is ``"skycoord"`` and the session's coordinate system has no astropy equivalent.
        """
        if not points:
            return []
        # Check the settings first, because the frontend formats the strings with them.
        format_x, format_y, system = self._world_settings()
        converted_points = self.call_action("getWCSFromImagePos", [Pt(*p) for p in points])
        if len(converted_points) != len(points):
            raise CartaValidationFailed(
                "Could not convert all image coordinate points to world coordinates. Check that the image has valid WCS information."
            )
        string_points = [Pt(**p).as_tuple() for p in converted_points]
        # Since CARTAvis/carta-frontend#3107, the frontend returns null for a pixel without a world position.
        # Older frontends return "<bad>", or "INF" for a world coordinate that overflows.
        if any(not isinstance(v, str) or "bad" in v or "inf" in v.lower() for p in string_points for v in p):
            raise CartaValidationFailed(
                "An image coordinate point has no world position, because it is outside the range of the image's projection."
            )
        if output == "strings":
            return string_points

        try:
            degrees = [
                (
                    frontend_world_degrees(x, format_x, SpatialAxis.X),
                    frontend_world_degrees(y, format_y, SpatialAxis.Y),
                )
                for x, y in string_points
            ]
        except ValueError as e:
            raise CartaValidationFailed(str(e)) from e

        if output == "skycoord":
            frame = self._sky_frame(system)
            if frame is None:
                raise CartaValidationFailed(f"The {system} coordinate system has no astropy SkyCoord equivalent.")
            from astropy.coordinates import SkyCoord
            import astropy.units as u

            return [SkyCoord(x * u.deg, y * u.deg, frame=frame) for x, y in degrees]

        coordinate_system = CoordinateSystem(system) if system is not None else None
        return [
            (WorldValue(x, SpatialAxis.X, coordinate_system), WorldValue(y, SpatialAxis.Y, coordinate_system))
            for x, y in degrees
        ]

    @validate(Size.AngularSize(), Constant(SpatialAxis))
    def from_angular_size(self, size: AngleValue, axis: SpatialAxis) -> float:
        """Convert angular size to pixel size.

        Parameters
        ----------
        size : {0}
            The angular size.
        axis : {1}
            The axis.

        Returns
        -------
        float
            The pixel size.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information, or the angular size of a pixel is not known.
        """
        self._require_wcs_for_angular_sizes()
        arcsec = angular_size_arcsec(size)
        if axis == SpatialAxis.X:
            return self._converted_angular_size(self.call_action("getImageXValueFromArcsec", arcsec))
        if axis == SpatialAxis.Y:
            return self._converted_angular_size(self.call_action("getImageYValueFromArcsec", arcsec))

    @validate(IterableOf(Point.AngularSizePoint()))
    def from_angular_size_points(self, points: Collection[tuple[AngleValue, AngleValue]]) -> list[tuple[float, float]]:
        """Convert angular size points to pixel size points.

        The points must be angular sizes: strings with a unit, or astropy angle quantities.

        Parameters
        ----------
        points : {0}
            Points with angular sizes.

        Returns
        -------
        iterable of numeric points
            Points with numeric values which are pixel sizes.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information.
        """
        converted_points = []
        for x, y in points:
            converted_points.append(
                (self.from_angular_size(x, SpatialAxis.X), self.from_angular_size(y, SpatialAxis.Y))
            )
        return converted_points

    @validate(IterableOf(Point.NumericPoint()))
    def to_angular_size_points(self, points: Collection[tuple[float, float]]) -> list[tuple[float, float]]:
        """Convert pixel size points to angular size points.

        The points must be numeric.

        Parameters
        ----------
        points : {0}
            Points with numeric values which are sizes in pixels.

        Returns
        -------
        list of tuples of two floats
            The sizes in arcseconds.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information, or the angular size of a pixel is not known.
        """
        self._require_wcs_for_angular_sizes()
        converted_points = []
        for p in points:
            converted = self.call_action("getWcsSizeInArcsec", Pt(*p))
            converted_points.append(tuple(self._converted_angular_size(v) for v in Pt(**converted).as_tuple()))
        return converted_points

    # SAVE

    def _save_channels(self, channels: range | Sequence[int]) -> list[int]:
        """Convert a range of channels, or a tuple ``(first, last)`` with *last* included, into the ``[first, last, step]`` which the frontend reads."""
        step = channels.step if isinstance(channels, range) else 1
        if isinstance(channels, range) and channels and step > 1:
            channels = (channels[0], channels[-1])
        first, last = _channel_range(self, channels)
        return [first, last, step]

    def _save_polarizations(self, polarizations: Sequence[Polarization]) -> list[int]:
        """Convert polarizations of the file into the range of their indices which the frontend reads."""
        if any(isinstance(p, bool) or type(p).__name__ in ("bool", "bool_") for p in polarizations):
            raise CartaValidationFailed(f"The polarizations must be Polarization values, not {polarizations!r}.")
        available = self.polarizations[: self.num_polarizations]
        try:
            indices = [available.index(Polarization(p)) for p in polarizations]
        except ValueError as e:
            raise CartaValidationFailed(
                f"The image file has the polarizations {[p.name for p in available]}; computed polarizations cannot be saved."
            ) from e
        steps = {b - a for a, b in zip(indices, indices[1:])}
        if not indices or len(steps) > 1 or (steps and steps.pop() < 1):
            raise CartaValidationFailed(
                "The polarizations must be in the order of the file, with the same step between them, such as [I, U] or [Q, U, V]."
            )
        stride = indices[1] - indices[0] if len(indices) > 1 else 1
        return [indices[0], indices[-1], stride]

    @overload
    def save(
        self,
        path: str,
        *,
        file_type: FileType | None = None,
        region: Region | None = None,
        channels: range | Sequence[int] | None = None,
        polarizations: Sequence[Polarization] | None = None,
        rest_frequency: PhysicalValue | None = None,
        drop_degenerate_axes: bool = False,
        overwrite: bool = False,
        ignore_mask: bool = False,
        axis_ranges: Mapping[str, range | Sequence[int] | int | Literal["current"]] | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> str: ...
    @overload
    def save(
        self,
        path: str,
        *,
        file_type: FileType | None = None,
        region: Region | None = None,
        channels: range | Sequence[int] | None = None,
        polarizations: Sequence[Polarization] | None = None,
        rest_frequency: PhysicalValue | None = None,
        drop_degenerate_axes: bool = False,
        overwrite: bool = False,
        ignore_mask: bool = False,
        axis_ranges: Mapping[str, range | Sequence[int] | int | Literal["current"]] | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def save(
        self,
        path: str,
        *,
        file_type: FileType | None = None,
        region: Region | None = None,
        channels: range | Sequence[int] | None = None,
        polarizations: Sequence[Polarization] | None = None,
        rest_frequency: PhysicalValue | None = None,
        drop_degenerate_axes: bool = False,
        overwrite: bool = False,
        ignore_mask: bool = False,
        axis_ranges: Mapping[str, range | Sequence[int] | int | Literal["current"]] | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> str | ScriptingJob: ...

    @validate(
        String(),
        NoneOr(
            Constant(
                FileType,
                exclude=(
                    FileType.CRTF,
                    FileType.DS9_REG,
                    FileType.HDF5,
                    FileType.MIRIAD,
                    FileType.UNKNOWN,
                    FileType.ZARR,
                    FileType.ASDF,
                ),
            )
        ),
        NoneOr(InstanceOf(Region)),
        NoneOr(CHANNEL_RANGE),
        NoneOr(IterableOf(Constant(Polarization), min_size=1)),
        NoneOr(PhysicalQuantity(FREQUENCY)),
        Boolean(),
        Boolean(),
        Boolean(),
        NoneOr(InstanceOf(Mapping)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def save(
        self,
        path: str,
        *,
        file_type: FileType | None = None,
        region: Region | None = None,
        channels: range | Sequence[int] | None = None,
        polarizations: Sequence[Polarization] | None = None,
        rest_frequency: PhysicalValue | None = None,
        drop_degenerate_axes: bool = False,
        overwrite: bool = False,
        ignore_mask: bool = False,
        axis_ranges: Mapping[str, range | Sequence[int] | int | Literal["current"]] | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> str | ScriptingJob:
        """Save this image, or a part of it, as a new file on the computer where the backend runs.

        This works like the Save dialog of the GUI, also for images which a script made, such as moment images and PV images, and the file can then be read with astropy or shared. It does not change the active image.

        Parameters
        ----------
        path : {0}
            The path of the new file, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory. It must end with a file name, not with ``/``, ``.`` or ``..``.
        file_type : {1}
            The file type. The default is CASA for a CASA image and FITS for the others, as in the Save dialog. An image which a script made, such as a moment image or a PV image, counts as a CASA image.
        region : {2}
            A rectangle, ellipse, annulus or polygon region to cut out. The default is the whole image.
        channels : {3}
            The channels to save, as a ``range``, such as ``range(10, 20)``, or ``range(10, 20, 2)`` for every second channel, or as ``(first, last)``, in which *last* is included. The default is all channels.
        polarizations : {4}
            The polarizations to save, in the order of the file and with the same step between them, such as ``[Polarization.I, Polarization.U]``. The default is all polarizations.
        rest_frequency : {5}
            A new rest frequency for the file: a number in Hz, a string with a unit, such as ``"230.538 GHz"``, or an astropy quantity. It must be positive. The default keeps the rest frequency of the image.
        drop_degenerate_axes : {6}
            Whether to leave out the axes with one pixel, such as a single channel. The default is ``False``.
        overwrite : {7}
            Whether to replace an existing file. The default is ``False``.
        ignore_mask : {8}
            Whether to save the pixels which a mask of the image hides with their values. By default, they are NaN in the file. See :obj:`carta.image.Image.set_mask`.
        axis_ranges : {9}
            The places to save of the axes with a slider, such as time, by the name of the axis: a ``range``, or ``(first, last)``, in which *last* is included, as for *channels*, one index, or ``"current"`` for the index which is shown. For example, ``{{"time": (0, 4)}}``. An axis which is left out is saved whole. An axis of which one place is saved stays in the file, unless *drop_degenerate_axes* is ``True``.
        wait : {10}
            Whether to wait until the file is written. The default is ``True``.
        timeout : {11}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        string or :obj:`carta.jobs.ScriptingJob`
            The path of the new file, relative to the CARTA backend's root directory, if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it. Cancelling the job leaves no part of the new file.

        Raises
        ------
        CartaValidationFailed
            If the path has no file name, the region belongs to another session or is not a closed region, the channels or polarizations are not a range which the backend can save, or the rest frequency is not positive.
        CartaActionFailed
            If the save cannot start, for example in read-only mode, or for an image with a non-linear spectral axis.
        CartaJobFailed
            If the backend cannot write the file. The exception's ``reason`` is ``"file_exists"`` if the file exists and *overwrite* is ``False``. Otherwise it is ``"request_failed"``, and its ``code`` says why, such as ``"ERROR_NO_PERMISSION"`` for a path which the backend may not write.
        CartaJobTimeout
            If the file is not written after *timeout* seconds; the backend still writes it.
        """
        # Check the path as given: after normalising, "sub/.." would name the current directory.
        if split_server_path(path)[1].strip() in ("", ".", ".."):
            raise CartaValidationFailed(f"The path {path!r} has no file name.")
        directory, filename = posixpath.split(self.session.resolve_file_path(path))
        settings: dict[str, Any] = {"directory": directory, "filename": filename}
        if file_type is not None:
            settings["fileType"] = FileType(file_type).name
        if region is not None:
            settings["regionId"] = self._region_id(region)
        if channels is not None:
            settings["channels"] = self._save_channels(channels)
        if polarizations is not None:
            settings["stokes"] = self._save_polarizations(polarizations)
        if rest_frequency is not None:
            settings["restFreq"] = _positive_frequency(rest_frequency, "rest frequency")
        if drop_degenerate_axes:
            settings["dropDegenerateAxes"] = True
        if overwrite:
            settings["overwrite"] = True
        if ignore_mask:
            settings["ignoreMask"] = True
        if axis_ranges:
            settings["axisRanges"] = _axis_ranges(axis_ranges)
        state = self.session.call_action("scripting.startSaveFile", self.image_id, settings, response_expected=True)

        def path_of(result: Any) -> str:
            try:
                return "/" + str(result["path"]).lstrip("/")
            except (KeyError, TypeError) as e:
                raise CartaBadResponse(f"The frontend returned a saved file which cannot be read: {result!r}.") from e

        job = ScriptingJob(
            self.session, _scripting_job_id(state), "save", convert_result=path_of, delete_when_done=True
        )
        return finish(job, wait, timeout)

    # ANALYSIS

    def _region_id(self, region: Region | None) -> int:
        if region is None:
            return -1
        # The frontend checks that the image has the region. An image which is spatially matched to another image shares the regions of that image.
        if region.session is not self.session:
            raise CartaValidationFailed("The region belongs to another session.")
        return region.region_id

    def _plane_settings(self, channel: int | None, polarization: Polarization | None) -> dict[str, Any]:
        """Return the settings of an analysis which choose the channel and the polarization. The frontend uses those which the image shows for the others."""
        settings: dict[str, Any] = {}
        if channel is not None:
            settings["channel"] = self._check_channel(channel)
        if polarization is not None:
            settings["stokes"] = _polarization_name(Polarization(polarization))
        return settings

    def _check_channel(self, channel: int) -> int:
        depth = self.depth
        if channel >= depth:
            raise CartaValidationFailed(
                f"Channel {channel} is not a channel of the image, which has channels 0 to {depth - 1}."
            )
        return int(channel)

    @overload
    def statistics(
        self,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> RegionStatistics: ...
    @overload
    def statistics(
        self,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def statistics(
        self,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> RegionStatistics | ScriptingJob: ...

    @validate(
        NoneOr(InstanceOf(Region)),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Constant(Polarization)),
        Boolean(),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def statistics(
        self,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> RegionStatistics | ScriptingJob:
        """Compute the statistics of a region, or of the whole image, in one channel.

        CARTA computes the statistics in the backend, as the statistics widget of the GUI does, but no widget needs to be open.

        Use a region without emission to measure the noise, for example to draw contours at 3, 5 and 10 times the rms. The rms of the whole image includes the emission.

        The statistics are computed from the pixels which are not NaN.

        Parameters
        ----------
        region : {0}
            A rectangle, ellipse, annulus or polygon region of this image, or of the image which it is spatially matched to. The default is the whole image.
        channel : {1}
            The channel. The default is the channel which the image shows. The image does not move to it.
        polarization : {2}
            The polarization. The default is the polarization which the image shows.
        quantiles : {3}
            Whether to compute the median, the quartiles and the median absolute deviation too, which takes longer. The default is ``False``.
        wait : {4}
            Whether to wait for the statistics. The default is ``True``.
        timeout : {5}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.RegionStatistics` or :obj:`carta.jobs.ScriptingJob`
            The statistics if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns them.

        Raises
        ------
        CartaValidationFailed
            If the region belongs to another session or is not a closed region, or if the image does not have the polarization.
        CartaActionFailed
            If the frontend cannot start the job, for example if the image or the region was closed.
        CartaJobFailed
            If the job fails, for example because the image was closed. The exception's ``reason`` says why, such as ``"image_closed"``.
        CartaJobTimeout
            If the statistics are not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = self._plane_settings(channel, polarization)
        if quantiles:
            settings["quantiles"] = True
        state = self.session.call_action(
            "scripting.startRegionStatistics", self.image_id, self._region_id(region), settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "statistics",
            convert_result=RegionStatistics._from_frontend,
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def spectral_profile(
        self,
        region: Region | None = None,
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> SpectralProfile: ...
    @overload
    def spectral_profile(
        self,
        region: Region | None = None,
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def spectral_profile(
        self,
        region: Region | None = None,
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpectralProfile | ScriptingJob: ...

    @validate(
        NoneOr(InstanceOf(Region)),
        NoneOr(Constant(Statistic, exclude=(Statistic.NAN_COUNT,))),
        NoneOr(CHANNEL_RANGE),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def spectral_profile(
        self,
        region: Region | None = None,
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpectralProfile | ScriptingJob:
        """Compute the spectral profile of a region, or of the whole image: one value of a statistic for each channel.

        CARTA computes the profile in the backend, as the spectral profiler of the GUI does, but no widget needs to be open. A large cube can take a while; the progress is reported while the profile streams in.

        The spectral coordinate of the profile is the one which the image shows. Set it first with :obj:`carta.image.Image.set_spectral_coordinate` and :obj:`carta.image.Image.set_spectral_system`, for example to get velocities.

        Parameters
        ----------
        region : {0}
            A point, rectangle, ellipse, annulus or polygon region of this image, or of the image which it is spatially matched to. The default is the whole image.
        statistic : {1}
            The statistic of the region for each channel. The default is :obj:`carta.constants.Statistic.MEAN` for a closed region and the whole image. A point region has only :obj:`carta.constants.Statistic.SUM`, its pixel value.
        channels : {2}
            The channels, as a ``range`` of consecutive channels, such as ``range(10, 20)``, or as ``(first, last)``, in which *last* is included. The default is all channels.
        polarization : {3}
            The polarization. The default is the polarization which the image shows.
        wait : {4}
            Whether to wait for the profile. The default is ``True``.
        timeout : {5}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.SpectralProfile` or :obj:`carta.jobs.ScriptingJob`
            The profile if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it.

        Raises
        ------
        CartaValidationFailed
            If the region belongs to another session or is not a point or closed region, or if the statistic is not available for the region.
        CartaActionFailed
            If the frontend cannot start the job, for example if the image is not a cube.
        CartaJobFailed
            If the job fails, for example because the image was closed. The exception's ``reason`` says why, such as ``"image_closed"``.
        CartaJobTimeout
            If the profile is not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = self._plane_settings(None, polarization)
        if statistic is not None:
            settings["statistic"] = str(Statistic(statistic))
        if channels is not None:
            first, last = _channel_range(self, channels)
            settings["channels"] = {"min": first, "max": last}
        state = self.session.call_action(
            "scripting.startSpectralProfile", self.image_id, self._region_id(region), settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "spectral profile",
            convert_result=lambda result: SpectralProfile._from_frontend(result, self.session),
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def spatial_profile(
        self,
        region: Region,
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> SpatialProfile: ...
    @overload
    def spatial_profile(
        self,
        region: Region,
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def spatial_profile(
        self,
        region: Region,
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpatialProfile | ScriptingJob: ...

    @validate(
        InstanceOf(Region),
        NoneOr(Number(1, 20, step=1)),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def spatial_profile(
        self,
        region: Region,
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpatialProfile | ScriptingJob:
        """Compute the values along a line or polyline region, in one channel.

        CARTA computes the profile in the backend, as the spatial profiler of the GUI does, but no widget needs to be open.

        The values of a line go from its end point to its start point, and the offset is 0 at its center. Those of a polyline go the other way, from its first point to its last, and the distance is 0 at the first point. A PV image along the same region has the same direction.

        Parameters
        ----------
        region : {0}
            A line or polyline region of this image, or of the image which it is spatially matched to.
        width : {1}
            The number of pixels across the line which the values are averaged over. The default is the width which the region has in the GUI.
        channel : {2}
            The channel. The default is the channel which the image shows. The image does not move to it.
        polarization : {3}
            The polarization. The default is the polarization which the image shows.
        wait : {4}
            Whether to wait for the profile. The default is ``True``.
        timeout : {5}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.SpatialProfile` or :obj:`carta.jobs.ScriptingJob`
            The profile if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it.

        Raises
        ------
        CartaValidationFailed
            If the region belongs to another session or is not a line or polyline region.
        CartaActionFailed
            If the frontend cannot start the job, for example if the image or the region was closed.
        CartaJobFailed
            If the job fails, for example because the image was closed. The exception's ``reason`` says why, such as ``"image_closed"``.
        CartaJobTimeout
            If the profile is not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = self._plane_settings(channel, polarization)
        if width is not None:
            settings["width"] = int(width)
        state = self.session.call_action(
            "scripting.startSpatialProfile", self.image_id, self._region_id(region), settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "spatial profile",
            convert_result=SpatialProfile._from_frontend,
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def photometry(
        self,
        region: Region,
        method: Literal["point source", "aperture", "region"],
        *,
        statistic: Statistic | None = None,
        images: Collection[Image] | None = None,
        polarization: Polarization | None = None,
        channel: int | None = None,
        background: Literal[0, "fit", "ring"] | Region | None = None,
        ring: tuple[float, float] | None = None,
        background_statistic: Literal["median", "mean"] = "median",
        gain: float | None = None,
        position: Literal["automatic", "region center"] = "automatic",
        nearby: Collection[Region] = (),
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> Photometry: ...
    @overload
    def photometry(
        self,
        region: Region,
        method: Literal["point source", "aperture", "region"],
        *,
        statistic: Statistic | None = None,
        images: Collection[Image] | None = None,
        polarization: Polarization | None = None,
        channel: int | None = None,
        background: Literal[0, "fit", "ring"] | Region | None = None,
        ring: tuple[float, float] | None = None,
        background_statistic: Literal["median", "mean"] = "median",
        gain: float | None = None,
        position: Literal["automatic", "region center"] = "automatic",
        nearby: Collection[Region] = (),
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def photometry(
        self,
        region: Region,
        method: Literal["point source", "aperture", "region"],
        *,
        statistic: Statistic | None = None,
        images: Collection[Image] | None = None,
        polarization: Polarization | None = None,
        channel: int | None = None,
        background: Literal[0, "fit", "ring"] | Region | None = None,
        ring: tuple[float, float] | None = None,
        background_statistic: Literal["median", "mean"] = "median",
        gain: float | None = None,
        position: Literal["automatic", "region center"] = "automatic",
        nearby: Collection[Region] = (),
        wait: bool = True,
        timeout: float | None = None,
    ) -> Photometry | ScriptingJob: ...

    @validate(
        InstanceOf(Region),
        NoneOr(OneOf(*_PHOTOMETRY_METHODS)),
        NoneOr(Constant(Statistic, exclude=[s for s in Statistic if s not in PHOTOMETRY_STATISTICS])),
        # The class Image does not exist yet here, so the method checks that the views are images.
        NoneOr(
            IterableOf(
                Union(InstanceOf(View), description="an instance of :obj:`carta.image.Image`"),
                min_size=1,
                unordered=True,
            )
        ),
        NoneOr(Constant(Polarization)),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Union(OneOf(0, "fit", "ring"), InstanceOf(Region))),
        NoneOr(IterableOf(Number(1, 20), min_size=2, max_size=2)),
        OneOf("median", "mean"),
        NoneOr(Number.POSITIVE),
        OneOf("automatic", "region center"),
        IterableOf(InstanceOf(Region), unordered=True),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def photometry(
        self,
        region: Region,
        method: Literal["point source", "aperture", "region"] | None = None,
        *,
        statistic: Statistic | None = None,
        images: Collection[Image] | None = None,
        polarization: Polarization | None = None,
        channel: int | None = None,
        background: Literal[0, "fit", "ring"] | Region | None = None,
        ring: tuple[float, float] | None = None,
        background_statistic: Literal["median", "mean"] = "median",
        gain: float | None = None,
        position: Literal["automatic", "region center"] = "automatic",
        nearby: Collection[Region] = (),
        wait: bool = True,
        timeout: float | None = None,
    ) -> Photometry | ScriptingJob:
        """Measure the brightness of a source, in one image or at several times.

        One image without a time axis gives one value. The images of a time series, or an image with a time axis, give a value for each time: a light curve.

        CARTA measures in the backend, as the photometry widget of the GUI does, but no widget needs to be open, and the images do not move to another time.

        The region has the same place on the sky in each image. It does not follow a source which moves.

        Parameters
        ----------
        region : {0}
            A point, rectangle, ellipse, annulus or polygon region of this image, or of the image which it is spatially matched to.
        method : {1}
            How to measure; it must be given. ``"point source"`` fits the brightness of a source with the shape of the beam of each image, at one position in the region, and gives the errors from the noise around it. An extended source looks too faint with it. ``"aperture"`` adds the pixels in the region, also for an extended source or for an image without a beam, takes out the *background*, and gives errors. A pixel on the edge counts with the part inside, so the sum can differ a little from that of :obj:`carta.image.Image.statistics`. For a point region, the aperture is an ellipse with radii of 1.5 beams. ``"region"`` computes the mean or the maximum of the pixels in the region, without errors.
        statistic : {2}
            The statistic for the method ``"region"``. The default is :obj:`carta.constants.Statistic.MEAN`.
        images : {3}
            The open images to measure, in any order. An image with a time axis gives a point for each of its times. The default is the time series of the session (see :obj:`carta.session.Session.set_time_series`) if this image is in it, or else this image, at all of its times. ``[image]`` measures only this image, also if it is in the time series. Several images need times.
        polarization : {4}
            The polarization of all images. The default is the polarization which this image shows. A point source and an aperture cannot be measured in a computed polarization, such as the linear polarized intensity, because its noise is not around 0. Measure Q and U instead.
        channel : {5}
            The channel of this image. The images which are spectrally matched to it use the matched channel, and the others the channel which they show. By default each image uses the channel which it shows.
        background : {6}
            What is taken out of the brightness. For the method ``"point source"``: 0 (the default), or ``"fit"`` to fit a constant in each image too. For the method ``"aperture"``: ``"ring"`` for the pixels around the region, another region of this image with an area, such as an annulus, or 0 for nothing. The default is 0 if all images have a beam, because a ring can add brightness to the images of an interferometer, and else ``"ring"``.
        ring : {7}
            Where the ring around the region begins and ends for the method ``"aperture"``, in sizes of the region, from 1 to 20. The default is 1.5 to 2.5, or more if that has less than the area of 20 beams. The errors come from the noise in it, also if the background is 0.
        background_statistic : {8}
            How the level of the background is measured for the method ``"aperture"``: ``"median"`` (the default) of the pixels which are not more than 3 sigma away, or ``"mean"`` of all pixels, for images where most pixels have the same value.
        gain : {9}
            The electrons for one unit of the image, for the method ``"aperture"``. With it, the errors have the noise of the photons of the source. Without it, they are too small for a bright source in an image of a camera. The header of the image is not used.
        position : {10}
            Where the source is, for the methods ``"point source"`` and ``"aperture"``. ``"automatic"`` (the default) finds it in the region from all images in which it is bright enough, and measures each time at this one position on the sky. If it is too faint in all images, the center of the region is used, and the ``notes`` of the result say so. ``"region center"`` always uses the center of the region, for a source whose position you know. A point region is the position itself.
        nearby : {11}
            Regions of this image which mark what is near the source and does not belong to it. For the method ``"aperture"``, the pixels of these regions, which must have an area, are left out of the background. For the method ``"point source"``, a point region is another point source: its brightness is fitted together with that of the source, and also its place, up to half a beam from the point, if *position* is ``"automatic"``. The pixels of a region with an area are left out. Neither counts as noise. By default there are none.
        wait : {12}
            Whether to wait for the result. The default is ``True``.
        timeout : {13}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.Photometry` or :obj:`carta.jobs.ScriptingJob`
            The result if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it.

        Raises
        ------
        CartaValidationFailed
            If no method is given, if the statistic, the background or the position does not belong to the method, if the region or an image belongs to another session, or if one of several images does not have a time.
        CartaActionFailed
            If the frontend cannot start the job, for example if an image or the region was closed.
        CartaJobFailed
            If the job fails, for example because an image was closed. The exception's ``reason`` says why, such as ``"image_closed"``. A single time which cannot be measured does not make the job fail: its point has a ``problem``.
        CartaJobTimeout
            If the result is not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        if method is None:
            raise CartaValidationFailed(
                "Choose the method of the photometry: 'point source' for a source which is not larger than the beam, 'aperture' for the sum in the region, or 'region' for a statistic of its pixels."
            )
        if method != "region" and statistic is not None:
            raise CartaValidationFailed(f"The method '{method}' has no statistic. Use the method 'region' for one.")
        if method == "region" and background is not None:
            raise CartaValidationFailed("The method 'region' has no background. Use the method 'aperture' for one.")
        if method == "point source" and background not in (None, 0, "fit"):
            raise CartaValidationFailed("The background of a point source is 0 or 'fit'.")
        if method == "aperture" and background == "fit":
            raise CartaValidationFailed("Only the method 'point source' fits a background.")
        if method != "aperture" and (ring is not None or background_statistic != "median" or gain is not None):
            raise CartaValidationFailed("Only the method 'aperture' has a ring, a background statistic and a gain.")
        background_region_id = self._region_id(background) if isinstance(background, Region) else None
        if ring is not None and background_region_id is not None:
            raise CartaValidationFailed("Give a ring or a region for the background, and not both.")
        if ring is not None and ring[0] >= ring[1]:
            raise CartaValidationFailed("The ring must end farther out than it begins.")
        if method == "region" and position != "automatic":
            raise CartaValidationFailed("The method 'region' has no position.")
        nearby_ids = [self._region_id(other) for other in nearby]
        if nearby_ids and method == "region":
            raise CartaValidationFailed("The method 'region' has no nearby regions.")
        if images is not None:
            if not all(isinstance(image, Image) for image in images):
                raise CartaValidationFailed("A color blending has no photometry. Give its images.")
            if any(image.session is not self.session for image in images):
                raise CartaValidationFailed("The images must belong to the session of this image.")
        region_id = self._region_id(region)
        settings = {"method": _PHOTOMETRY_METHODS[method], **self._plane_settings(channel, polarization)}
        if method == "point source":
            settings["isBackgroundFitted"] = background == "fit"
        if method == "aperture":
            kind = background if background_region_id is None else "region"
            settings.update(_aperture_settings(kind, background_region_id, ring, background_statistic, gain))
        if method != "region":
            settings["isPositionFitted"] = position == "automatic"
            if nearby_ids:
                settings["nearbyRegionIds"] = nearby_ids
        else:
            settings["statistic"] = str(Statistic.MEAN if statistic is None else Statistic(statistic))
        if images is not None:
            settings["fileIds"] = [image.image_id for image in images]
        state = self.session.call_action(
            "scripting.startPhotometry", self.image_id, region_id, settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "photometry",
            convert_result=lambda result: Photometry._from_frontend(result, self.session),
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @overload
    def histogram(
        self,
        region: Region | None = None,
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> Histogram: ...
    @overload
    def histogram(
        self,
        region: Region | None = None,
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def histogram(
        self,
        region: Region | None = None,
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Histogram | ScriptingJob: ...

    @validate(
        NoneOr(InstanceOf(Region)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Constant(Polarization)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def histogram(
        self,
        region: Region | None = None,
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Histogram | ScriptingJob:
        """Compute the histogram of the pixel values of a region, or of the whole image, in one channel.

        CARTA computes the histogram in the backend, as the histogram widget of the GUI does, but no widget needs to be open.

        Parameters
        ----------
        region : {0}
            A rectangle, ellipse, annulus or polygon region of this image, or of the image which it is spatially matched to. The default is the whole image.
        bins : {1}
            The number of bins. By default the backend chooses it from the number of pixels.
        bounds : {2}
            The range of the bins, as ``(min, max)``. The default is the range of the pixel values.
        channel : {3}
            The channel. The default is the channel which the image shows. The image does not move to it.
        polarization : {4}
            The polarization. The default is the polarization which the image shows.
        wait : {5}
            Whether to wait for the histogram. The default is ``True``.
        timeout : {6}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.Histogram` or :obj:`carta.jobs.ScriptingJob`
            The histogram if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it.

        Raises
        ------
        CartaValidationFailed
            If the region belongs to another session or is not a closed region, or if the minimum of *bounds* is not smaller than the maximum.
        CartaActionFailed
            If the frontend cannot start the job, for example if the image or the region was closed.
        CartaJobFailed
            If the job fails, for example because the image was closed. The exception's ``reason`` says why, such as ``"image_closed"``.
        CartaJobTimeout
            If the histogram is not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = self._plane_settings(channel, polarization)
        if bins is not None:
            settings["bins"] = bins
        if bounds is not None:
            low, high = bounds
            if not low < high:
                raise CartaValidationFailed(
                    f"The minimum of the bounds must be smaller than the maximum, not {bounds}."
                )
            settings["bounds"] = [low, high]
        state = self.session.call_action(
            "scripting.startHistogram", self.image_id, self._region_id(region), settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "histogram",
            convert_result=Histogram._from_frontend,
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @validate(
        Number(0, interval=Number.INCLUDE_MIN, step=1),
        Number(0, interval=Number.INCLUDE_MIN, step=1),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Constant(Polarization)),
        NoneOr(Number.POSITIVE),
    )
    def pixel_value(
        self,
        x: int,
        y: int,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        timeout: float | None = None,
    ) -> PixelValue:
        """Read the value of one pixel, in one channel.

        The cursor and the regions of the GUI are not changed. To read many pixels, read the image file with astropy instead, or save a generated image first with :obj:`carta.image.Image.save`.

        Parameters
        ----------
        x : {0}
            The x coordinate of the pixel.
        y : {1}
            The y coordinate of the pixel.
        channel : {2}
            The channel. The default is the channel which the image shows. The image does not move to it.
        polarization : {3}
            The polarization. The default is the polarization which the image shows.
        timeout : {4}
            The longest time to wait, in seconds. By default there is no limit.

        Returns
        -------
        :obj:`carta.results.PixelValue`
            The value, with its unit.

        Raises
        ------
        CartaValidationFailed
            If the pixel is outside the image, or if the image does not have the channel.
        CartaTimeout
            If the value is not ready after *timeout* seconds. The job which reads it is cancelled.
        """
        x, y = int(x), int(y)
        if x >= self.width or y >= self.height:
            raise CartaValidationFailed(
                f"The pixel ({x}, {y}) is outside the image of {self.width} x {self.height} pixels."
            )
        point = {"regionType": RegionType.POINT, "controlPoints": [{"x": x, "y": y}]}
        settings = {**self._plane_settings(channel, polarization), "shape": point}
        state = self.session.call_action(
            "scripting.startRegionStatistics", self.image_id, None, settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "pixel value",
            convert_result=RegionStatistics._from_frontend,
            delete_when_done=True,
        )
        try:
            stats = job.wait(timeout=timeout)
        except CartaJobTimeout:
            job.cancel()
            raise CartaTimeout(f"The value of the pixel ({x}, {y}) was not ready after {timeout} seconds.") from None
        return PixelValue(
            image_id=self.image_id,
            x=x,
            y=y,
            channel=stats.channel,
            polarization=stats.polarization,
            value=stats[Statistic.MEAN],
            unit=stats.units.get(Statistic.MEAN, ""),
            axis_indices=stats.axis_indices,
        )

    # LINE SEARCH

    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue] | None = None,
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> LineList: ...
    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue] | None = None,
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue] | None = None,
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> LineList | ScriptingJob: ...

    @validate(
        NoneOr(IterableOf(PhysicalQuantity(FREQUENCY), min_size=2, max_size=2)),
        NoneOr(Number()),
        NoneOr(Number(min=1, step=1)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue] | None = None,
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> LineList | ScriptingJob:
        """Search Splatalogue for the spectral lines in the frequency range of this image, or in another range.

        This is the search of the Spectral Line Query widget of the GUI, but the widget is not opened or changed. The frontend sends the query, so the browser which runs CARTA must be able to reach Splatalogue.

        Splatalogue lists lines by their rest frequency. The default range is the frequencies of the channels, without a correction for the velocity of the source: for a source which moves at a radio velocity *v*, divide the frequencies by ``1 - v / c`` and pass them as *frequency_range*.

        Parameters
        ----------
        frequency_range : {0}
            The lowest and the highest rest frequency, as numbers in Hz, strings with a unit such as ``"230.5 GHz"``, or astropy quantities. The range is at most 20 GHz wide. The default is the range which the channels of this image cover, from the spectral coordinate which the image shows; it needs a frequency, velocity or vacuum wavelength coordinate.
        intensity_limit : {1}
            The lowest CDMS/JPL intensity, as log10(nm^2 MHz). By default lines of every intensity are listed, from every line list, as the Spectral Line Query widget does without a limit.
        max_rows : {2}
            The largest number of lines to return. The default is 10000. :obj:`carta.lines.LineList.truncated` says whether there were more.
        wait : {3}
            Whether to wait for the line list. The default is ``True``.
        timeout : {4}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.lines.LineList` or :obj:`carta.jobs.ScriptingJob`
            The lines if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns them.

        Raises
        ------
        CartaValidationFailed
            If the range is not valid or wider than 20 GHz, if the intensity limit is not finite, or if there is no default range because the image has no spectral axis with frequencies.
        CartaActionFailed
            If the frontend cannot start the search, for example if the browser is offline.
        CartaJobFailed
            If the search fails. The exception's ``reason`` is ``"offline"`` if the browser goes offline during the search, and ``"request_failed"`` if Splatalogue cannot be reached or refuses the query.
        CartaJobTimeout
            If the lines are not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        if frequency_range is None:
            axis, reason = self._spectral_axis()
            if axis is None:
                raise CartaValidationFailed(
                    f"This image has no frequency range, because {reason}. Give the frequency_range."
                )
            low, high = _frequency_range(axis)
        else:
            low, high = (FREQUENCY.value_in_unit(f) for f in frequency_range)
        return _search(self.session, low, high, intensity_limit, max_rows, wait, timeout)

    # FITTING

    def _has_square_pixels(self) -> bool:
        """Whether the pixels are square. CARTA can rotate shapes only on such an image."""
        return bool(self.get_value("hasSquarePixels"))

    @overload
    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        offset: float = 0,
        fit_offset: bool = False,
        solver: str = "Cholesky",
        model_image: bool = False,
        residual_image: bool = False,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> ImageFit: ...
    @overload
    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        offset: float = 0,
        fit_offset: bool = False,
        solver: str = "Cholesky",
        model_image: bool = False,
        residual_image: bool = False,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        offset: float = 0,
        fit_offset: bool = False,
        solver: str = "Cholesky",
        model_image: bool = False,
        residual_image: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> ImageFit | ScriptingJob: ...

    @validate(
        Union(Number(min=1, step=1), IterableOf(InstanceOf(Gaussian), min_size=1)),
        NoneOr(InstanceOf(Region)),
        NoneOr(Number(0, interval=Number.INCLUDE_MIN, step=1)),
        NoneOr(Constant(Polarization)),
        Number(),
        Boolean(),
        OneOf(*SOLVERS),
        Boolean(),
        Boolean(),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
        region: Region | None = None,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        offset: float = 0,
        fit_offset: bool = False,
        solver: str = "Cholesky",
        model_image: bool = False,
        residual_image: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> ImageFit | ScriptingJob:
        """Fit 2D Gaussians to the image, or to a region of it, in one channel.

        CARTA fits in the backend, as the Image Fitting dialog of the GUI does, but the dialog is not used or changed.

        Parameters
        ----------
        components : {0}
            The number of Gaussians, whose initial values the backend chooses, or the initial values of each Gaussian as :obj:`carta.fitting.Gaussian` objects. The default is one Gaussian.
        region : {1}
            A rectangle, ellipse, annulus or polygon region of this image, or of the image which it is spatially matched to. The default is the whole image.
        channel : {2}
            The channel. The default is the channel which the image shows. The image does not move to it.
        polarization : {3}
            The polarization, stored or computed. The default is the polarization which the image shows.
        offset : {4}
            The background offset, in the unit of the image. It is the initial value if *fit_offset* is ``True``. The default is 0.
        fit_offset : {5}
            Whether to fit the background offset. The default is ``False``, which keeps it at *offset*, as the Image Fitting dialog does.
        solver : {6}
            The solver. The default is ``"Cholesky"``.
        model_image : {7}
            Whether to make a model image. The default is ``False``.
        residual_image : {8}
            Whether to make a residual image. The default is ``False``.
        wait : {9}
            Whether to wait for the fit. The default is ``True``.
        timeout : {10}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.fitting.ImageFit` or :obj:`carta.jobs.ScriptingJob`
            The fitted components if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns them. The model and residual images are opened in the session, like images which are opened with :obj:`carta.session.Session.open_image` with ``append=True``; the active image does not change.

        Raises
        ------
        CartaValidationFailed
            If the initial values of a Gaussian are not valid, if the offset is not finite, if every parameter is fixed, or if the region belongs to another session or is not a closed region.
        CartaActionFailed
            If the frontend cannot start the fit, for example if the image is already being fitted.
        CartaJobFailed
            If the fit fails, for example if it does not converge. The exception's ``reason`` says why, such as ``"request_failed"``.
        CartaJobTimeout
            If the fit is not done after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings: dict[str, Any] = {
            **self._plane_settings(channel, polarization),
            "offset": float(offset),
            "offsetFixed": not fit_offset,
            "solver": solver,
            "createModelImage": bool(model_image),
            "createResidualImage": bool(residual_image),
        }
        if not isinstance(components, Collection):
            settings["count"] = int(components)
        else:
            settings["components"] = [gaussian._settings(i) for i, gaussian in enumerate(components)]
            if not fit_offset and all(all(c["fixed"]) for c in settings["components"]):
                raise CartaValidationFailed("Every parameter is fixed, so there is nothing to fit.")
        state = self.session.call_action(
            "scripting.startImageFitting", self.image_id, self._region_id(region), settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "fit",
            convert_result=lambda result: ImageFit._from_frontend(result, lambda file_id: Image(self.session, file_id)),
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    # CLOSE

    def close(self) -> None:
        """Close this image."""
        self.session.call_action("closeFile", self._frame, False)
