"""This module contains region classes which represent single regions or annotations loaded in the session, and a region set class which represents all regions and annotations associated with an image.

Region and annotation objects should not be instantiated directly, and should only be created through methods on the :obj:`carta.region.RegionSet` object.
"""

from __future__ import annotations

import builtins
from collections.abc import Collection, Mapping
from typing import Any, Literal, TYPE_CHECKING, overload

import posixpath
import math

from .util import (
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
    from .image import Image
    from .units import WorldValue


ANNULUS_REGION_TYPES = (RegionType.ANNULUS, RegionType.ANNANNULUS)

# The frontend makes the inner ellipse of an annulus at most this fraction of the outer ellipse.
MAX_ANNULUS_INNER_RATIO = 0.999

# The frontend accepts an annulus only if the axis ratios of its two ellipses differ by at most this fraction.
ANNULUS_SHAPE_TOLERANCE = 1e-5


def _check_annulus_axes(semi_axes, inner_semi_axes):
    """Raise :obj:`carta.util.CartaValidationFailed` if the frontend would not accept these semi-axes, in pixels, for an annulus."""
    if any(value <= 0 for value in (*semi_axes, *inner_semi_axes)):
        raise CartaValidationFailed("The semi-axes of an annulus must be greater than zero.")
    if any(inner >= outer for inner, outer in zip(inner_semi_axes, semi_axes)):
        raise CartaValidationFailed("The inner semi-axes of an annulus must be smaller than the outer semi-axes.")
    outer_ratio = semi_axes[0] / semi_axes[1]
    inner_ratio = inner_semi_axes[0] / inner_semi_axes[1]
    if abs(outer_ratio - inner_ratio) > ANNULUS_SHAPE_TOLERANCE * max(outer_ratio, inner_ratio):
        raise CartaValidationFailed(
            "The inner and outer semi-axes of an annulus must have the same ratio, because the two ellipses have the same shape."
        )
    # The frontend multiplies the outer semi-axes by the ratio, so the same product is compared here.
    if any(inner > outer * MAX_ANNULUS_INNER_RATIO for inner, outer in zip(inner_semi_axes, semi_axes)):
        raise CartaValidationFailed(
            f"The inner semi-axes of an annulus can be at most {MAX_ANNULUS_INNER_RATIO} times the outer semi-axes."
        )


def _check_annulus_size(semi_axes):
    """Raise :obj:`carta.util.CartaValidationFailed` if an outer semi-axis of an annulus, in pixels, is not greater than zero."""
    if any(value <= 0 for value in semi_axes):
        raise CartaValidationFailed("The semi-axes of an annulus must be greater than zero.")


def _half_angular_size(value):
    """Half of an angular size, in arcseconds."""
    return f'{angular_size_arcsec(value) / 2}"'


def _is_number_pair(point):
    """Whether a point is a pair of numbers, which are pixel values."""
    try:
        x, y = point
    except (TypeError, ValueError):
        return False
    return _is_number(x) and _is_number(y)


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
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session
        self._base_path = f"{image._base_path}.regionSet"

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
        return Region.from_list(self, region_list)

    @validate(Number())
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
        return Region.existing(region_type, self, region_id)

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
        directory, file_name = posixpath.split(path)
        directory = self.session.resolve_file_path(directory)

        file_type = FileType(
            self.session.call_action(
                "backendService.getRegionFileInfo", directory, file_name, return_path="fileInfo.type"
            )
        )

        self.session.call_action("importRegion", directory, file_name, file_type, self.image._frame)

    @validate(String(), Constant(CoordinateType), OneOf(FileType.CRTF, FileType.DS9_REG), NoneOr(IterableOf(Number())))
    def export_to(
        self,
        path: str,
        coordinate_type: CoordinateType = CoordinateType.WORLD,
        file_type: FileType = FileType.CRTF,
        region_ids: Collection[int] | None = None,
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
        """
        directory, file_name = posixpath.split(path)
        directory = self.session.resolve_file_path(directory)

        if region_ids is None:
            region_ids = self.get_value("regionList", return_path="id")[1:]

        self.session.call_action(
            "exportRegions", directory, file_name, coordinate_type, file_type, region_ids, self.image._frame
        )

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
            The control points defining the region, in image coordinates. How these values are interpreted depends on the region type.
        rotation : {2}
            The rotation of the region, in degrees. Defaults to zero.
        name : {3}
            The name of the region. Defaults to the empty string.

        Raises
        ------
        CartaValidationFailed
            If the region is an annulus, and the points are not a center, outer semi-axes and inner semi-axes which the frontend accepts. See :obj:`carta.region.RegionSet.add_annulus`.
        """
        points = list(points)
        if region_type in ANNULUS_REGION_TYPES:
            if len(points) != 3:
                raise CartaValidationFailed(
                    "An annulus needs three points: the center, the outer semi-axes and the inner semi-axes."
                )
            _check_annulus_axes(points[1], points[2])
        return Region.new(self, region_type, points, ANGLE.value_in_unit(rotation), name)

    def _annulus_pixel_sizes(self, sizes, rotation):
        """Internal utility function which converts a pair of sizes of an annulus to pixels, ignoring their signs.

        A pair of numbers is a size in pixels. Otherwise the values are angular sizes along the north-south and east-west axes of the annulus, and they are converted with the same pixel size as the frontend uses for an annulus with this rotation. For pixels which are not square, this differs from :obj:`carta.region.RegionSet._from_angular_sizes`, which converts the two values along the image axes.

        Parameters
        ----------
        sizes : pair of numbers or pair of angular sizes
            The sizes.
        rotation : number
            The rotation of the annulus, in degrees.

        Returns
        -------
        tuple of two numbers
            The sizes in pixels.

        Raises
        ------
        CartaValidationFailed
            If the sizes are angular sizes, and the image has no valid WCS information or the angular size of a pixel is not known.
        """
        if _is_number_pair(sizes):
            return tuple(abs(value) for value in sizes)
        image = self.image
        image._require_wcs_for_angular_sizes()
        scale = image.call_action("getAnnulusWcsAxisScale", rotation)
        return tuple(
            abs(angular_size_arcsec(value)) / image._converted_angular_size(scale[axis])
            for value, axis in zip(sizes, ("x", "y"))
        )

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
        return self.image.from_world_coordinate_points(points)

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
        return self.image.from_angular_size_points(points)

    @overload
    def add_point(self, center: CoordinatePointValue, annotation: Literal[True], name: str = "") -> PointAnnotation: ...
    @overload
    def add_point(self, center: CoordinatePointValue, annotation: Literal[False] = False, name: str = "") -> Region: ...
    @overload
    def add_point(self, center: CoordinatePointValue, annotation: bool = False, name: str = "") -> Region: ...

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
        [semi_axes] = self._from_angular_sizes([semi_axes])

        region_type = RegionType.ANNELLIPSE if annotation else RegionType.ELLIPSE
        return self.add_region(region_type, [center, semi_axes], rotation, name)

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

    @validate(
        Point.CoordinatePoint(), Point.SizePoint(), Point.SizePoint(), PhysicalQuantity(ANGLE), Boolean(), String()
    )
    def add_annulus(
        self,
        center: CoordinatePointValue,
        semi_axes: SizePointValue,
        inner_semi_axes: SizePointValue,
        rotation: PhysicalValue = 0,
        annotation: bool = False,
        name: str = "",
    ) -> AnnulusRegion:
        """Add a new annulus region or annulus annotation to this image.

        An annulus is the area between two ellipses with the same center, rotation and shape. The inner semi-axes must therefore have the same ratio as the outer semi-axes, and be at most 0.999 times as large. For a circular annulus, give two equal values for each.

        Both pixel and angular sizes are accepted, but the two values of each size must match. Angular sizes are converted along the axes of the annulus, as the frontend does. Signs will be ignored; only the magnitudes of the values will be used.

        Parameters
        ----------
        center : {0}
            The center position.
        semi_axes : {1}
            The outer semi-axes. The two values will be interpreted as the north-south and east-west axes, respectively.
        inner_semi_axes : {2}
            The inner semi-axes, in the same order.
        rotation : {3}
            The rotation, in degrees. Defaults to zero.
        annotation : {4}
            Whether this region should be an annotation. Defaults to ``False``.
        name : {5}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.AnnulusRegion` object
            A new region object.

        Raises
        ------
        CartaValidationFailed
            If a semi-axis is zero, or the inner semi-axes do not have the same ratio as the outer semi-axes, or are more than 0.999 times as large. Also if the sizes are angular sizes and the image has no valid WCS information.
        """
        [center] = self._from_world_coordinates([center])
        degrees = ANGLE.value_in_unit(rotation)
        semi_axes = self._annulus_pixel_sizes(semi_axes, degrees)
        inner_semi_axes = self._annulus_pixel_sizes(inner_semi_axes, degrees)

        region_type = RegionType.ANNANNULUS if annotation else RegionType.ANNULUS
        return self.add_region(region_type, [center, semi_axes, inner_semi_axes], rotation, name)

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

    @validate(Point.CoordinatePoint(), Point.SizePoint(), String(), PhysicalQuantity(ANGLE), String())
    def add_text(
        self, center: CoordinatePointValue, size: SizePointValue, text: str, rotation: PhysicalValue = 0, name: str = ""
    ) -> TextAnnotation:
        """Add a new text annotation to this image.

        Parameters
        ----------
        center : {0}
            The center position.
        size : {1}
            The size. The two values will be interpreted as the width and height, respectively.
        text : {2}
            The text content to display.
        rotation : {3}
            The rotation, in degrees. Defaults to zero.
        name : {4}
            The name. Defaults to the empty string.

        Returns
        -------
        :obj:`carta.region.TextAnnotation` object
            A new region object.
        """
        [center] = self._from_world_coordinates([center])
        [size] = self._from_angular_sizes([size])
        region = self.add_region(RegionType.ANNTEXT, [center, size], rotation, name)
        region.set_text(text)
        return region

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

    def clear(self) -> None:
        """Delete all regions except for the cursor region."""
        for region in self.list():
            region.delete()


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
        """A human-readable representation of this region."""
        return f"{self.region_id}:{self.region_type.label}"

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
    def existing(cls, region_type: RegionType, region_set: RegionSet, region_id: int) -> Region:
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
        return cls.region_class(region_type)(region_set, region_id)

    @classmethod
    @validate(
        InstanceOf(RegionSet),
        Constant(RegionType),
        IterableOf(Point.NumericPoint()),
        Number(),
        String(),
    )
    def new(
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
        region_id = region_set.call_action(
            "addRegionAsync", region_type, points, rotation, name, return_path="regionId"
        )
        return cls.existing(region_type, region_set, region_id)

    @classmethod
    @validate(InstanceOf(RegionSet), IterableOf(MapOf(String(), Number(), required_keys={"type", "id"})))
    def from_list(cls, region_set: RegionSet, region_list: Collection[Mapping[str, Any]]) -> list[Region]:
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
        return [cls.existing(r["type"], region_set, r["id"]) for r in region_list]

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
        """The center position, in image coordinates.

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
        [center] = self.region_set.image.to_world_coordinate_points([self.center])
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

    @validate(Point.SizePoint())
    def translate(self, delta: SizePointValue) -> None:
        """Translate the region by the measurement provided.

        Both pixel and angular measurements are accepted, but both values must match.

        Parameters
        ----------
        delta : {0}
            The translation distance.
        """
        [(cx, cy)] = self.region_set._from_world_coordinates([self.center])
        [(dx, dy)] = self.region_set._from_angular_sizes([delta])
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

    def focus(self) -> None:
        """Center the image view on this region."""
        self.call_action("focusCenter")

    # IMPORT AND EXPORT

    @validate(String(), Constant(CoordinateType), OneOf(FileType.CRTF, FileType.DS9_REG))
    def export_to(
        self, path: str, coordinate_type: CoordinateType = CoordinateType.WORLD, file_type: FileType = FileType.CRTF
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
        """
        self.region_set.export_to(path, coordinate_type, file_type, [self.region_id])

    def delete(self) -> None:
        """Delete this region."""
        self.region_set.call_action("deleteRegion", self._region)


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
        self.region_set.image._require_wcs_for_angular_sizes()
        size = self.get_value("wcsSize")
        x, y = (self.region_set.image._converted_angular_size(size[k]) for k in ("x", "y"))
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

    @validate(Number())
    def scale(self, factor: float) -> None:
        """Scale by the factor provided.

        The sign will be ignored; only the magnitude of the value will be used.

        Parameters
        ----------
        factor : {0}
            The scaling factor to apply to the region.
        """
        w, h = self.size
        self.set_size((factor * w, factor * h))

    @requires_any_argument()
    @validate(*all_optional(Number(), Number()))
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
        if line_width is not None:
            self.call_action("setLineWidth", line_width)
        if dash_length is not None:
            self.call_action("setDashLength", dash_length)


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

    @validate(PhysicalQuantity(ANGLE))
    def set_rotation(self, angle: PhysicalValue) -> None:
        """Set the rotation.

        Parameters
        ----------
        angle : {0}
            The new rotation, in degrees.
        """
        self.call_action("setRotation", ANGLE.value_in_unit(angle))

    @validate(PhysicalQuantity(ANGLE))
    def rotate(self, rotation: PhysicalValue) -> None:
        """Rotate this region anticlockwise by the angle provided.

        The rotation provided will be added to the current rotation of the region.

        Parameters
        ----------
        rotation : {0}
            The rotation to apply, in degrees.
        """
        self.call_action("setRotation", self.rotation + ANGLE.value_in_unit(rotation))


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
        return self.region_set.image.to_world_coordinate_points(self.control_points)

    # SET PROPERTIES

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
        return self.region_set.image.to_world_coordinate_points(self.control_points)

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
        if start is not None:
            [start] = self.region_set._from_world_coordinates([start])
            self.set_control_point(0, start)
        if end is not None:
            [end] = self.region_set._from_world_coordinates([end])
            self.set_control_point(1, end)

    @validate(Size())
    def set_length(self, length: PixelOrAngleValue) -> None:
        """Update the length.

        Parameters
        ----------
        length : {0}
            The new length, in pixels or angular size units.
        """
        if not _is_number(length):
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
    @validate(*all_optional(Constant(AnnotationFont), Number(), Constant(AnnotationFontStyle)))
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
        if font is not None:
            self.call_action("setFont", font)
        if font_size is not None:
            self.call_action("setFontSize", font_size)
        if font_style is not None:
            self.call_action("setFontStyle", font_style)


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
    @validate(*all_optional(Number(), Number()))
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

        if pointer_width is not None:
            self.call_action("setPointerWidth", pointer_width)
        if pointer_length is not None:
            self.call_action("setPointerLength", pointer_length)


class LineRegion(HasEndpointsMixin, HasRotationMixin, HasSizeMixin, Region):
    """A line region or annotation."""

    REGION_TYPES = (RegionType.LINE, RegionType.ANNLINE)
    """The region types corresponding to this class."""

    # CONVERSION

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polyline(self, oversampling: bool = False, density: float = 10, delete: bool = False) -> PolylineRegion:
        """Create a new polyline region with the same dimensions and style as this line region or annotation.

        This function does not delete the original region by default. Also see :obj:`carta.region.LineRegion.to_polyline`.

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
        polyline.set_line_style(self.line_width, self.dash_length)

        if delete:
            self.delete()

        return polyline

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def to_polyline(self, oversampling: bool = False, density: float = 10, delete: bool = True) -> PolylineRegion:
        """Create a new polyline region with the same dimensions and style as this line region or annotation.

        This function is a convenience wrapper around :obj:`carta.region.LineRegion.as_polyline` that deletes the original region by default.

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
        return self.as_polyline(oversampling, density, delete)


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
        return self.region_set.image.to_world_coordinate_points(self.corners)

    # SET PROPERTIES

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

        if bottom_left is None or top_right is None:
            current_bottom_left, current_top_right = self.corners

        if bottom_left is not None:
            [bottom_left] = self.region_set._from_world_coordinates([bottom_left])
        else:
            bottom_left = current_bottom_left

        if top_right is not None:
            [top_right] = self.region_set._from_world_coordinates([top_right])
        else:
            top_right = current_top_right

        center, size = self._center_size_from_corners(bottom_left, top_right)
        self.set_control_points([center, size])

    # CONVERSION

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polygon(self, oversampling: bool = False, density: float = 10, delete: bool = False) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this rectangular region or annotation.

        This function does not delete the original region by default. Also see :obj:`carta.region.RectangularRegion.to_polygon`.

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
        polygon.set_line_style(self.line_width, self.dash_length)

        if delete:
            self.delete()

        return polygon

    @validate(*all_optional(Boolean(), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def to_polygon(self, oversampling: bool = False, density: float = 10, delete: bool = True) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this rectangular region or annotation.

        This function is a convenience wrapper around :obj:`carta.region.RectangularRegion.as_polygon` that deletes the original region by default.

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
        return self.as_polygon(oversampling, density, delete)


class EllipticalRegion(HasRotationMixin, HasSizeMixin, Region):
    """An elliptical region or annotation."""

    REGION_TYPES = (RegionType.ELLIPSE, RegionType.ANNELLIPSE)
    """The region types corresponding to this class."""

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
        [(width, height)] = self.region_set.image.to_angular_size_points([self.size])
        return (f'{width}"', f'{height}"')

    # SET PROPERTIES

    @validate(Point.SizePoint())
    def set_semi_axes(self, semi_axes: SizePointValue) -> None:
        """Set the semi-axes.

        Both pixel and angular sizes are accepted, but both values must match.

        Parameters
        ----------
        size : {0}
            The new north-south and east-west semi-axes, in that order.
        """
        [semi_axes] = self.region_set._from_angular_sizes([semi_axes])
        super().set_size(semi_axes)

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

    # CONVERSION

    @validate(*all_optional(Number(min=4), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def as_polygon(self, num_vertices: int | None = None, density: float = 10, delete: bool = False) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this elliptical region or annotation, approximating the shape of the ellipse.

        This function does not delete the original region by default. Also see :obj:`carta.region.EllipticalRegion.to_polygon`.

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
        polygon.set_line_style(self.line_width, self.dash_length)

        if delete:
            self.delete()

        return polygon

    @validate(*all_optional(Number(min=4), Number(min=0, interval=Number.EXCLUDE), Boolean()))
    def to_polygon(self, num_vertices: int | None = None, density: float = 10, delete: bool = True) -> PolygonRegion:
        """Create a new polygonal region with the same dimensions and style as this elliptical region or annotation, approximating the shape of the ellipse.

        This function is a convenience wrapper around :obj:`carta.region.EllipticalRegion.as_polygon` that deletes the original region by default.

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
        return self.as_polygon(num_vertices, density, delete)


class AnnulusRegion(HasRotationMixin, HasSizeMixin, Region):
    """An annulus region or annotation.

    An annulus is the area between two ellipses with the same center, rotation and shape. Its size is the size of the outer ellipse.
    """

    REGION_TYPES = ANNULUS_REGION_TYPES
    """The region types corresponding to this class."""

    def _pixel_sizes(self, sizes):
        """A pair of sizes along the axes of this annulus in pixels, ignoring their signs. See :obj:`carta.region.RegionSet._annulus_pixel_sizes`."""
        if _is_number_pair(sizes):
            return tuple(abs(value) for value in sizes)
        return self.region_set._annulus_pixel_sizes(sizes, self.rotation)

    # GET PROPERTIES

    def _arcsec_pair(self, size):
        """The two values of a frontend angular size, as numbers in arcseconds."""
        return tuple(self.region_set.image._converted_angular_size(size[k]) for k in ("x", "y"))

    @property
    def semi_axes(self) -> tuple[float, float]:
        """The outer semi-axes, in pixels.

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
        """The outer semi-axes, in angular size units.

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
        self.region_set.image._require_wcs_for_angular_sizes()
        semi_ns, semi_ew = self._arcsec_pair(self.get_value("wcsSize"))
        return (f'{semi_ns}"', f'{semi_ew}"')

    @property
    def inner_semi_axes(self) -> tuple[float, float]:
        """The inner semi-axes, in pixels.

        Returns
        -------
        number
            The north-south semi-axis, in pixels.
        number
            The east-west semi-axis, in pixels.
        """
        size = self.get_value("innerSize")
        return Pt(**size).as_tuple()

    @property
    def wcs_inner_semi_axes(self) -> tuple[str, str]:
        """The inner semi-axes, in angular size units.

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
        self.region_set.image._require_wcs_for_angular_sizes()
        semi_ns, semi_ew = self._arcsec_pair(self.get_value("wcsInnerSize"))
        return (f'{semi_ns}"', f'{semi_ew}"')

    @property
    def size(self) -> tuple[float, float]:
        """The size of the outer ellipse, in pixels.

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
        """The size of the outer ellipse, in angular size units.

        The width is equal to twice the east-west semi-axis, and the height is equal to twice the north-south semi-axis.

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
        self.region_set.image._require_wcs_for_angular_sizes()
        semi_ns, semi_ew = self._arcsec_pair(self.get_value("wcsSize"))
        return (f'{semi_ew * 2}"', f'{semi_ns * 2}"')

    # SET PROPERTIES

    @validate(Point.SizePoint())
    def set_semi_axes(self, semi_axes: SizePointValue) -> None:
        """Set the outer semi-axes.

        The inner semi-axes keep their ratio to the outer semi-axes, so the inner ellipse takes the new shape too.

        Both pixel and angular sizes are accepted, but both values must match. Angular sizes are converted along the axes of the annulus, as the frontend does. Signs will be ignored; only the magnitudes of the values will be used.

        Parameters
        ----------
        semi_axes : {0}
            The new north-south and east-west semi-axes, in that order.

        Raises
        ------
        CartaValidationFailed
            If a semi-axis is zero, or the sizes are angular sizes and the image has no valid WCS information.
        """
        semi_axes = self._pixel_sizes(semi_axes)
        _check_annulus_size(semi_axes)
        self.call_action("setSize", Pt(*semi_axes))

    @validate(Point.SizePoint())
    def set_size(self, size: SizePointValue) -> None:
        """Set the size of the outer ellipse.

        The width and height will be used to calculate the semi-axes: the north-south semi-axis is equal to half of the height, and the east-west semi-axis is equal to half of the width. The inner semi-axes keep their ratio to the outer semi-axes.

        Both pixel and angular sizes are accepted, but both values must match. Angular sizes are converted along the axes of the annulus, as the frontend does. Signs will be ignored; only the magnitudes of the values will be used.

        Parameters
        ----------
        size : {0}
            The new width and height, in that order.

        Raises
        ------
        CartaValidationFailed
            If the width or the height is zero, or the sizes are angular sizes and the image has no valid WCS information.
        """
        width, height = size
        semi_axes = self._pixel_sizes(
            (height / 2, width / 2)
            if _is_number_pair(size)
            else (_half_angular_size(height), _half_angular_size(width))
        )
        _check_annulus_size(semi_axes)
        self.call_action("setSize", Pt(*semi_axes))

    @validate(Point.SizePoint())
    def set_inner_semi_axes(self, inner_semi_axes: SizePointValue) -> None:
        """Set the inner semi-axes.

        They must have the same ratio as the outer semi-axes, and be at most 0.999 times as large.

        Both pixel and angular sizes are accepted, but both values must match. Angular sizes are converted along the axes of the annulus, as the frontend does. Signs will be ignored; only the magnitudes of the values will be used.

        Parameters
        ----------
        inner_semi_axes : {0}
            The new north-south and east-west inner semi-axes, in that order.

        Raises
        ------
        CartaValidationFailed
            If a semi-axis is zero, or the inner semi-axes do not have the same ratio as the outer semi-axes, or are more than 0.999 times as large. Also if the sizes are angular sizes and the image has no valid WCS information.
        """
        inner_semi_axes = self._pixel_sizes(inner_semi_axes)
        _check_annulus_axes(self.semi_axes, inner_semi_axes)
        self.call_action("setInnerSize", Pt(*inner_semi_axes))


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

    # SET PROPERTIES

    @requires_any_argument()
    @validate(*all_optional(Constant(PointShape), Number()))
    def set_point_style(self, point_shape: PointShape | None = None, point_width: float | None = None) -> None:
        """Set the point style.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        point_shape : {0}
            The point shape.
        point_width : {1}
            The point width, in pixels.
        """
        if point_shape is not None:
            self.call_action("setPointShape", point_shape)
        if point_width is not None:
            self.call_action("setPointWidth", point_width)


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

    @validate(Constant(TextPosition))
    def set_text_position(self, text_position: TextPosition) -> None:
        """Set the position of the text in this annotation.

        Parameters
        ----------
        text_position : {0}
            The position of the text.
        """
        self.call_action("setPosition", text_position)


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
    def set_label(self, north_label: str | None = None, east_label: str | None = None) -> None:
        """Set the north and east labels.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north_label : {0}
            The north label.
        east_label : {1}
            The east label.
        """
        if north_label is not None:
            self.call_action("setLabel", north_label, True)
        if east_label is not None:
            self.call_action("setLabel", east_label, False)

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
            length = self.region_set.image.from_angular_size(length, spatial_axis)
        self.call_action("setLength", length)

    @requires_any_argument()
    @validate(*all_optional(Point.NumericPoint(), Point.NumericPoint()))
    def set_label_offset(
        self, north_offset: tuple[float, float] | None = None, east_offset: tuple[float, float] | None = None
    ) -> None:
        """Set the north and east label offsets.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north_offset : {0}
            The north label offset, in pixels.
        east_offset : {1}
            The east label offset, in pixels.
        """
        if north_offset is not None:
            north_offset = Pt(*north_offset)
            self.call_action("setNorthTextOffset", north_offset.x, True)
            self.call_action("setNorthTextOffset", north_offset.y, False)
        if east_offset is not None:
            east_offset = Pt(*east_offset)
            self.call_action("setEastTextOffset", east_offset.x, True)
            self.call_action("setEastTextOffset", east_offset.y, False)

    @requires_any_argument()
    @validate(*all_optional(Boolean(), Boolean()))
    def set_arrowhead_visible(self, north: bool | None = None, east: bool | None = None) -> None:
        """Set the north and east arrowhead visibility.

        All parameters are optional. Omitted properties will be left unmodified.

        Parameters
        ----------
        north : {0}
            Whether the north arrowhead should be visible.
        east : {1}
            Whether the east arrowhead should be visible.
        """
        if north is not None:
            self.call_action("setNorthArrowhead", north)
        if east is not None:
            self.call_action("setEastArrowhead", east)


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
    @validate(*all_optional(Boolean(), Number()))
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
        if visible is not None:
            self.call_action("setAuxiliaryLineVisible", visible)
        if dash_length is not None:
            self.call_action("setAuxiliaryLineDashLength", dash_length)

    @requires_any_argument()
    @validate(*all_optional(Number(), Number()))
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
        if offset_x is not None:
            self.call_action("setTextOffset", offset_x, True)
        if offset_y is not None:
            self.call_action("setTextOffset", offset_y, False)
