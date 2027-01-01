"""This module contains region classes which represent single regions or annotations loaded in the session, and a region set class which represents all regions and annotations associated with an image.

Region and annotation objects should not be instantiated directly, and should only be created through methods on the :obj:`carta.region.RegionSet` object.
"""

from __future__ import annotations

import builtins
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, Literal, TYPE_CHECKING, overload

import contextvars
import functools
import math

from ._paths import split_server_path
from .results import _read
from .util import (
    logger,
    Macro,
    BasePathMixin,
    Point as Pt,
    cached,
    CartaActionFailed,
    CartaBadID,
    CartaBadResponse,
    CartaValidationFailed,
)
from .constants import (
    FileType,
    RegionType,
    CoordinateType,
    PointShape,
    TextPosition,
    AnnotationFontStyle,
    AnnotationFont,
    SpatialAxis,
)
from .validation import (
    Parameter,
    validate,
    Constant,
    IterableOf,
    Number,
    String,
    Point,
    NoneOr,
    Boolean,
    OneOf,
    InstanceOf,
    MapOf,
    Color,
    all_optional,
    PhysicalQuantity,
    requires_any_argument,
    Union,
    Size,
)
from .units import ANGLE, AngularSize, angular_size_arcsec, _is_number

if TYPE_CHECKING:
    from ._typing import (
        CoordinatePointValue,
        PhysicalValue,
        PixelOrAngleValue,
        SizePointValue,
        WorldPointValue,
    )
    from .constants import Polarization, Statistic
    from .image import Image
    from .jobs import ScriptingJob
    from .fitting import Gaussian, ImageFit
    from .results import Histogram, Photometry, RegionStatistics, SpatialProfile, SpectralProfile
    from .units import WorldValue


def _is_number_pair(point):
    """Whether a point is a pair of numbers, which are pixel values."""
    try:
        x, y = point
    except (TypeError, ValueError):
        return False
    return _is_number(x) and _is_number(y)


STYLE_RANGES = {
    "lineWidth": (0.5, 10),
    "dashLength": (0, 50),
    "fontSize": (0.5, 100),
    "pointWidth": (0.5, 200),
    "pointGap": (10, 90),
    "pointerWidth": (0, 50),
    "pointerLength": (0, 50),
    "northTextOffset": (-50, 50),
    "eastTextOffset": (-50, 50),
    "auxiliaryLineDashLength": (0, 50),
    "textOffset": (-50, 50),
}
"""The ranges of the styles which the methods of the regions set, by the name in the frontend. CARTA checks them; ``scripts/check_frontend_values.py`` compares this copy, which is for the documentation."""


def _range(name):
    """A number with the range of a style, which CARTA checks."""
    return Number(*STYLE_RANGES[name], enforced=False)


def _offset(point):
    """An offset as the frontend takes it."""
    return None if point is None else {"x": point[0], "y": point[1]}


class _RegionParameter(Parameter):
    """A region object or the ID of a region."""

    def validate(self, value, parent):
        """Check that the value is a region or an ID."""
        if not isinstance(value, Region):
            Number.ID.validate(value, parent)

    @property
    def description(self):
        """Describe the parameter."""
        return "a region or its ID"


def _regions_state(image):
    """The regions of an image and the selection, for the ``describe`` methods."""
    state = {
        "num_regions": image["count"],
        "selected_regions": image["selectedRegionIds"],
        "regions_shared_with": image["sharedWith"],
    }
    if "regions" in image:
        state["regions"] = [
            {
                "region_id": region["regionId"],
                "name": region["name"],
                "region_type": RegionType(region["regionType"]),
                "center": (region["center"]["x"], region["center"]["y"]),
                "size": (region["size"]["x"], region["size"]["y"]),
                **({"inner_size": (inner["x"], inner["y"])} if (inner := region.get("innerSize")) else {}),
                "rotation": region["rotation"],
                "color": region["color"],
                "is_locked": region["isLocked"],
                "is_visible": region["isVisible"],
                "is_selected": region["isSelected"],
                "is_added_by_script": region["isAddedByScript"],
                **({"text": region["text"]} if "text" in region else {}),
            }
            for region in image["regions"]
        ]
    return state


_PIXEL_ACTIONS = frozenset(["setCenter", "setControlPoint", "setControlPoints", "setLength", "setSize"])
"""The actions of a region whose numbers are in pixels."""


class _Conversion:
    """The image whose pixels a method works in, from its first conversion on."""

    def __init__(self, region_set: RegionSet) -> None:
        self.region_set = region_set
        self.owner: Image | None = None
        self.has_changed = False
        """Whether the method has already changed something, so that it cannot start again."""


_conversion: contextvars.ContextVar[_Conversion | None] = contextvars.ContextVar("_conversion", default=None)


