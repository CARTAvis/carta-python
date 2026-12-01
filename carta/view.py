"""Shared wrapper for heterogeneous views in a CARTA session.

The class in this module should not be instantiated directly. It exists so
that :obj:`carta.image.Image` and :obj:`carta.color_blending.ColorBlending`
can share a common protocol without one having to import the other.
"""

from abc import ABC, abstractmethod

from .constants import ImageType, SpatialAxis
from .units import AngularSize, WorldCoordinate
from .util import CartaValidationFailed
from .validation import Boolean, Constant, Coordinate, Number, Size, validate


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

    def __init__(self, session):
        self.session = session

    @property
    @abstractmethod
    def _stable_id(self):
        """The stable identifier of this view."""
        raise NotImplementedError  # pragma: no cover

    @property
    @abstractmethod
    def _navigation_image(self):
        """The image which the navigation methods of this view act on.

        This is the image itself, or the base image of a color blending.
        """
        raise NotImplementedError  # pragma: no cover

    @classmethod
    @validate(Constant(ImageType))
    def view_class(cls, view_type):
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
    def view_index(self):
        """The current index of this view in the session's views.

        Raises
        ------
        CartaBadID
            If this view is no longer open.
        """
        return self.session._find_view_index(self.VIEW_TYPE, self._stable_id)

    def make_active(self):
        """Make this view the active view."""
        self.session.call_action("setActiveImageById", self.VIEW_TYPE, self._stable_id)

    # NAVIGATION

    @validate(Coordinate(), Coordinate())
    def set_center(self, x, y):
        """Set the center position, in image or world coordinates.

        World coordinates are interpreted according to the session's globally set coordinate system and any custom number formats. These can be changed using :obj:`carta.session.wcs.global_.set_coordinate_system` and :obj:`carta.session.wcs.numbers.set_format`.

        Coordinates must either both be image coordinates or match the current number formats. Numbers are interpreted as image coordinates, and numeric strings with no units are interpreted as degrees.

        For a color blending, the center is set on its base image.

        Parameters
        ----------
        x : {0}
            The X position.
        y : {1}
            The Y position.

        Raises
        ------
        CartaValidationFailed
            If a mix of image and world coordinates is provided, if world coordinates are provided and the image has no valid WCS information, or if world coordinates do not match the session-wide number formats.
        """
        image = self._navigation_image
        x_is_pixel = isinstance(x, (int, float))
        y_is_pixel = isinstance(y, (int, float))

        if x_is_pixel and y_is_pixel:
            # Image coordinates
            image.call_action("setCenter", x, y)

        elif x_is_pixel or y_is_pixel:
            raise CartaValidationFailed("Cannot mix image and world coordinates.")

        else:
            if not image.valid_wcs:
                raise CartaValidationFailed(
                    "Cannot parse world coordinates. This image does not contain valid WCS information. Please use image coordinates (in pixels) instead."
                )

            number_format_x, number_format_y = self.session.wcs.numbers.format
            try:
                x_value = WorldCoordinate.with_format(number_format_x).from_string(x, SpatialAxis.X)
                y_value = WorldCoordinate.with_format(number_format_y).from_string(y, SpatialAxis.Y)
            except ValueError as e:
                raise CartaValidationFailed(str(e)) from e
            image.call_action("setCenterWcs", str(x_value), str(y_value))

    @validate(Size(), Constant(SpatialAxis))
    def zoom_to_size(self, size, axis):
        """Zoom to the given size along the specified axis.

        Numbers are interpreted as pixel sizes. Numeric strings with no units are interpreted as arcseconds.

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
            If an angular size is provided and the image has no valid WCS information.
        """
        image = self._navigation_image
        if isinstance(size, (int, float)):
            image.call_action(f"zoomToSize{axis.upper()}", size)
        else:
            if not image.valid_wcs:
                raise CartaValidationFailed(
                    "Cannot parse angular size. This image does not contain valid WCS information. Please use a pixel size instead."
                )
            image.call_action(f"zoomToSize{axis.upper()}Wcs", str(AngularSize.from_string(size)))

    @validate(Number(), Boolean())
    def set_zoom_level(self, zoom, absolute=True):
        """Set the zoom level.

        TODO: explain this more rigorously.

        For a color blending, the zoom level is set on its base image.

        Parameters
        ----------
        zoom : {0}
            The zoom level.
        absolute : {1}
            Whether the zoom level should be treated as absolute. By default it is adjusted by a scaling factor.
        """
        image = self._navigation_image
        image.call_action("setZoom", zoom, absolute)
