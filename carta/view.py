"""Shared wrapper for heterogeneous views in a CARTA session.

The class in this module should not be instantiated directly. It exists so
that :obj:`carta.image.Image` and :obj:`carta.color_blending.ColorBlending`
can share a common protocol without one having to import the other.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING
from abc import ABC, abstractmethod
from typing import NamedTuple

from .constants import ImageType, SpatialAxis
from .units import AngularSize, angular_size_arcsec, is_skycoord, _is_number
from .util import CartaActionFailed, CartaValidationFailed, none_if_null, _plain_numbers
from .validation import Boolean, Constant, Coordinate, NoneOr, Number, Size, SkyCoordParameter, Union, validate

if TYPE_CHECKING:
    from astropy.coordinates import SkyCoord

    from ._typing import CoordinateValue, PixelOrAngleValue
    from .session import Session


def _check_accepted(accepted, image, action, parameters, message):
    """Raise :obj:`carta.util.CartaActionFailed` if a frontend action which reports success returned ``False``.

    ``None`` is accepted, so that a frontend which returns nothing is not treated as a failure.
    """
    if accepted is False:
        raise CartaActionFailed(message, path=f"{image._base_path}.{action}", parameters=_plain_numbers(parameters))


def _image_point(get_image, x, y, method):
    """Convert a position given as in :obj:`carta.view.View.set_center` to image coordinates.

    *get_image* returns the image whose coordinates are used. It is called only for world coordinates, after the
    arguments are checked. *method* is the method named in error messages.
    """
    if is_skycoord(x):
        if y is not None:
            raise CartaValidationFailed("Give either a SkyCoord as x, or both x and y, but not a SkyCoord and y.")
        point = x
        is_pixel = False
    else:
        if x is None or y is None:
            raise CartaValidationFailed(f"{method} needs both x and y, unless x is a SkyCoord.")
        x_is_pixel = _is_number(x)
        y_is_pixel = _is_number(y)
        if x_is_pixel != y_is_pixel:
            raise CartaValidationFailed("Cannot mix image and world coordinates.")
        point = (x, y)
        is_pixel = x_is_pixel

    if is_pixel:
        # The callers validate x and y with Coordinate, which refuses NaN and infinity.
        return x, y

    image = get_image()
    if not image.valid_wcs:
        raise CartaValidationFailed(
            "Cannot parse world coordinates. This image does not contain valid WCS information. Please use image coordinates (in pixels) instead."
        )
    # The frontend accepts world positions which AST cannot place, and uses positions far away;
    # converting first refuses them.
    [(image_x, image_y)] = image.from_world_coordinate_points([point])
    return image_x, image_y


class ViewBounds(NamedTuple):
    """The area of an image which the view shows, in image coordinates (pixels).

    The area can extend beyond the image.
    """

    x_min: float
    """The left edge."""
    x_max: float
    """The right edge."""
    y_min: float
    """The bottom edge."""
    y_max: float
    """The top edge."""


class View(ABC):
    """Base class for views (images and color blendings).

    This class is not intended to be instantiated directly.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session object associated with this view.
    """

    CUSTOM_CLASS = {}
    """Mapping of view types to their concrete wrapper classes."""

    def __init_subclass__(cls, **kwargs):
        """Register concrete view wrapper subclasses by view type."""
        super().__init_subclass__(**kwargs)
        View.CUSTOM_CLASS[cls.VIEW_TYPE] = cls

    def __init__(self, session: Session) -> None:
        self.session = session

    def __eq__(self, other: object) -> bool:
        """Whether *other* is the same view of the same session.

        Two views are equal if they belong to the same :obj:`carta.session.Session` object and have the same view type and ID, so an image and a color blending with the same number are not equal.
        """
        if not isinstance(other, View):
            return NotImplemented
        return other.session is self.session and (other.VIEW_TYPE, other._stable_id) == (
            self.VIEW_TYPE,
            self._stable_id,
        )

    def __hash__(self) -> int:
        """A hash of the session, the view type and the ID."""
        return hash((id(self.session), self.VIEW_TYPE, self._stable_id))

    @property
    @abstractmethod
    def _stable_id(self):
        """The stable identifier of this view."""
        raise NotImplementedError  # pragma: no cover

    @property
    @abstractmethod
    def _navigation_image(self):
        """The image which the navigation methods of this view act on.

        This is the image itself, or the base image of a color blending, which is ``None`` if the session has no spatial reference.
        """
        raise NotImplementedError  # pragma: no cover

    def _require_navigation_image(self):
        """The image which the navigation methods act on, or an error if a color blending has no base image."""
        image = self._navigation_image
        if image is None:
            raise CartaValidationFailed(
                "This color blending has no base image, because the session has no spatial reference. "
                "Make an image the spatial reference first, with Image.make_spatial_reference."
            )
        return image

    @classmethod
    @validate(Constant(ImageType))
    def view_class(cls, view_type: ImageType) -> type[View]:
        """The wrapper class associated with a view type.

        Parameters
        ----------
        view_type : {0}
            The view type.

        Returns
        -------
        class object
            The concrete view wrapper class.
        """
        view_type = ImageType(view_type)
        view_class = cls.CUSTOM_CLASS.get(view_type)
        if view_class is None:
            raise NotImplementedError(f"No View subclass is registered for view type {view_type!r}.")
        return view_class

    @property
    def view_index(self) -> int:
        """The current index of this view in the session's views.

        Raises
        ------
        CartaBadID
            If this view is no longer open.
        """
        return self.session._find_view_index(self.VIEW_TYPE, self._stable_id)

    @property
    def is_active(self) -> bool:
        """Whether this view is the active view.

        Returns
        -------
        boolean
            Whether this view is the active view. A color blending is active when the color blending is selected, not when its base image is.
        """
        session = self.session
        active = none_if_null(lambda: session.get_value("activeImage", return_path={"type": "type", "id": "store.id"}))
        return active is not None and (active["type"], active["id"]) == (self.VIEW_TYPE, self._stable_id)

    def make_active(self) -> None:
        """Make this view the active view."""
        self.session.call_action("scripting.makeActive", self.VIEW_TYPE, self._stable_id)

    # NAVIGATION

    @validate(Union(Coordinate(), SkyCoordParameter()), NoneOr(Coordinate()))
    def set_center(self, x: CoordinateValue | SkyCoord, y: CoordinateValue | None = None) -> None:
        """Set the center position, in image or world coordinates.

        Numbers are image coordinates, in pixels. World coordinates do not depend on the session's number format: they can be strings with a unit (``"187.5deg"``, ``"12h30m00s"``, ``"-30d00m00s"``), values with colons (``"12:30:00"``, read in the session's number format for the axis if it is H:M:S or D:M:S, and otherwise as hours for the right ascension of an equatorial system and as degrees for everything else), :obj:`carta.units.WorldValue` objects returned by :obj:`carta.image.Image.to_world_coordinate_points`, or astropy angle quantities. They are in the session's coordinate system, which can be changed with :obj:`carta.wcs_overlay.Global.set_coordinate_system`. Strings without a unit are not accepted.

        Instead of *x* and *y*, a single astropy ``SkyCoord`` can be given as *x*. It is converted to the session's coordinate system.

        For a color blending, the center is set on its base image.

        Parameters
        ----------
        x : {0}
            The X position, or a ``SkyCoord``.
        y : {1}
            The Y position. Omit it if *x* is a ``SkyCoord``.

        Raises
        ------
        CartaValidationFailed
            If a mix of image and world coordinates is provided, if *y* is missing or given with a ``SkyCoord``, if image coordinates are not finite numbers, if world coordinates are provided and the image has no valid WCS information, if a world coordinate cannot be converted or has no position in the image, or if a color blending has no base image.
        CartaActionFailed
            If the frontend does not accept the center.
        """
        # A color blending reads its base image with a request, so it is read once, and only when it is needed.
        navigation_image = functools.cache(self._require_navigation_image)
        center_x, center_y = _image_point(navigation_image, x, y, "set_center")
        image = navigation_image()
        accepted = image.call_action("setCenter", center_x, center_y)
        _check_accepted(
            accepted,
            image,
            "setCenter",
            (center_x, center_y),
            f"The frontend did not accept the center ({center_x}, {center_y}). The image coordinates must be finite numbers.",
        )

    @validate(Size(), Constant(SpatialAxis))
    def zoom_to_size(self, size: PixelOrAngleValue, axis: SpatialAxis) -> None:
        """Zoom to the given size along the specified axis.

        Numbers are interpreted as pixel sizes. Angular sizes are strings with a unit, such as ``"2arcmin"``, or astropy angle quantities; strings without a unit are not accepted.

        For a color blending, the zoom is set on its base image.

        Parameters
        ----------
        size : {0}
            The size to zoom to.
        axis : {1}
            The spatial axis to use.

        Raises
        ------
        CartaValidationFailed
            If an angular size is provided and the image has no valid WCS information, or if a color blending has no base image.
        CartaActionFailed
            If the frontend could not zoom to the size.
        """
        image = self._require_navigation_image()
        if _is_number(size):
            accepted = image.call_action(f"zoomToSize{axis.upper()}", size)
            _check_accepted(
                accepted, image, f"zoomToSize{axis.upper()}", (size,), "The frontend could not zoom to this size."
            )
        else:
            if not image.valid_wcs:
                raise CartaValidationFailed(
                    "Cannot parse angular size. This image does not contain valid WCS information. Please use a pixel size instead."
                )
            if isinstance(size, str):
                angular_size = AngularSize.from_string(size)
            else:
                angular_size = AngularSize.from_arcsec(angular_size_arcsec(size))
            accepted = image.call_action(f"zoomToSize{axis.upper()}Wcs", str(angular_size))
            _check_accepted(
                accepted,
                image,
                f"zoomToSize{axis.upper()}Wcs",
                (str(angular_size),),
                "The frontend could not zoom to this angular size.",
            )

    @property
    def center(self) -> tuple[float, float] | None:
        """The center of the view.

        For a color blending, this is the center on its base image.

        Returns
        -------
        tuple of two floats, or None
            The center, in image coordinates (pixels), or ``None`` for a color blending without a base image. Convert it with :obj:`carta.image.Image.to_world_coordinate_points` for world coordinates.
        """
        image = self._navigation_image
        if image is None:
            return None
        center = image.get_value("center")
        return center["x"], center["y"]

    @property
    def zoom_level(self) -> float | None:
        """The zoom level.

        For a spatially matched image, this is the zoom level of its spatial reference, which :obj:`carta.view.View.set_zoom_level` sets. For an image with separate zoom levels for the two axes, such as a position-velocity image, it is the larger of the two. For a color blending, it is the zoom level of its base image.

        Returns
        -------
        float or None
            The zoom level, or ``None`` for a color blending without a base image.
        """
        image = self._navigation_image
        if image is None:
            return None
        reference_zoom = none_if_null(lambda: image.get_value("spatialReference", return_path="zoomLevel"))
        return image.get_value("zoomLevel") if reference_zoom is None else reference_zoom

    @property
    def view_bounds(self) -> ViewBounds | None:
        """The area of the image which the view shows.

        For a color blending, this is the area of its base image. Convert the corners with :obj:`carta.image.Image.to_world_coordinate_points` for world coordinates.

        Returns
        -------
        :obj:`carta.view.ViewBounds` or None
            The edges of the area, in image coordinates (pixels), or ``None`` for a color blending without a base image.
        """
        image = self._navigation_image
        if image is None:
            return None
        bounds = image.get_value("requiredFrameView")
        return ViewBounds(bounds["xMin"], bounds["xMax"], bounds["yMin"], bounds["yMax"])

    @validate()
    def zoom_to_fit(self) -> None:
        """Show the whole image, in the center of the view, as the button of the GUI does.

        For a spatially matched image, the view of all the matched images changes, so that this image is shown as a whole. For a color blending, this uses its base image.

        Raises
        ------
        CartaValidationFailed
            If a color blending has no base image.
        """
        image = self._require_navigation_image()
        image.call_action("fitZoom")

    @validate(Number.POSITIVE, Boolean())
    def set_zoom_level(self, zoom: float, absolute: bool = True) -> None:
        """Set the zoom level.

        The zoom level is the number of screen pixels for each image pixel; 1 shows the image at its full resolution.

        For an image which is spatially matched to another image, the zoom level is set on the spatial reference. If ``absolute`` is ``True``, the given zoom level is used for the spatial reference as it is. If it is ``False``, it is divided by the scale between the two images, so that this image is shown at the given zoom level.

        For a color blending, the zoom level is set on its base image.

        Parameters
        ----------
        zoom : {0}
            The zoom level.
        absolute : {1}
            Whether the zoom level is used as it is for the spatial reference of a spatially matched image, rather than adjusted by the scale between the two images. This has no effect on an image which is not spatially matched.

        Raises
        ------
        CartaValidationFailed
            If a color blending has no base image.
        """
        image = self._require_navigation_image()
        image.call_action("setZoom", zoom, absolute)