def _in_one_image(method):
    """Do the conversions and the changes of a method for the same owner of the regions.

    The user can match the image to another one between a conversion to pixels and the request which uses them. The frontend refuses the request then, and the method starts again once.
    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        region_set = getattr(self, "region_set", self)
        outer = _conversion.get()
        if outer is not None and outer.region_set is region_set:
            return method(self, *args, **kwargs)
        for is_last in (False, True):
            conversion = _Conversion(region_set)
            token = _conversion.set(conversion)
            try:
                return method(self, *args, **kwargs)
            except CartaActionFailed as e:
                if is_last or conversion.has_changed or e.reason != "region_owner_changed":
                    raise
            finally:
                _conversion.reset(token)

    return wrapper


class RegionSet(BasePathMixin):
    """Utility object for collecting region-related image functions.

    Parameters
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this region set.

    Attributes
    ----------
    image : :obj:`carta.image.Image` object
        The image associated with this region set.
    session : :obj:`carta.session.Session` object
        The session object associated with this region set.

    Notes
    -----
    Images which are matched spatially share their regions, and the spatial reference owns them. All positions, sizes and angles of regions in pixels are in the pixels of :obj:`carta.region.RegionSet.owner`, also when a matched image is used to add or read them. World coordinates and angular sizes do not depend on this.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session
        self._base_path = f"{image._base_path}.regionSet"

    @property
    def owner(self) -> Image:
        """The image which owns the regions. Their positions, sizes and angles in pixels are in the pixels of this image.

        Returns
        -------
        :obj:`carta.image.Image` object
            The image to which this image is matched spatially, or this image itself if it is not matched.
        """
        from .image import Image

        reference = self.session.get_value(
            f"frameMap[{self.image.image_id}]", return_path=["spatialReference.frameInfo.fileId?"]
        )["spatialReference.frameInfo.fileId"]
        return self.image if reference is None else Image(self.session, reference)

    def _conversion_owner(self) -> Image:
        """The image to convert to pixels with. The next change of this method is refused if the regions belong to another image by then."""
        conversion = _conversion.get()
        if conversion is None or conversion.region_set is not self:
            return self.owner
        if conversion.owner is None:
            conversion.owner = self.owner
        return conversion.owner

    def _converted_for(self) -> int | None:
        """The ID of the image whose pixels this method has converted to, for the request which uses the numbers."""
        conversion = _conversion.get()
        if conversion is None or conversion.region_set is not self or conversion.owner is None:
            return None
        return conversion.owner.image_id

    def _has_changed(self) -> None:
        """Say that a request of this method has changed something."""
        if (conversion := _conversion.get()) is not None:
            conversion.has_changed = True

    def _in_owner(self, read: Callable[[Image], Any]) -> Any:
        """Read something in the pixels of the owner and convert it with the owner. This reads again if the owner is another one afterwards."""
        owner = self.owner
        for _ in range(3):
            value = read(owner)
            previous, owner = owner, self.owner
            if owner.image_id == previous.image_id:
                return value
        raise CartaActionFailed(
            "The image was matched to other images at the same time.", reason="region_owner_changed"
        )

    @validate(NoneOr(Boolean()))
    def list(self, ignore_cursor: bool | None = True) -> builtins.list[Region]:
        """Return the list of regions associated with this image.

        Parameters
        ----------
        ignore_cursor : {0}
            Ignore the cursor region. This is set by default.

        Returns
        -------
        list of :obj:`carta.region.Region` objects.
        """
        region_list = self.get_value("regionList")
        if ignore_cursor:
            region_list = region_list[1:]
        return Region._from_list(self, region_list)

    @property
    def selected(self) -> builtins.list[Region]:
        """The regions and annotations which are selected in the GUI, by the user or by :obj:`carta.region.RegionSet.select`.

        Returns
        -------
        list of :obj:`carta.region.Region` objects.
            The regions, in the order in which they were selected. The list is empty if none is selected.
        """
        return Region._from_list(
            self, self.get_value("selectedRegionsList", return_path={"id": "regionId", "type": "regionType"})
        )

    @validate(IterableOf(_RegionParameter()))
    def select(self, regions: Collection[Region | int]) -> None:
        """Select regions in the GUI, as a click in the region list does, for example to show the user which one is meant.

        Parameters
        ----------
        regions : {0}
            The regions or their IDs. An empty list selects none.

        Raises
        ------
        CartaValidationFailed
            If the image does not have one of the regions.
        """
        ids = [region.region_id if isinstance(region, Region) else int(region) for region in regions]
        self.session.call_action("scripting.selectRegions", self.image.image_id, ids)

    @validate(Number.ID)
    def get(self, region_id: int) -> Region:
        """Return the region with the given region ID.

        Parameters
        ----------
        region_id : {0}
            The region ID.

        Returns
        -------
        :obj:`carta.region.Region` object
            The region with the given ID.

        Raises
        ------
        CartaBadID
            If there is no region with the given ID.
        """
        try:
            region_type = self.get_value(f"regionMap[{region_id}]", return_path="regionType")
        except (CartaActionFailed, CartaBadResponse) as e:
            raise CartaBadID(f"Could not find region with ID {region_id}.") from e
        return Region._existing(region_type, self, region_id)

    @validate(String())
    def import_from(self, path: str) -> None:
        """Import regions into this image from a file.

        Parameters
        ----------
        path : {0}
            The path to the region file, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.

        Raises
        ------
        CartaActionFailed
            If the file does not exist or is not a region file.
        """
        directory, file_name = split_server_path(path)
        directory = self.session.resolve_file_path(directory)

        file_type = FileType(
            self.session.call_action(
                "backendService.getRegionFileInfo", directory, file_name, return_path="fileInfo.type"
            )
        )

        self.session.call_action("importRegion", directory, file_name, file_type, self.image._frame)

    @validate(
        String(),
        Constant(CoordinateType),
        OneOf(FileType.CRTF, FileType.DS9_REG),
        NoneOr(IterableOf(Number.ID, unordered=True)),
        Boolean(),
    )
    def export_to(
        self,
        path: str,
        coordinate_type: CoordinateType = CoordinateType.WORLD,
        file_type: FileType = FileType.CRTF,
        region_ids: Collection[int] | None = None,
        *,
        overwrite: bool = False,
    ) -> None:
        """Export regions from this image into a file.

        Parameters
        ----------
        path : {0}
            The path where the file should be saved, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        coordinate_type : {1}
            The coordinate type to use (world coordinates by default).
        file_type : {2}
            The region file type to use (CRTF by default).
        region_ids : {3}
            The region IDs to include. By default all regions will be included (except the cursor).
        overwrite : {4}
            Whether to replace a file which exists. The default is ``False``.

        Raises
        ------
        CartaValidationFailed
            If the file exists and *overwrite* is not set (the ``reason`` is ``"file_exists"``), or if the image does not have one of the regions, or has none.
        CartaActionFailed
            If the file cannot be written.
        """
        directory, file_name = split_server_path(path)
        settings = {
            "directory": self.session.resolve_file_path(directory),
            "filename": file_name,
            "fileType": "CRTF" if file_type == FileType.CRTF else "DS9",
            "coordinateType": "world" if coordinate_type == CoordinateType.WORLD else "pixel",
            "canOverwrite": bool(overwrite),
        }
        if region_ids is not None:
            ids = sorted(region_ids) if isinstance(region_ids, (set, frozenset)) else region_ids
            settings["regionIds"] = [int(region_id) for region_id in ids]
        self.session.call_action("scripting.exportRegions", self.image.image_id, settings)

    @validate(
        Constant(RegionType),
        IterableOf(Point.NumericPoint()),
        PhysicalQuantity(ANGLE),
        String(),
    )
    def add_region(
        self,
        region_type: RegionType,
        points: Collection[tuple[float, float]],
        rotation: PhysicalValue = 0,
        name: str = "",
    ) -> Region:
        """Add a new region or annotation to this image.

        This is a generic low-level function. Also see the higher-level functions for adding regions of specific types, such as :obj:`carta.region.RegionSet.add_point`.

        Parameters
        ----------
        region_type : {0}
            The type of the region.
        points : {1}
            The control points defining the region, in the pixels of :obj:`carta.region.RegionSet.owner`. How these values are interpreted depends on the region type.
        rotation : {2}
            The rotation of the region, in degrees. Defaults to zero.
        name : {3}
            The name of the region. Defaults to the empty string.

        Raises
        ------
        CartaValidationFailed
            If a rotation is given and the pixels of the image are not square, because CARTA cannot rotate a region then. The ``reason`` is ``"rotation_unsupported"``.
        """
        return Region._new(self, region_type, points, ANGLE.value_in_unit(rotation), name)

    def _from_world_coordinates(self, points):
        """Internal utility function for coercing world or image coordinates to image coordinates. This is used in various region functions to simplify accepting both world and image coordinates.

        The points provided must either all be world coordinates or all be image coordinates. This can be enforced with the appropriate validation on the calling method.

        If all the points are image coordinates (pairs of numbers), they are returned unchanged. Otherwise they are converted with :obj:`carta.image.Image.from_world_coordinate_points`, and any error, such as a world coordinate outside the permitted range, is raised.

        See also :obj:`carta.region.RegionSet._from_angular_sizes`.

        Parameters
        ----------
        points : iterable of points which are all either world or image coordinates
            The input points.

        Returns
        -------
        iterable of points which are image coordinates
            The output points.
        """
        points = list(points)
        if all(_is_number_pair(p) for p in points):
            return points
        return self._conversion_owner().from_world_coordinate_points(points)

    def _from_angular_sizes(self, points):
        """Internal utility function for coercing angular or pixel sizes to pixel sizes. This is used in various region functions to simplify accepting both angular and pixel sizes.

        The points provided must either all be angular sizes or all be pixel sizes. This can be enforced with the appropriate validation on the calling method.

        If all the points are pixel sizes (pairs of numbers), they are returned unchanged. Otherwise they are converted with :obj:`carta.image.Image.from_angular_size_points`, and any error is raised.

        See also :obj:`carta.region.RegionSet._from_world_coordinates`.

        Parameters
        ----------
        points : iterable of points which are all either angular or pixel sizes
            The input points.

        Returns
        -------
        iterable of points which are pixel sizes
            The output points.
        """
        points = list(points)
        if all(_is_number_pair(p) for p in points):
            return points
        return self._conversion_owner().from_angular_size_points(points)

    def _from_angular_semi_axes(self, points):
        """Internal utility function for coercing the semi-axes of ellipses to pixels, as :obj:`carta.region.RegionSet._from_angular_sizes` does for widths and heights.

        The north-south semi-axis comes first, so it needs the height of a pixel, and not the width.
        """
        sizes = self._from_angular_sizes([(east_west, north_south) for north_south, east_west in points])
        return [(north_south, east_west) for east_west, north_south in sizes]

    @overload
    def add_point(self, center: CoordinatePointValue, annotation: Literal[True], name: str = "") -> PointAnnotation: ...
    @overload
    def add_point(self, center: CoordinatePointValue, annotation: Literal[False] = False, name: str = "") -> Region: ...
    @overload
    def add_point(self, center: CoordinatePointValue, annotation: bool = False, name: str = "") -> Region: ...

    @_in_one_image
    @validate(Point.CoordinatePoint(), Boolean(), String())
    def add_point(self, center: CoordinatePointValue, annotation: bool = False, name: str = "") -> Region:
        """Add a new point region or point annotation to this image.

        Parameters
        ----------
        center : {0}
            The center position.
        annotation : {1}
            Whether the region should be an annotation. Defaults to ``False``.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.Region` or :obj:`carta.region.PointAnnotation` object
            A new region object.
        """
        [center] = self._from_world_coordinates([center])
        region_type = RegionType.ANNPOINT if annotation else RegionType.POINT
        return self.add_region(region_type, [center], name=name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.SizePoint(), PhysicalQuantity(ANGLE), Boolean(), String())
    def add_rectangle(
        self,
        center: CoordinatePointValue,
        size: SizePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> RectangularRegion:
        """Add a new rectangular region or rectangular annotation to this image with the center point and size provided.

        Parameters
        ----------
        center : {0}
            The center position.
        size : {1}
            The size. The two values will be interpreted as the width and height, respectively.
        rotation : {2}
            The rotation, in degrees. Defaults to zero.
        annotation : {3}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.RectangularRegion` object
            A new region object.
        """
        [center] = self._from_world_coordinates([center])
        [size] = self._from_angular_sizes([size])
        region_type = RegionType.ANNRECTANGLE if annotation else RegionType.RECTANGLE
        return self.add_region(region_type, [center, size], rotation, name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.CoordinatePoint(), PhysicalQuantity(ANGLE), Boolean(), String())
    def add_rectangle_from_corners(
        self,
        bottom_left: CoordinatePointValue,
        top_right: CoordinatePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> RectangularRegion:
        """Add a new rectangular region or rectangular annotation to this image with the bottom-left and top-right corners provided.

        Parameters
        ----------
        bottom_left : {0}
            The bottom-left corner position.
        top_right : {1}
            The top-right corner position.
        rotation : {2}
            The rotation, in degrees. Defaults to zero.
        annotation : {3}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.RectangularRegion` object
            A new region object.
        """
        [bottom_left] = self._from_world_coordinates([bottom_left])
        [top_right] = self._from_world_coordinates([top_right])
        center, size = RectangularRegion._center_size_from_corners(bottom_left, top_right)
        return self.add_rectangle(center, size, rotation, annotation, name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.SizePoint(), PhysicalQuantity(ANGLE), Boolean(), String())
    def add_ellipse(
        self,
        center: CoordinatePointValue,
        semi_axes: SizePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> EllipticalRegion:
        """Add a new elliptical region or elliptical annotation to this image with the center point and semi-axes provided.

        Parameters
        ----------
        center : {0}
            The center position.
        semi_axes : {1}
            The semi-axes. The two values will be interpreted as the north-south and east-west axes, respectively.
        rotation : {2}
            The rotation, in degrees. Defaults to zero.
        annotation : {3}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.EllipticalRegion` object
            A new region object.
        """
        [center] = self._from_world_coordinates([center])
        [semi_axes] = self._from_angular_semi_axes([semi_axes])

        region_type = RegionType.ANNELLIPSE if annotation else RegionType.ELLIPSE
        return self.add_region(region_type, [center, semi_axes], rotation, name)

    @_in_one_image
    @validate(
        Point.CoordinatePoint(),
        Point.SizePoint(),
        Point.SizePoint(),
        PhysicalQuantity(ANGLE),
        Boolean(),
        String(),
    )
    def add_annulus(
        self,
        center: CoordinatePointValue,
        semi_axes: SizePointValue,
        inner_semi_axes: SizePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> AnnularRegion:
        """Add a new annular region or annular annotation to this image: the area between two ellipses with the same center, shape and rotation.

        Give two equal values for each pair of semi-axes to make a circular annulus.

        Parameters
        ----------
        center : {0}
            The center position.
        semi_axes : {1}
            The semi-axes of the outer ellipse. The two values will be interpreted as the north-south and east-west axes, respectively.
        inner_semi_axes : {2}
            The semi-axes of the inner ellipse, in the same order. They must be smaller than those of the outer ellipse, and have the same ratio.
        rotation : {3}
            The rotation, in degrees. Defaults to zero.
        annotation : {4}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {5}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.AnnularRegion` object
            A new region object.

        Raises
        ------
        CartaValidationFailed
            If the two ellipses cannot form an annulus.
        """
        [center] = self._from_world_coordinates([center])
        [semi_axes] = self._from_angular_semi_axes([semi_axes])
        [inner_semi_axes] = self._from_angular_semi_axes([inner_semi_axes])

        region_type = RegionType.ANNANNULUS if annotation else RegionType.ANNULUS
        return self.add_region(region_type, [center, semi_axes, inner_semi_axes], rotation, name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.SizePoint(), PhysicalQuantity(ANGLE), Boolean(), String())
    def add_ellipse_from_size(
        self,
        center: CoordinatePointValue,
        size: SizePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> EllipticalRegion:
        """Add a new elliptical region or elliptical annotation to this image with the center point and size provided.

        The width and height will be used to calculate the semi-axes: the north-south semi-axis is equal to half of the height, and the east-west semi-axis is equal to half of the width.

        Parameters
        ----------
        center : {0}
            The center position.
        size : {1}
            The size. The two values will be interpreted as the width and height, respectively.
        rotation : {2}
            The rotation, in degrees. Defaults to zero.
        annotation : {3}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.EllipticalRegion` object
            A new region object.
        """
        [size] = self._from_angular_sizes([size])
        width, height = size
        semi_axes = height / 2, width / 2
        return self.add_ellipse(center, semi_axes, rotation, annotation, name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.CoordinatePoint(), PhysicalQuantity(ANGLE), Boolean(), String())
    def add_ellipse_from_corners(
        self,
        bottom_left: CoordinatePointValue,
        top_right: CoordinatePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> EllipticalRegion:
        """Add a new elliptical region or elliptical annotation to this image with the bottom-left and top-right corners provided.

        Parameters
        ----------
        bottom_left : {0}
            The bottom-left corner position.
        top_right : {1}
            The top-right corner position.
        rotation : {2}
            The rotation, in degrees. Defaults to zero.
        annotation : {3}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.EllipticalRegion` object
            A new region object.
        """
        [bottom_left] = self._from_world_coordinates([bottom_left])
        [top_right] = self._from_world_coordinates([top_right])
        center, size = RectangularRegion._center_size_from_corners(bottom_left, top_right)
        return self.add_ellipse_from_size(center, size, rotation, annotation, name)

    @_in_one_image
    @validate(
        Union(IterableOf(Point.NumericPoint(), 3), IterableOf(Point.WorldCoordinatePoint(), 3)), Boolean(), String()
    )
    def add_polygon(
        self,
        points: Collection[tuple[float, float]] | Collection[WorldPointValue],
        annotation: bool = False,
        name: str = "",
    ) -> PolygonRegion:
        """Add a new polygonal region or polygonal annotation to this image.

        Parameters
        ----------
        points : {0}
            The positions of the vertices, either all in world coordinates or all in image coordinates.
        annotation : {1}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.PolygonRegion` object
            A new region object.
        """
        points = self._from_world_coordinates(points)
        region_type = RegionType.ANNPOLYGON if annotation else RegionType.POLYGON
        return self.add_region(region_type, points, name=name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.CoordinatePoint(), Boolean(), String())
    def add_line(
        self, start: CoordinatePointValue, end: CoordinatePointValue, annotation: bool = False, name: str = ""
    ) -> LineRegion:
        """Add a new line region or line annotation to this image.

        Parameters
        ----------
        start : {0}
            The start position.
        end : {1}
            The end position.
        annotation : {2}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {3}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.LineRegion` object
            A new region object.
        """
        [start] = self._from_world_coordinates([start])  # Parsed separately in case they are mismatched
        [end] = self._from_world_coordinates([end])  # Parsed separately in case they are mismatched
        region_type = RegionType.ANNLINE if annotation else RegionType.LINE
        return self.add_region(region_type, [start, end], name=name)

    @_in_one_image
    @validate(
        Union(IterableOf(Point.NumericPoint(), 3), IterableOf(Point.WorldCoordinatePoint(), 3)), Boolean(), String()
    )
    def add_polyline(
        self,
        points: Collection[tuple[float, float]] | Collection[WorldPointValue],
        annotation: bool = False,
        name: str = "",
    ) -> PolylineRegion:
        """Add a new polyline region or polyline annotation to this image.

        Parameters
        ----------
        points : {0}
            The positions of the vertices, either all in world coordinates or all in image coordinates.
        annotation : {1}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.PolylineRegion` object
            A new region object.
        """
        points = self._from_world_coordinates(points)
        region_type = RegionType.ANNPOLYLINE if annotation else RegionType.POLYLINE
        return self.add_region(region_type, points, name=name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.CoordinatePoint(), String())
    def add_vector(self, start: CoordinatePointValue, end: CoordinatePointValue, name: str = "") -> VectorAnnotation:
        """Add a new vector annotation to this image.

        Parameters
        ----------
        start : {0}
            The start position.
        end : {1}
            The end position.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.VectorAnnotation` object
            A new region object.
        """
        [start] = self._from_world_coordinates([start])  # Parsed separately in case they are mismatched
        [end] = self._from_world_coordinates([end])  # Parsed separately in case they are mismatched
        return self.add_region(RegionType.ANNVECTOR, [start, end], name=name)

    @validate(Point.CoordinatePoint(), NoneOr(Point.SizePoint()), NoneOr(String()), PhysicalQuantity(ANGLE), String())
    def add_text(
        self,
        center: CoordinatePointValue,
        size: SizePointValue | None = None,
        text: str | None = None,
        rotation: PhysicalValue = 0,
        name: str = "",
    ) -> TextAnnotation:
        """Add a new text annotation to this image.

        Without a *size*, the box is as large as the text, for example ``add_text((64, 100), text="S1")``.

        Parameters
        ----------
        center : {0}
            The center position.
        size : {1}
            The width and the height of the box. By default the box fits the text. Unlike the other regions, a text has the same size on the screen at every zoom level, so these are pixels of the screen and not of the image. The box breaks the lines at its width and leaves out the lines which do not fit; then a warning is logged.
        text : {2}
            The text content to display. It is needed.
        rotation : {3}
            The rotation, in degrees. Defaults to zero.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.TextAnnotation` object
            A new region object.
        """
        if text is None:
            raise CartaValidationFailed("Give the text.")
        region = self._add_text(center, (100, 30) if size is None else size, text, rotation, name)
        if size is None:
            region.fit_to_text()
        else:
            region._warn_if_cut_off()
        return region

    @_in_one_image
    def _add_text(self, center, size, text, rotation=0, name=""):
        """Add a text annotation without a check of its size."""
        [center] = self._from_world_coordinates([center])
        [size] = self._from_angular_sizes([size])
        region = self.add_region(RegionType.ANNTEXT, [center, size], rotation, name)
        region.set_text(text)
        return region

    @_in_one_image
    @validate(Point.CoordinatePoint(), Number(), String())
    def add_compass(self, center: CoordinatePointValue, length: float, name: str = "") -> CompassAnnotation:
        """Add a new compass annotation to this image.

        Parameters
        ----------
        center : {0}
            The origin position of the compass.
        length : {1}
            The length of the compass points, in pixels.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.CompassAnnotation` object
            A new region object.
        """
        [center] = self._from_world_coordinates([center])
        return self.add_region(RegionType.ANNCOMPASS, [center, (length, length)], name=name)

    @_in_one_image
    @validate(Point.CoordinatePoint(), Point.CoordinatePoint(), String())
    def add_ruler(self, start: CoordinatePointValue, end: CoordinatePointValue, name: str = "") -> RulerAnnotation:
        """Add a new ruler annotation to this image.

        Parameters
        ----------
        start : {0}
            The start position.
        end : {1}
            The end position.
        name : {2}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.RulerAnnotation` object
            A new region object.
        """
        [start] = self._from_world_coordinates([start])  # Parsed separately in case they are mismatched
        [end] = self._from_world_coordinates([end])  # Parsed separately in case they are mismatched
        return self.add_region(RegionType.ANNRULER, [start, end], name=name)

    @validate(Boolean())
    def clear(self, *, shared: bool = False) -> None:
        """Delete all regions and annotations of this image, also those which the user has drawn.

        Images which are spatially matched have the same regions, so this deletes them on every one of these images. Then *shared* must be set. To delete only the regions which a script made, keep the objects and use :obj:`carta.region.Region.delete`.

        Parameters
        ----------
        shared : {0}
            Whether to delete the regions although other open images have them too. The default is ``False``.

        Raises
        ------
        CartaActionFailed
            If other open images have the same regions and *shared* is not set. The ``reason`` is ``"regions_shared"``.
        """
        self.session.call_action("scripting.clearRegions", self.image.image_id, {"canDeleteShared": bool(shared)})


class Region(BasePathMixin):
    """Utility object which provides access to one region associated with an image.

    Parameters
    ----------
    region_set : :obj:`carta.region.RegionSet` object
        The region set containing this region.
    region_id : integer
        The ID of this region.

    Attributes
    ----------
    region_set : :obj:`carta.region.RegionSet` object
        The region set containing this region.
    region_id : integer
        The ID of this region.
    session : :obj:`carta.session.Session` object
        The session object associated with this region.
    """

    CUSTOM_CLASS = {}
    """Mapping of :obj:`carta.constants.RegionType` types to region and annotation classes. This mapping is used to select the appropriate subclass when a region or annotation object is constructed in the wrapper."""

    FRONTEND_RUNTIME_TYPE = "RegionStore"
    """The frontend runtime class which receives requests for this region."""

    def __init_subclass__(cls, **kwargs):
        """Automatically register subclasses in mapping from region types to classes."""
        super().__init_subclass__(**kwargs)

        for t in cls.REGION_TYPES:
            Region.CUSTOM_CLASS[t] = cls

    def __init__(self, region_set: RegionSet, region_id: int) -> None:
        self.region_set = region_set
        self.session = region_set.session
        self.region_id = region_id

        self._base_path = f"{region_set._base_path}.regionMap[{region_id}]"
        self._region = Macro("", self._base_path)

    def __repr__(self):
        """A representation with the class, the region ID, and the region type if it is already cached. It sends no request to the frontend."""
        region_type = getattr(self, "_cache", {}).get("region_type")
        type_part = f", type={region_type.label}" if region_type is not None else ""
        return f"{type(self).__name__}(region_id={self.region_id}{type_part})"

    def _identity(self):
        """The values which identify this region in its session.

        Images which are spatially matched share the region set of their spatial reference, so a region is identified by its ID alone. The cursor region (ID 0) is the exception: each image which is not matched has its own, so its image ID is part of its identity.
        """
        image_id = self.region_set.image.image_id if self.region_id == 0 else None
        return (self.region_id, image_id)

    def __eq__(self, other: object) -> bool:
        """Whether *other* is the same region of the same session.

        Two regions are equal if they belong to the same :obj:`carta.session.Session` object and have the same region ID, whichever image they were reached through, because images which are spatially matched share their regions. Cursor regions (ID 0) are only equal if they also belong to the same image.
        """
        if not isinstance(other, Region):
            return NotImplemented
        return other.session is self.session and other._identity() == self._identity()

    def __hash__(self) -> int:
        """A hash of the session and the region ID, and for the cursor region the image ID."""
        return hash((id(self.session), *self._identity()))

    # CREATE OR CONNECT

    @classmethod
    @validate(Constant(RegionType))
    def region_class(cls, region_type: RegionType) -> type[Region]:
        """The region class associated for this type.

        Not every type maps to a specific class; some types have no specific functionality and use the default :obj:`carta.region.Region` class.

        Parameters
        ----------
        region_type : {0}
            The region type.

        Returns
        -------
        class object
            The region class.
        """
        region_type = RegionType(region_type)
        return cls.CUSTOM_CLASS.get(region_type, Region)

    @classmethod
    @validate(Constant(RegionType), InstanceOf(RegionSet), Number())
    def _existing(cls, region_type: RegionType, region_set: RegionSet, region_id: int) -> Region:
        """Create a region object corresponding to an existing region.

        This is an internal helper method which should not be used directly.

        Parameters
        ----------
        region_type : {0}
            The region type.
        region_set : {1}
            The region set containing the region.
        region_id : {2}
            The ID of the region.

        Returns
        -------
        :obj:`carta.region.Region` object
            The region object.
        """
        region_type = RegionType(region_type)
        region = cls.region_class(region_type)(region_set, region_id)
        # The type of a region cannot change, so store it to save a request.
        region._cache = {"region_type": region_type}
        return region

    @classmethod
    @validate(
        InstanceOf(RegionSet),
        Constant(RegionType),
        IterableOf(Point.NumericPoint()),
        Number(),
        String(),
    )
    def _new(
        cls,
        region_set: RegionSet,
        region_type: RegionType,
        points: Collection[tuple[float, float]],
        rotation: float = 0,
        name: str = "",
    ) -> Region:
        """Create a new region.

        This is an internal helper method which should not be used directly.

        Parameters
        ----------
        region_set : {0}
            The region set in which to create this region.
        region_type : {1}
            The region type.
        points : {2}
            The control points, in pixels. These may be coordinates or sizes; how they are interpreted depends on the region type.
        rotation : {3}
            The rotation, in degrees. Defaults to zero.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.Region` object
            The region object.
        """
        region_type = RegionType(region_type)
        points = [Pt(*point) for point in points]
        owner_id = region_set._converted_for()
        if owner_id is None:
            region_id = region_set.call_action(
                "addRegionAsync", region_type, points, rotation, name, return_path="regionId"
            )
        else:
            region_id = region_set.session.call_action(
                "scripting.addRegion",
                region_set.image.image_id,
                owner_id,
                region_type,
                points,
                rotation,
                name,
                response_expected=True,
            )
            region_set._has_changed()
        return cls._existing(region_type, region_set, region_id)

    @classmethod
    @validate(InstanceOf(RegionSet), IterableOf(MapOf(String(), Number(), required_keys={"type", "id"})))
    def _from_list(cls, region_set: RegionSet, region_list: Collection[Mapping[str, Any]]) -> list[Region]:
        """Create region objects corresponding to a list of existing regions in a single region set.

        This is an internal helper method which should not be used directly.

        Parameters
        ----------
        region_set : {0}
            The region set which contains these regions.
        region_list : {1}
            A list of dictionaries containing region types and IDs.

        Returns
        -------
        iterable of :obj:`carta.region.Region` objects
            The region objects.
        """
        return [cls._existing(r["type"], region_set, r["id"]) for r in region_list]

    # GET PROPERTIES

    @property
    @cached
    def region_type(self) -> RegionType:
        """The region type.

        Returns
        -------
        :obj:`carta.constants.RegionType` object
            The type.
        """
        return RegionType(self.get_value("regionType"))

    @property
    def center(self) -> tuple[float, float]:
        """The center position, in the pixels of :obj:`carta.region.RegionSet.owner`.

        Returns
        -------
        number
            The X coordinate of the center position.
        number
            The Y coordinate of the center position.
        """
        return Pt(**self.get_value("center")).as_tuple()

    @property
    def wcs_center(self) -> tuple[WorldValue, WorldValue]:
        """The center position, in world coordinates.

        Returns
        -------
        :obj:`carta.units.WorldValue`
            The X coordinate of the center position.
        :obj:`carta.units.WorldValue`
            The Y coordinate of the center position.
        """
        [center] = self.region_set._in_owner(lambda owner: owner.to_world_coordinate_points([self.center]))
        return center

    @property
    def control_points(self) -> list[tuple[float, float]]:
        """The control points.

        Returns
        -------
        iterable of tuples of two numbers
            The control points, in pixels.
        """
        return [Pt(**p).as_tuple() for p in self.get_value("controlPoints")]

    @property
    def name(self) -> str:
        """The name.

        Returns
        -------
        string
            The name.
        """
        return self.get_value("name")

    @property
    def color(self) -> str:
        """The color.

        Returns
        -------
        string
            The color.
        """
        return self.get_value("color")

    # SET PROPERTIES

    def _call(self, path: str, *args: Any, **kwargs: Any) -> Any:
        # After a conversion to pixels, CARTA refuses the change if the regions belong to another image by then.
        owner_id = self.region_set._converted_for()
        if owner_id is None or path not in _PIXEL_ACTIONS:
            return super()._call(path, *args, **kwargs)
        self.session.call_action(
            "scripting.changeRegion", self.region_set.image.image_id, owner_id, self.region_id, path, list(args)
        )
        self.region_set._has_changed()

    @_in_one_image
    @validate(Point.CoordinatePoint())
    def set_center(self, center: CoordinatePointValue) -> None:
        """Set the center position.

        Both image and world coordinates are accepted, but both values must match.

        Parameters
        ----------
        center : {0}
            The new center position.
        """
        [center] = self.region_set._from_world_coordinates([center])
        self.call_action("setCenter", Pt(*center))

    @_in_one_image
    @validate(Point.SizePoint())
    def translate(self, delta: SizePointValue) -> None:
        """Translate the region by the measurement provided.

        Both pixel and angular measurements are accepted, but both values must match.

        Parameters
        ----------
        delta : {0}
            The translation distance.
        """
        # The conversion comes first, so that the center is read in the same pixels.
        [(dx, dy)] = self.region_set._from_angular_sizes([delta])
        cx, cy = self.center
        self.set_center((cx + dx, cy + dy))

    @validate(Number(), Point.NumericPoint())
    def set_control_point(self, index: int, point: tuple[float, float]) -> None:
        """Update the value of a single control point.

        Parameters
        ----------
        index : {0}
            The index of the control point to update.
        point : {1}
            The new value for the control point, in pixels.
        """
        self.call_action("setControlPoint", index, Pt(*point))

    @validate(IterableOf(Point.NumericPoint()))
    def set_control_points(self, points: Collection[tuple[float, float]]) -> None:
        """Update all the control points.

        Parameters
        ----------
        points : {0}
            The new control points, in pixels.
        """
        self.call_action("setControlPoints", [Pt(*p) for p in points])

    @validate(String())
    def set_name(self, name: str) -> None:
        """Set the name.

        Parameters
        ----------
        name : {0}
            The new name.
        """
        self.call_action("setName", name)

    def _set_style(self, **styles: Any) -> None:
        """Change styles of this region in one call. Styles which are ``None`` keep their value. CARTA refuses all of them if one is not valid."""
        settings = {name: value for name, value in styles.items() if value is not None}
        self.session.call_action("scripting.setRegionStyle", self.region_set.image.image_id, self.region_id, settings)

    @validate(Color())
    def set_color(self, color: str) -> None:
        """Set the color.

        Parameters
        ----------
        color : {0}
            The new color.
        """
        self.call_action("setColor", color)

    def lock(self) -> None:
        """Lock this region."""
        self.call_action("setLocked", True)

    def unlock(self) -> None:
        """Unlock this region."""
        self.call_action("setLocked", False)

    def center_view(self) -> None:
        """Center the image view on this region."""
        self.call_action("focusCenter")

    # IMPORT AND EXPORT

    @validate(String(), Constant(CoordinateType), OneOf(FileType.CRTF, FileType.DS9_REG), Boolean())
    def export_to(
        self,
        path: str,
        coordinate_type: CoordinateType = CoordinateType.WORLD,
        file_type: FileType = FileType.CRTF,
        *,
        overwrite: bool = False,
    ) -> None:
        """Export this region into a file.

        Parameters
        ----------
        path : {0}
            The path where the file should be saved, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        coordinate_type : {1}
            The coordinate type to use (world coordinates by default).
        file_type : {2}
            The region file type to use (CRTF by default).
        overwrite : {3}
            Whether to replace a file which exists. The default is ``False``.
        """
        self.region_set.export_to(path, coordinate_type, file_type, [self.region_id], overwrite=overwrite)

    def delete(self) -> None:
        """Delete this region."""
        self.region_set.call_action("deleteRegion", self._region)

    # ANALYSIS

    @overload
    def statistics(
        self,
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
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> RegionStatistics | ScriptingJob: ...

    def statistics(
        self,
        *,
        channel: int | None = None,
        polarization: Polarization | None = None,
        quantiles: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> RegionStatistics | ScriptingJob:
        """Compute the statistics of this region in one channel.

        This is :obj:`carta.image.Image.statistics` of the image of this region set, with this region. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.results.RegionStatistics` or :obj:`carta.jobs.ScriptingJob`
            The statistics if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.statistics(
            self, channel=channel, polarization=polarization, quantiles=quantiles, wait=wait, timeout=timeout
        )

    @overload
    def spectral_profile(
        self,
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
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpectralProfile | ScriptingJob: ...

    def spectral_profile(
        self,
        statistic: Statistic | None = None,
        *,
        channels: range | Sequence[int] | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpectralProfile | ScriptingJob:
        """Compute the spectral profile of this region.

        This is :obj:`carta.image.Image.spectral_profile` of the image of this region set, with this region. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.results.SpectralProfile` or :obj:`carta.jobs.ScriptingJob`
            The profile if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.spectral_profile(
            self, statistic, channels=channels, polarization=polarization, wait=wait, timeout=timeout
        )

    @overload
    def spatial_profile(
        self,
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
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpatialProfile | ScriptingJob: ...

    def spatial_profile(
        self,
        *,
        width: int | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> SpatialProfile | ScriptingJob:
        """Compute the values along this line or polyline region, in one channel.

        This is :obj:`carta.image.Image.spatial_profile` of the image of this region set, with this region. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.results.SpatialProfile` or :obj:`carta.jobs.ScriptingJob`
            The profile if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.spatial_profile(
            self, width=width, channel=channel, polarization=polarization, wait=wait, timeout=timeout
        )

    @overload
    def photometry(
        self,
        method: Literal["point source", "aperture", "mean", "maximum"],
        *,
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
        method: Literal["point source", "aperture", "mean", "maximum"],
        *,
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
        method: Literal["point source", "aperture", "mean", "maximum"],
        *,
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

    def photometry(
        self,
        method: Literal["point source", "aperture", "mean", "maximum"] | None = None,
        *,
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
        """Measure the brightness of the source in this region, in one image or at several times.

        This is :obj:`carta.image.Image.photometry` of the image of this region set, with this region. See it for the parameters and the exceptions. The *method* must be given: ``"point source"``, ``"aperture"``, ``"mean"`` or ``"maximum"``.

        Returns
        -------
        :obj:`carta.results.Photometry` or :obj:`carta.jobs.ScriptingJob`
            The result if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.photometry(
            self,
            method,
            images=images,
            polarization=polarization,
            channel=channel,
            background=background,
            ring=ring,
            background_statistic=background_statistic,
            gain=gain,
            position=position,
            nearby=nearby,
            wait=wait,
            timeout=timeout,
        )

    @overload
    def histogram(
        self,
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
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Histogram | ScriptingJob: ...

    def histogram(
        self,
        *,
        bins: int | None = None,
        bounds: tuple[float, float] | None = None,
        channel: int | None = None,
        polarization: Polarization | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Histogram | ScriptingJob:
        """Compute the histogram of the pixel values of this region, in one channel.

        This is :obj:`carta.image.Image.histogram` of the image of this region set, with this region. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.results.Histogram` or :obj:`carta.jobs.ScriptingJob`
            The histogram if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.histogram(
            self, bins=bins, bounds=bounds, channel=channel, polarization=polarization, wait=wait, timeout=timeout
        )

    @overload
    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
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

    def fit_gaussians(
        self,
        components: int | Sequence[Gaussian] = 1,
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
        """Fit 2D Gaussians to this region, in one channel.

        This is :obj:`carta.image.Image.fit_gaussians` of the image of this region set, with this region. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.fitting.ImageFit` or :obj:`carta.jobs.ScriptingJob`
            The fitted components if *wait* is ``True``, otherwise the job.
        """
        return self.region_set.image.fit_gaussians(
            components,
            self,
            channel=channel,
            polarization=polarization,
            offset=offset,
            fit_offset=fit_offset,
            solver=solver,
            model_image=model_image,
            residual_image=residual_image,
            wait=wait,
            timeout=timeout,
        )


class HasSizeMixin:
    """This is a mixin class for regions which have a size (all of them except for point regions and annotations). These regions also have a line style.

    Subclasses which have size functions partially implemented natively should use this mixin and override unimplemented functions as appropriate.
    """

    # GET PROPERTIES

    @property
    def size(self) -> tuple[float, float]:
        """The size, in pixels.

        Returns
        -------
        number
            The width.
        number
            The height.
        """
        size = self.get_value("size")
        return Pt(**size).as_tuple()

    @property
    def wcs_size(self) -> tuple[str, str]:
        """The size, in angular size units.

        Returns
        -------
        string
            The width.
        string
            The height.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information.
        """
        owner = self.region_set.owner
        owner._require_wcs_for_angular_sizes()
        size = self.get_value("wcsSize")
        x, y = (owner._converted_angular_size(size[k]) for k in ("x", "y"))
        return (f'{x}"', f'{y}"')

    @property
    def line_width(self) -> float:
        """The line width.

        Returns
        -------
        number
            The line width, in pixels.
        """
        return self.get_value("lineWidth")

    @property
    def dash_length(self) -> float:
        """The dash length.

        Returns
        -------
        number
            The dash length, in pixels.
        """
        return self.get_value("dashLength")

    # SET PROPERTIES

    @_in_one_image
    @validate(Point.SizePoint())
    def set_size(self, size: SizePointValue) -> None:
        """Set the size.

        Both pixel and angular sizes are accepted, but both values must match.

        Signs will be ignored; only the magnitudes of the values will be used.

        Parameters
        ----------
        size : {0}
            The new size.
        """
        [(w, h)] = self.region_set._from_angular_sizes([size])
        self.call_action("setSize", Pt(abs(w), abs(h)))

    @validate(Number.POSITIVE)
    def scale(self, factor: float) -> None:
        """Scale by the factor provided.

        Parameters
        ----------
        factor : {0}
            The scaling factor to apply to the region.
        """
        w, h = self.size
        self.set_size((factor * w, factor * h))

    def _copy_line_style_to(self, other):
        """Give another region the line width and dash length of this region.

        This does not use :obj:`set_line_style`, because a region read from a file can have a style outside the ranges which it accepts.
        """
        other._set_line_style_unchecked(self.line_width, self.dash_length)

    def _set_line_style_unchecked(self, line_width, dash_length):
        """Set the line width and dash length without checking their ranges."""
        self.call_action("setLineWidth", line_width)
        self.call_action("setDashLength", dash_length)

    @requires_any_argument()
    @validate(*all_optional(_range("lineWidth"), _range("dashLength")))
    def set_line_style(self, line_width: float | None = None, dash_length: float | None = None) -> None:
        """Set the line style.

        All parameters are optional. Omitted properties will be left unmodified.

        To set the line color, see :obj:`carta.region.Region.set_color`.

        Parameters
        ----------
        line_width : {0}
            The new line width, in pixels.
        dash_length : {1}
            The new dash length, in pixels.
        """
        self._set_style(lineWidth=line_width, dashLength=dash_length)


class HasRotationMixin:
    """This is a mixin class for regions which can be rotated natively."""

    # GET PROPERTIES

    @property
    def rotation(self) -> float:
        """The rotation, in degrees.

        Returns
        -------
        number
            The rotation.
        """
        return self.get_value("rotation")

    # SET PROPERTIES

    def _set_rotation(self, rotation: float) -> None:
        image_id = self.region_set.image.image_id
        self.session.call_action("scripting.setRegionRotation", image_id, self.region_id, rotation)

    @validate(PhysicalQuantity(ANGLE))
    def set_rotation(self, angle: PhysicalValue) -> None:
        """Set the rotation.

        Parameters
        ----------
        angle : {0}
            The new rotation, in degrees.

        Raises
        ------
        CartaValidationFailed
            If the pixels of the image are not square, because CARTA cannot rotate a region then. The ``reason`` is ``"rotation_unsupported"``.
        """
        self._set_rotation(ANGLE.value_in_unit(angle))

    @validate(PhysicalQuantity(ANGLE))
    def rotate(self, rotation: PhysicalValue) -> None:
        """Rotate this region anticlockwise by the angle provided.

        The rotation provided will be added to the current rotation of the region.

        Parameters
        ----------
        rotation : {0}
            The rotation to apply, in degrees.

        Raises
        ------
        CartaValidationFailed
            If the pixels of the image are not square, because CARTA cannot rotate a region then.
        """
        self._set_rotation(self.rotation + ANGLE.value_in_unit(rotation))


class HasVerticesMixin:
    """This is a mixin class for regions which are defined by an arbitrary number of vertices (polygons and polylines). It assumes that all control points of the region should be interpreted as coordinates."""

    # GET PROPERTIES

    @property
    def center(self) -> tuple[float, float]:
        """The geometric center, in image coordinates.

        This overrides the native behaviour of the frontend (which returns the center point of the region bounding box).

        Returns
        -------
        number
            The X coordinate of the geometric center.
        number
            The Y coordinate of the geometric center.
        """
        all_vx, all_vy = zip(*self.vertices)
        return (sum(all_vx) / len(all_vx), sum(all_vy) / len(all_vy))

    @property
    def vertices(self) -> list[tuple[float, float]]:
        """The vertices, in image coordinates.

        This is an alias of :obj:`carta.region.Region.control_points`.

        Returns
        -------
        iterable of tuples of two numbers
            The vertices.
        """
        return self.control_points

    @property
    def wcs_vertices(self) -> list[tuple[WorldValue, WorldValue]]:
        """The vertices, in world coordinates.

        Returns
        -------
        list of tuples of two :obj:`carta.units.WorldValue` objects
            The vertices.
        """
        return self.region_set._in_owner(lambda owner: owner.to_world_coordinate_points(self.control_points))

    # SET PROPERTIES

    @_in_one_image
    @validate(Number(), Point.CoordinatePoint())
    def set_vertex(self, index: int, point: CoordinatePointValue) -> None:
        """Update the value of a single vertex.

        Parameters
        ----------
        index : {0}
            The index of the vertex to update.
        point : {1}
            The new value for the vertex, in image or world coordinates.
        """
        [point] = self.region_set._from_world_coordinates([point])
        self.set_control_point(index, point)

    @_in_one_image
    @validate(Union(IterableOf(Point.NumericPoint(), 3), IterableOf(Point.WorldCoordinatePoint(), 3)))
    def set_vertices(self, points: Collection[tuple[float, float]] | Collection[WorldPointValue]) -> None:
        """Update all the vertices.

        Both image and world coordinates are accepted, but all values must match.

        Parameters
        ----------
        points : {0}
            The new vertices, in image or world coordinates.
        """
        points = self.region_set._from_world_coordinates(points)
        self.set_control_points(points)

    @_in_one_image
    @validate(Point.SizePoint())
    def set_size(self, size: SizePointValue) -> None:
        """Set the size.

        The size of a polygon or polyline region is computed as the size of its bounding box.

        The region will be scaled to the size provided, with the geometric center preserved.

        Both pixel and angular sizes are accepted, but both values must match.

        Signs will be ignored; only the magnitudes of the values will be used.

        This function will have no effect if any component of either the existing size or the provided size is zero.

        Parameters
        ----------
        size : {0}
            The new width and height, in that order.
        """
        [(nw, nh)] = self.region_set._from_angular_sizes([size])
        w, h = self.size
        # No-op
        if all((nw, nh, w, h)):
            fx, fy = abs(nw / w), abs(nh / h)
            cx, cy = self.center
            new_vertices = [((vx - cx) * fx + cx, (vy - cy) * fy + cy) for (vx, vy) in self.vertices]
            self.set_vertices(new_vertices)

    @_in_one_image
    @validate(Point.CoordinatePoint())
    def set_center(self, center: CoordinatePointValue) -> None:
        """Set the geometric center.

        Each vertex in the region will be translated by the difference between the current geometric center and the position provided, so that the relative positions of the vertices are preserved.

        Both image and world coordinates are accepted, but both values must match.

        Parameters
        ----------
        center : {0}
            The new center position.
        """
        [(nx, ny)] = self.region_set._from_world_coordinates([center])
        cx, cy = self.center
        new_vertices = [(vx + nx - cx, vy + ny - cy) for (vx, vy) in self.vertices]
        self.set_vertices(new_vertices)

    @validate(PhysicalQuantity(ANGLE))
    def rotate(self, rotation: PhysicalValue) -> None:
        """Rotate this region anticlockwise by the angle provided.

        Polygonal and polyline regions do not store a separate rotation property, and cannot be rotated natively. The rotation provided will be applied to each vertex relative to the geometric center of the region.

        Parameters
        ----------
        rotation : {0}
            The rotation to apply, in degrees.
        """
        cx, cy = self.center
        deltas = [(x - cx, y - cy) for (x, y) in self.vertices]

        rot = math.radians(ANGLE.value_in_unit(rotation))
        sin_rot, cos_rot = math.sin(rot), math.cos(rot)

        new_vertices = []

        for dx, dy in deltas:
            x = cx + dx * cos_rot - dy * sin_rot
            y = cy + dy * cos_rot + dx * sin_rot
            new_vertices.append((x, y))

        self.set_vertices(new_vertices)


class HasEndpointsMixin:
    """This is a mixin class for regions which are defined by two endpoints. It assumes that the region has two control points and both should be interpreted as coordinates."""

    # GET PROPERTIES

    @property
    def endpoints(self) -> list[tuple[float, float]]:
        """The endpoints, in image coordinates.

        This is an alias of :obj:`carta.region.Region.control_points`.

        Returns
        -------
        iterable containing two tuples of two numbers
            The endpoints.
        """
        return self.control_points

    @property
    def wcs_endpoints(self) -> list[tuple[WorldValue, WorldValue]]:
        """The endpoints, in world coordinates.

        Returns
        -------
        list containing two tuples of two :obj:`carta.units.WorldValue` objects
            The endpoints.
        """
        return self.region_set._in_owner(lambda owner: owner.to_world_coordinate_points(self.control_points))

    @property
    def length(self) -> float:
        """The Euclidean distance between the endpoints, in pixels.

        Returns
        -------
        float
            The length.
        """
        return math.hypot(*self.size)

    @property
    def wcs_length(self) -> str:
        """The Euclidean distance between the endpoints, in angular size units.

        Returns
        -------
        string
            The length.
        """
        arcsec_size = [AngularSize.from_string(s).arcsec for s in self.wcs_size]
        return str(AngularSize.from_arcsec(math.hypot(*arcsec_size)))

    # SET PROPERTIES

    @_in_one_image
    @requires_any_argument()
    @validate(*all_optional(Point.CoordinatePoint(), Point.CoordinatePoint()))
    def set_endpoints(self, start: CoordinatePointValue | None = None, end: CoordinatePointValue | None = None) -> None:
        """Update the endpoints.

        Both parameters are optional. If an endpoint is omitted, it will not be modified.

        Both image and world coordinates are accepted, but both values in each point must match.

        Parameters
        ----------
        start : {0}
            The new start position, in image or world coordinates.
        end : {1}
            The new end position, in image or world coordinates.
        """
        points = [(i, point) for i, point in enumerate((start, end)) if point is not None]
        points = [(i, *self.region_set._from_world_coordinates([point])) for i, point in points]
        for i, point in points:
            self.set_control_point(i, point)

    @_in_one_image
    @validate(Size())
    def set_length(self, length: PixelOrAngleValue) -> None:
        """Update the length.

        Parameters
        ----------
        length : {0}
            The new length, in pixels or angular size units.
        """
        if not _is_number(length):
            self.region_set._conversion_owner()
            length = self.length * angular_size_arcsec(length) / AngularSize.from_string(self.wcs_length).arcsec

        rad = math.radians(self.rotation)

        self.set_size((length * math.sin(rad), -1 * length * math.cos(rad)))


class HasFontMixin:
    """This is a mixin class for annotations which have font properties."""

    # GET PROPERTIES

    @property
    def font_size(self) -> float:
        """The font size.

        Returns
        -------
        number
            The font size, in pixels.
        """
        return self.get_value("fontSize")

    @property
    def font_style(self) -> AnnotationFontStyle:
        """The font style.

        Returns
        -------
        :obj:`carta.constants.AnnotationFontStyle`
            The font style.
        """
        return AnnotationFontStyle(self.get_value("fontStyle"))

    @property
    def font(self) -> AnnotationFont:
        """The font.

        Returns
        -------
        :obj:`carta.constants.AnnotationFont`
            The font.
        """
        return AnnotationFont(self.get_value("font"))

    # SET PROPERTIES

    @requires_any_argument()
    @validate(*all_optional(Constant(AnnotationFont), _range("fontSize"), Constant(AnnotationFontStyle)))
    def set_font(
        self,
        font: AnnotationFont | None = None,
        font_size: float | None = None,
        font_style: AnnotationFontStyle | None = None,
    ) -> None:
        """Set the font properties.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        font : {0}
            The font face.
        font_size : {1}
            The font size, in pixels.
        font_style : {2}
            The font style.
        """
        self._set_style(font=font, fontSize=font_size, fontStyle=font_style)


class HasPointerMixin:
    """This is a mixin class for annotations which have a pointer style."""

    # GET PROPERTIES

    @property
    def pointer_width(self) -> float:
        """The pointer width.

        Returns
        -------
        number
            The pointer width, in pixels.
        """
        return self.get_value("pointerWidth")

    @property
    def pointer_length(self) -> float:
        """The pointer length.

        Returns
        -------
        number
            The pointer length, in pixels.
        """
        return self.get_value("pointerLength")

    # SET PROPERTIES

    @requires_any_argument()
    @validate(*all_optional(_range("pointerWidth"), _range("pointerLength")))
    def set_pointer_style(self, pointer_width: float | None = None, pointer_length: float | None = None) -> None:
        """Set the pointer style.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        pointer_width : {0}
            The pointer width, in pixels.
        pointer_length : {1}
            The pointer length, in pixels.
        """
        self._set_style(pointerWidth=pointer_width, pointerLength=pointer_length)


class LineRegion(HasEndpointsMixin, HasRotationMixin, HasSizeMixin, Region):
    """A line region or annotation."""

    REGION_TYPES = (RegionType.LINE, RegionType.ANNLINE)
    """The region types corresponding to this class."""

    # CONVERSION

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polyline(self, oversampling: bool = False, density: float = 10, delete: bool = False) -> PolylineRegion:
        """Create a new polyline region with the same dimensions and style as this line region or annotation.

        This function does not delete the original region by default.

        Parameters
        ----------
        oversampling : {0}
            Whether to add more vertices to the polyline, using the configured per-degree density. By default the polyline will only have three vertices: the endpoints and the center.
        density : {1}
            The approximate number of vertices to add per degree of the line length (the default is 10). Vertices will divide the line into equal segments. This parameter is ignored if oversampling is disabled.
        delete : {2}
            Whether to delete the original region.

        Returns
        -------
        :obj:`carta.region.PolylineRegion` object
            A new region object.
        """

        # The endpoints of a line have the rotation already applied, so we can use them as-is
        (sx, sy), (ex, ey) = self.endpoints

        # Number of points excluding the end point
        # The frontend requires polylines to have at least 3 points, so we *must* include the center (for now)
        num_points = 2

        if oversampling:
            # Adjust to approximate points per degree
            arcsec_l = AngularSize.from_string(self.wcs_length).arcsec
            num_points = max(round(arcsec_l * density / 3600), 2)

        # Plot points on line
        points = []
        dx, dy = (ex - sx) / num_points, (ey - sy) / num_points

        for i in range(num_points + 1):
            points.append((sx + i * dx, sy + i * dy))

        polyline = self.region_set.add_polyline(
            points, annotation=(self.region_type == RegionType.ANNLINE), name=self.name
        )

        polyline.set_color(self.color)
        self._copy_line_style_to(polyline)

        if delete:
            self.delete()

        return polyline


class PolylineRegion(HasVerticesMixin, HasSizeMixin, Region):
    """A polyline region or annotation."""

    REGION_TYPES = (RegionType.POLYLINE, RegionType.ANNPOLYLINE)
    """The region types corresponding to this class."""


class PolygonRegion(HasVerticesMixin, HasSizeMixin, Region):
    """A polygonal region or annotation."""

    REGION_TYPES = (RegionType.POLYGON, RegionType.ANNPOLYGON)
    """The region types corresponding to this class."""


class RectangularRegion(HasRotationMixin, HasSizeMixin, Region):
    """A rectangular region or annotation."""

    REGION_TYPES = (RegionType.RECTANGLE, RegionType.ANNRECTANGLE)
    """The region types corresponding to this class."""

    @staticmethod
    def _center_size_from_corners(bottom_left, top_right):
        """Internal utility function for calculating a center point and a size from a bottom-left and top-right corner.

        The corner points provided must be in image coordinates, and the returned center and size values are in image coordinates and pixel sizes, respectively.

        Parameters
        ----------
        bottom_left : pair of numbers
            The bottom-left corner in image coordinates.
        top_right : pair of numbers
            The top-right corner in image coordinates.

        Returns
        -------
        pair of numbers
            The center point in image coordinates.
        pair of numbers
            The size in pixels.
        """
        bl_x, bl_y = bottom_left
        tr_x, tr_y = top_right
        w, h = tr_x - bl_x, tr_y - bl_y
        center = w / 2 + bl_x, h / 2 + bl_y
        return center, (w, h)

    # GET PROPERTIES

    @property
    def corners(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """The corner positions, in image coordinates.

        Returns
        -------
        iterable containing two tuples of two numbers
            The bottom-left and top-right corner positions, in image coordinates.
        """
        cx, cy = self.center
        w, h = self.size
        dx, dy = w / 2, h / 2
        return ((cx - dx, cy - dy), (cx + dx, cy + dy))

    @property
    def wcs_corners(self) -> list[tuple[WorldValue, WorldValue]]:
        """The corner positions, in world coordinates.

        Returns
        -------
        list containing two tuples of two :obj:`carta.units.WorldValue` objects
            The bottom-left and top-right corner positions, in world coordinates.
        """
        return self.region_set._in_owner(lambda owner: owner.to_world_coordinate_points(self.corners))

    # SET PROPERTIES

    @_in_one_image
    @requires_any_argument()
    @validate(*all_optional(Point.CoordinatePoint(), Point.CoordinatePoint()))
    def set_corners(
        self, bottom_left: CoordinatePointValue | None = None, top_right: CoordinatePointValue | None = None
    ) -> None:
        """Update the corner positions.

        Both parameters are optional. If a position is omitted, it will not be modified.

        The corner positions will be used to calculate the updated center position and size.

        Both image and world coordinates are accepted, but both values in each point must match.

        Parameters
        ----------
        bottom_left : {0}
            The new bottom-left corner position, in image or world coordinates.
        top_right : {1}
            The new top-right corner position, in image or world coordinates.
        """

        if bottom_left is not None:
            [bottom_left] = self.region_set._from_world_coordinates([bottom_left])
        if top_right is not None:
            [top_right] = self.region_set._from_world_coordinates([top_right])
        # The present corners are read after the conversion, so that they are in the same pixels.
        if bottom_left is None:
            bottom_left = self.corners[0]
        elif top_right is None:
            top_right = self.corners[1]

        center, size = self._center_size_from_corners(bottom_left, top_right)
        self.set_control_points([center, size])

    # CONVERSION

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polygon(self, oversampling: bool = False, density: float = 10, delete: bool = False) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this rectangular region or annotation.

        This function does not delete the original region by default.

        Parameters
        ----------
        oversampling : {0}
            Whether to add vertices to the sides of the rectangle, using the configured per-degree density. By default the polygon will only have four vertices at the corners.
        density : {1}
            The approximate number of vertices to add per degree of the rectangle perimeter (the default is 10). Vertices will divide each face into equal segments. This parameter is ignored if oversampling is disabled.
        delete : {2}
            Whether to delete the original region.

        Returns
        -------
        :obj:`carta.region.PolygonRegion` object
            A new region object.
        """
        cx, cy = self.center
        w, h = self.size
        rot = math.radians(self.rotation)

        # Number of points per face (just starting corner by default)
        num_points_x = 1
        num_points_y = 1

        if oversampling:
            # Adjust to approximate points per degree
            arcsec_w, arcsec_h = (AngularSize.from_string(s).arcsec for s in self.wcs_size)
            num_points_x = max(round(arcsec_w * density / 3600), 1)
            num_points_y = max(round(arcsec_h * density / 3600), 1)

        # The four corners relative to the center, before rotation
        corners = (
            (-w / 2, -h / 2),
            (-w / 2, h / 2),
            (w / 2, h / 2),
            (w / 2, -h / 2),
        )

        # Number of points per face, clockwise from bottom left corner
        face_points = (num_points_y, num_points_x, num_points_y, num_points_x)

        # All points relative to the center
        deltas = []

        # Plot points on faces (each face includes the start corner and excludes the end corner)
        for (sx, sy), (ex, ey), num in zip(corners, corners[1:] + corners[:1], face_points):
            dx, dy = (ex - sx) / num, (ey - sy) / num
            for i in range(num):
                deltas.append((sx + i * dx, sy + i * dy))

        # The final points, after rotation and translation
        points = []

        sin_rot, cos_rot = math.sin(rot), math.cos(rot)

        for dx, dy in deltas:
            x = cx + dx * cos_rot - dy * sin_rot
            y = cy + dy * cos_rot + dx * sin_rot
            points.append((x, y))

        polygon = self.region_set.add_polygon(
            points, annotation=(self.region_type == RegionType.ANNRECTANGLE), name=self.name
        )

        polygon.set_color(self.color)
        self._copy_line_style_to(polygon)

        if delete:
            self.delete()

        return polygon


class HasSemiAxesMixin(HasSizeMixin):
    """This is a mixin class for ellipses, whose size the frontend gives as semi-axes."""

    # GET PROPERTIES

    @property
    def semi_axes(self) -> tuple[float, float]:
        """The semi-axes, in pixels.

        The north-south semi-axis is equal to half of the height, and the east-west semi-axis is equal to half of the width.

        Returns
        -------
        number
            The north-south semi-axis, in pixels.
        number
            The east-west semi-axis, in pixels.
        """
        return super().size

    @property
    def wcs_semi_axes(self) -> tuple[str, str]:
        """The semi-axes, in angular size units.

        The north-south semi-axis is equal to half of the height, and the east-west semi-axis is equal to half of the width.

        Returns
        -------
        string
            The north-south semi-axis, in angular size units.
        string
            The east-west semi-axis, in angular size units.
        """
        return super().wcs_size

    @property
    def size(self) -> tuple[float, float]:
        """The size, in pixels.

        The width is equal to twice the east-west semi-axis, and the height is equal to twice the north-south semi-axis.

        Returns
        -------
        number
            The width.
        number
            The height.
        """
        semi_ns, semi_ew = self.semi_axes
        return (semi_ew * 2, semi_ns * 2)

    @property
    def wcs_size(self) -> tuple[str, str]:
        """The size, in angular size units.

        The width is equal to twice the east-west semi-axis, and the height is equal to twice the north-south semi-axis.

        Returns
        -------
        string
            The width.
        string
            The height.
        """
        # The conversion gives numbers in arcseconds; they are formatted as for the other regions.
        [(width, height)] = self.region_set._in_owner(lambda owner: owner.to_angular_size_points([self.size]))
        return (f'{width}"', f'{height}"')

    # SET PROPERTIES

    @_in_one_image
    @validate(Point.SizePoint())
    def set_semi_axes(self, semi_axes: SizePointValue) -> None:
        """Set the semi-axes.

        Both pixel and angular sizes are accepted, but both values must match.

        Parameters
        ----------
        size : {0}
            The new north-south and east-west semi-axes, in that order.
        """
        [semi_axes] = self.region_set._from_angular_semi_axes([semi_axes])
        super().set_size(semi_axes)

    @_in_one_image
    @validate(Point.SizePoint())
    def set_size(self, size: SizePointValue) -> None:
        """Set the size.

        The width and height will be used to calculate the semi-axes: the north-south semi-axis is equal to half of the height, and the east-west semi-axis is equal to half of the width.

        Both pixel and angular sizes are accepted, but both values must match.

        Parameters
        ----------
        size : {0}
            The new width and height, in that order.
        """
        [size] = self.region_set._from_angular_sizes([size])
        width, height = size
        super().set_size([height / 2, width / 2])


class EllipticalRegion(HasRotationMixin, HasSemiAxesMixin, Region):
    """An elliptical region or annotation."""

    REGION_TYPES = (RegionType.ELLIPSE, RegionType.ANNELLIPSE)
    """The region types corresponding to this class."""

    # CONVERSION

    @validate(*all_optional(Number(min=4), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polygon(self, num_vertices: int | None = None, density: float = 10, delete: bool = False) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this elliptical region or annotation, approximating the shape of the ellipse.

        This function does not delete the original region by default.

        By default, the number of vertices to use for the approximation is derived from the angular size of the ellipse circumference and the configured number of vertices per degree, with a minimum of 12. Vertices will be distributed more densely near the major axis and more sparsely near the minor axis.

        Parameters
        ----------
        num_vertices : {0}
            The number of vertices to use. If this parameter is not provided, the number is calculated dynamically from the configured density and the region size.
        density : {1}
            The approximate number of vertices to add per degree of the ellipse circumference (the default is 10). This parameter is ignored if an exact number of vertices is provided.
        delete : {2}
            Whether to delete the original region.

        Returns
        -------
        :obj:`carta.region.PolygonRegion` object
            A new region object.
        """
        cx, cy = self.center
        b, a = self.semi_axes
        rot = math.radians(self.rotation)

        if num_vertices is None:
            # Semi-axes in arcseconds
            wcs_b, wcs_a = (AngularSize.from_string(ax).arcsec for ax in self.wcs_semi_axes)
            perimeter = math.pi * (3 * (wcs_a + wcs_b) - math.sqrt((3 * wcs_a + wcs_b) * (3 * wcs_b + wcs_a)))
            # Approximately 10 vertices per degree (minimum: 12)
            num_vertices = max(round(density * perimeter / 3600), 12)

        angles = [i * 2 * math.pi / num_vertices for i in range(num_vertices)]

        points = []
        sin_rot, cos_rot = math.sin(rot), math.cos(rot)

        for theta in angles:
            rot_a = a * math.cos(theta)
            rot_b = b * math.sin(theta)
            x = cx + cos_rot * rot_a - sin_rot * rot_b
            y = cy + sin_rot * rot_a + cos_rot * rot_b
            points.append((x, y))

        polygon = self.region_set.add_polygon(
            points, annotation=(self.region_type == RegionType.ANNELLIPSE), name=self.name
        )

        polygon.set_color(self.color)
        self._copy_line_style_to(polygon)

        if delete:
            self.delete()

        return polygon


class AnnularRegion(HasRotationMixin, HasSemiAxesMixin, Region):
    """An annular region or annotation: the area between two ellipses with the same center, shape and rotation.

    The size and the semi-axes are those of the outer ellipse. If they are changed, the inner ellipse is scaled with them.
    """

    REGION_TYPES = (RegionType.ANNULUS, RegionType.ANNANNULUS)
    """The region types corresponding to this class."""

    # GET PROPERTIES

    @property
    def inner_semi_axes(self) -> tuple[float, float]:
        """The semi-axes of the inner ellipse, in pixels.

        Returns
        -------
        number
            The north-south semi-axis, in pixels.
        number
            The east-west semi-axis, in pixels.
        """
        return Pt(**self.get_value("innerSize")).as_tuple()

    @property
    def wcs_inner_semi_axes(self) -> tuple[str, str]:
        """The semi-axes of the inner ellipse, in angular size units.

        Returns
        -------
        string
            The north-south semi-axis, in angular size units.
        string
            The east-west semi-axis, in angular size units.

        Raises
        ------
        CartaValidationFailed
            If the image has no valid WCS information.
        """
        image = self.region_set.owner
        image._require_wcs_for_angular_sizes()
        size = self.get_value("wcsInnerSize")
        x, y = (image._converted_angular_size(size[k]) for k in ("x", "y"))
        return (f'{x}"', f'{y}"')

    # SET PROPERTIES

    @validate(Point.SizePoint())
    def set_inner_semi_axes(self, inner_semi_axes: SizePointValue) -> None:
        """Set the semi-axes of the inner ellipse. The outer ellipse stays as it is.

        Both pixel and angular sizes are accepted, but both values must match. To change both ellipses, use :obj:`carta.region.AnnularRegion.set_axes`.

        Parameters
        ----------
        inner_semi_axes : {0}
            The new north-south and east-west semi-axes, in that order. They must be smaller than those of the outer ellipse, and have the same ratio.

        Raises
        ------
        CartaValidationFailed
            If the two ellipses cannot form an annulus.
        """
        self.set_axes(self.semi_axes, inner_semi_axes)

    @_in_one_image
    @validate(Point.SizePoint(), Point.SizePoint())
    def set_axes(self, semi_axes: SizePointValue, inner_semi_axes: SizePointValue) -> None:
        """Set the semi-axes of both ellipses.

        Parameters
        ----------
        semi_axes : {0}
            The new north-south and east-west semi-axes of the outer ellipse, in that order.
        inner_semi_axes : {1}
            The new semi-axes of the inner ellipse, in the same order. They must be smaller than those of the outer ellipse, and have the same ratio.

        Raises
        ------
        CartaValidationFailed
            If the two ellipses cannot form an annulus. Nothing changes then.
        """
        [outer] = self.region_set._from_angular_semi_axes([semi_axes])
        [inner] = self.region_set._from_angular_semi_axes([inner_semi_axes])
        image_id = self.region_set.image.image_id
        owner_id = self.region_set._converted_for()
        self.session.call_action(
            "scripting.setAnnulusAxes",
            image_id,
            self.region_id,
            Pt(*outer),
            Pt(*inner),
            *([] if owner_id is None else [owner_id]),
        )


class PointAnnotation(Region):
    """A point annotation."""

    REGION_TYPES = (RegionType.ANNPOINT,)
    """The region types corresponding to this class."""
    FRONTEND_RUNTIME_TYPE = "PointAnnotationStore"

    # GET PROPERTIES

    @property
    def point_shape(self) -> PointShape:
        """The point shape.

        Returns
        -------
        :obj:`carta.constants.PointShape` object
            The point shape.
        """
        return PointShape(self.get_value("pointShape"))

    @property
    def point_width(self) -> float:
        """The point width.

        Returns
        -------
        number
            The point width, in pixels.
        """
        return self.get_value("pointWidth")

    @property
    def point_gap(self) -> float:
        """The gap in the middle of a crosshair.

        Returns
        -------
        number
            The gap, in percent of the point width. The other shapes do not use it.
        """
        return self.get_value("pointGap")

    @property
    def line_width(self) -> float:
        """The width of the lines of a crosshair.

        Returns
        -------
        number
            The line width, in pixels. The other shapes do not use it.
        """
        return self.get_value("lineWidth")

    # SET PROPERTIES

    @requires_any_argument()
    @validate(*all_optional(Constant(PointShape), _range("pointWidth"), _range("pointGap"), _range("lineWidth")))
    def set_point_style(
        self,
        point_shape: PointShape | None = None,
        point_width: float | None = None,
        point_gap: float | None = None,
        line_width: float | None = None,
    ) -> None:
        """Set the point style.

        All parameters are optional. Omitted properties will be left unmodified, except that a change from another shape to a crosshair, or back, also sets the usual width of the new shape if no width is given.

        To set the color, see :obj:`carta.region.Region.set_color`.

        Parameters
        ----------
        point_shape : {0}
            The point shape.
        point_width : {1}
            The point width, in pixels. For a crosshair, it is the length from one end to the other.
        point_gap : {2}
            The gap in the middle of a crosshair, in percent of the point width.
        line_width : {3}
            The width of the lines of a crosshair, in pixels.
        """
        self._set_style(pointShape=point_shape, pointWidth=point_width, pointGap=point_gap, lineWidth=line_width)


class TextAnnotation(HasFontMixin, HasRotationMixin, HasSizeMixin, Region):
    """A text annotation."""

    REGION_TYPES = (RegionType.ANNTEXT,)
    """The region types corresponding to this class."""
    FRONTEND_RUNTIME_TYPE = "TextAnnotationStore"

    # GET PROPERTIES

    @property
    def text(self) -> str:
        """The text content.

        Returns
        -------
        string
            The text content.
        """
        return self.get_value("text")

    @property
    def position(self) -> TextPosition:
        """The position of the text in this annotation.

        Returns
        -------
        :obj:`carta.constants.TextPosition`
            The text position.
        """
        return TextPosition(self.get_value("position"))

    # SET PROPERTIES

    @validate(String())
    def set_text(self, text: str) -> None:
        """Set the text content.

        Parameters
        ----------
        text : {0}
            The text content.
        """
        self.call_action("setText", text)

    @validate()
    def fit_to_text(self) -> None:
        """Make the box as large as the text, for example after the text or the font has changed.

        The center stays where it is.
        """
        self._measure(True)

    @property
    def is_cut_off(self) -> bool:
        """Whether the box is too small, so that a part of the text is not drawn. :obj:`carta.region.TextAnnotation.fit_to_text` makes it larger.

        Returns
        -------
        boolean
            Whether a part of the text is not drawn.
        """
        return self._measure(False)

    def _measure(self, fit):
        """Whether the text is cut off, after the box was made as large as the text if *fit* is ``True``."""
        box = self.session.call_action(
            "scripting.measureText",
            self.region_set.image.image_id,
            self.region_id,
            {"shouldFit": fit},
            response_expected=True,
        )
        return _read("text box", lambda box: bool(box["isTextCutOff"]), box)

    def _warn_if_cut_off(self):
        if self.is_cut_off:
            logger.warning(
                f"The box of the text annotation {self.region_id} is too small, so a part of the text is not drawn. Use fit_to_text() to make it larger."
            )

    @validate(Constant(TextPosition))
    def set_position(self, position: TextPosition) -> None:
        """Set the position of the text in this annotation.

        Parameters
        ----------
        position : {0}
            The position of the text.
        """
        self.call_action("setPosition", position)


class VectorAnnotation(HasPointerMixin, HasEndpointsMixin, HasRotationMixin, HasSizeMixin, Region):
    """A vector annotation."""

    REGION_TYPES = (RegionType.ANNVECTOR,)
    """The region types corresponding to this class."""
    FRONTEND_RUNTIME_TYPE = "VectorAnnotationStore"


class CompassAnnotation(HasFontMixin, HasPointerMixin, HasSizeMixin, Region):
    """A compass annotation."""

    REGION_TYPES = (RegionType.ANNCOMPASS,)
    """The region types corresponding to this class."""
    FRONTEND_RUNTIME_TYPE = "CompassAnnotationStore"

    # GET PROPERTIES

    @property
    def labels(self) -> tuple[str, str]:
        """The north and east labels.

        Returns
        -------
        string
            The north label.
        string
            The east label.
        """
        return self.get_value("northLabel"), self.get_value("eastLabel")

    @property
    def point_length(self) -> float:
        """The length of the compass points, in pixels.

        Returns
        -------
        number
            The length of the compass points.
        """
        return self.get_value("length")

    @property
    def label_offsets(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """The offsets of the north and east labels.

        Returns
        -------
        tuple of two numbers
            The offset of the north label, in pixels.
        tuple of two numbers
            The offset of the east label, in pixels.
        """
        return Pt(**self.get_value("northTextOffset")).as_tuple(), Pt(**self.get_value("eastTextOffset")).as_tuple()

    @property
    def arrowheads_visible(self) -> tuple[bool, bool]:
        """The visibility of the north and east arrowheads.

        Returns
        -------
        boolean
            Whether the north arrowhead is visible.
        boolean
            Whether the east arrowhead is visible.
        """
        return self.get_value("hasNorthArrowhead"), self.get_value("hasEastArrowhead")

    # SET PROPERTIES

    @_in_one_image
    @validate(Point.SizePoint())
    def set_size(self, size: SizePointValue) -> None:
        """Set the size.

        Both pixel and angular sizes are accepted, but both values must match.

        The width and height of this annotation cannot be set independently. If two different values are provided, the smaller value will be used (after conversion to pixel units).

        This function is provided for compatibility. Also see :obj:`carta.region.CompassAnnotation.set_point_length` for a more convenient way to resize this annotation.

        Parameters
        ----------
        size : {0}
            The new size.
        """
        [(w, h)] = self.region_set._from_angular_sizes([size])
        self.call_action("setLength", min(abs(w), abs(h)))

    @requires_any_argument()
    @validate(*all_optional(String(), String()))
    def set_labels(self, north_label: str | None = None, east_label: str | None = None) -> None:
        """Set the north and east labels.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north_label : {0}
            The north label.
        east_label : {1}
            The east label.
        """
        self._set_style(northLabel=north_label, eastLabel=east_label)

    @_in_one_image
    @validate(Size(), NoneOr(Constant(SpatialAxis)))
    def set_point_length(self, length: PixelOrAngleValue, spatial_axis: SpatialAxis | None = None) -> None:
        """Set the length of the compass points.

        If the length is provided in angular size units, a spatial axis must also be provided in order for the angular size to be converted to pixels.

        Parameters
        ----------
        length : {0}
            The length, in pixels or angular size units.
        spatial_axis : {1}
            The spatial axis which should be used to convert angular size units. This parameter is ignored if the length is provided in pixels.

        Raises
        ------
        CartaValidationFailed
            If the length is in angular size units, but no spatial axis is provided.
        """
        if not _is_number(length):
            if spatial_axis is None:
                raise CartaValidationFailed(
                    "Please specify a spatial axis to convert length from angular size units, or use pixels instead."
                )
            length = self.region_set._conversion_owner().from_angular_size(length, spatial_axis)
        self.call_action("setLength", length)

    @requires_any_argument()
    @validate(*all_optional(Point.NumericPoint(), Point.NumericPoint()))
    def set_label_offsets(
        self, north_offset: tuple[float, float] | None = None, east_offset: tuple[float, float] | None = None
    ) -> None:
        """Set the north and east label offsets.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north_offset : {0}
            The north label offset, in pixels. Each coordinate can be from -50 to 50.
        east_offset : {1}
            The east label offset, in pixels. Each coordinate can be from -50 to 50.
        """
        self._set_style(northTextOffset=_offset(north_offset), eastTextOffset=_offset(east_offset))

    @requires_any_argument()
    @validate(*all_optional(Boolean(), Boolean()))
    def set_arrowheads_visible(self, north: bool | None = None, east: bool | None = None) -> None:
        """Set the north and east arrowhead visibility.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north : {0}
            Whether the north arrowhead should be visible.
        east : {1}
            Whether the east arrowhead should be visible.
        """
        self._set_style(hasNorthArrowhead=north, hasEastArrowhead=east)


class RulerAnnotation(HasFontMixin, HasEndpointsMixin, HasRotationMixin, HasSizeMixin, Region):
    """A ruler annotation."""

    REGION_TYPES = (RegionType.ANNRULER,)
    """The region types corresponding to this class."""
    FRONTEND_RUNTIME_TYPE = "RulerAnnotationStore"

    # GET PROPERTIES

    @property
    def auxiliary_lines_visible(self) -> bool:
        """The visibility of the auxiliary lines.

        Returns
        -------
        boolean
            Whether the auxiliary lines are visible.
        """
        return self.get_value("isAuxiliaryLineVisible")

    @property
    def auxiliary_lines_dash_length(self) -> float:
        """The dash length of the auxiliary lines.

        Returns
        -------
        number
            The dash length of the auxiliary lines, in pixels.
        """
        return self.get_value("auxiliaryLineDashLength")

    @property
    def text_offset(self) -> tuple[float, float]:
        """The X and Y text offsets.

        Returns
        -------
        number
            The X offset of the text, in pixels.
        number
            The Y offset of the text, in pixels.
        """
        return Pt(**self.get_value("textOffset")).as_tuple()

    # SET PROPERTIES

    @requires_any_argument()
    @validate(*all_optional(Boolean(), _range("auxiliaryLineDashLength")))
    def set_auxiliary_lines_style(self, visible: bool | None = None, dash_length: float | None = None) -> None:
        """Set the auxiliary line style.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        visible : {0}
            Whether the auxiliary lines should be visible.
        dash_length : {1}
            The dash length of the auxiliary lines, in pixels.
        """
        self._set_style(isAuxiliaryLineVisible=visible, auxiliaryLineDashLength=dash_length)

    @requires_any_argument()
    @validate(*all_optional(_range("textOffset"), _range("textOffset")))
    def set_text_offset(self, offset_x: float | None = None, offset_y: float | None = None) -> None:
        """Set the text offset.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        offset_x : {0}
            The X offset of the text, in pixels.
        offset_y : {1}
            The Y offset of the text, in pixels.
        """
        offset = {axis: value for axis, value in (("x", offset_x), ("y", offset_y)) if value is not None}
        self._set_style(textOffset=offset)
