"""This module contains functionality for interacting with color blending images and their layers."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any, TYPE_CHECKING

from .constants import Colormap, ColormapSet, ImageType
from .image import Image
from .view import View, ViewBounds
from .util import (
    BasePathMixin,
    CartaActionFailed,
    CartaBadID,
    CartaScriptingException,
    CartaValidationFailed,
    Macro,
    json_value,
    none_if_null,
)
from .validation import (
    Boolean,
    Constant,
    InstanceOf,
    IterableOf,
    Number,
    NoneOr,
    Attr,
    Evaluate,
    validate,
)

if TYPE_CHECKING:
    from .session import Session


class Layer(BasePathMixin):
    """This object represents a single layer in a color blending object.

    Parameters
    ----------
    color_blending : :obj:`carta.color_blending.ColorBlending`
        The color blending object.
    layer_id : integer
        The layer ID.

    Attributes
    ----------
    color_blending : :obj:`carta.color_blending.ColorBlending`
        The color blending object.
    layer_id : integer
        The layer ID.
    session : :obj:`carta.session.Session`
        The session object associated with this layer.
    """

    def __init__(self, color_blending: ColorBlending, layer_id: int) -> None:
        self.color_blending = color_blending
        self.layer_id = layer_id
        self.session = color_blending.session

        self._base_path = f"{self.color_blending._base_path}.frames[{layer_id}]"
        self._frame = Macro("", self._base_path)

    @classmethod
    def from_list(cls, color_blending: ColorBlending, layer_ids: Iterable[int]) -> list[Layer]:
        """Create a list of Layer objects from a list of layer IDs.

        Parameters
        ----------
        color_blending : :obj:`carta.color_blending.ColorBlending`
            The color blending object.
        layer_ids : list of integer
            The layer IDs.

        Returns
        -------
        list of :obj:`carta.color_blending.Layer`
            A list of new Layer objects.
        """
        return [cls(color_blending, layer_id) for layer_id in layer_ids]

    @property
    def view_index(self) -> int:
        """The view index of this layer's underlying image.

        This is the position of the underlying image in the session's views.
        A layer does not occupy its own position in the views; its parent
        color blending does (see
        :obj:`carta.color_blending.ColorBlending.view_index`).

        Returns
        -------
        integer
            The view index of the underlying image.

        Raises
        ------
        CartaBadID
            If no matching image entry exists in the views.
        """
        return self.session._find_view_index(ImageType.FRAME, self.image_id)

    def __repr__(self):
        """A human-readable representation of this layer."""
        cls = type(self).__name__
        cb_id = self.color_blending.color_blending_id

        try:
            index = self.view_index
        except CartaScriptingException:
            return f"[Closed] {cls}(view_index=None, color_blending_id={cb_id}, layer_id={self.layer_id})"

        try:
            name = self.file_name
            colormap = self.colormap
            colormap_inverted = self.colormap_inverted
            alpha = self.alpha
        except CartaScriptingException:
            return f"[Closed] {cls}(view_index={index}, color_blending_id={cb_id}, layer_id={self.layer_id})"

        return (
            f"{cls}(view_index={index}, color_blending_id={cb_id}, "
            f"layer_id={self.layer_id}, file_name={name!r}, "
            f"colormap={'custom' if colormap is None else colormap.value!r}, "
            f"colormap_inverted={colormap_inverted!r}, "
            f"alpha={alpha!r})"
        )

    @property
    def file_name(self) -> str:
        """The name of the image.

        Returns
        -------
        string
            The image name.
        """
        return self.get_value("frameInfo.fileInfo.name")

    @property
    def image_id(self) -> int:
        """The frontend image id of the layer's underlying image.

        Returns
        -------
        integer
            The image id.
        """
        return self.get_value("frameInfo.fileId")

    @property
    def colormap(self) -> Colormap | None:
        """The colormap used to render this layer.

        Returns
        -------
        a member of :obj:`carta.constants.Colormap` or None
            The colormap, or ``None`` if the layer uses a custom colormap made from one color, as the colormap sets do.
        """
        colormap = self.get_value("renderConfig.colorMap")
        return None if colormap == "custom" else Colormap(colormap)

    @property
    def colormap_inverted(self) -> bool:
        """Whether the layer's colormap is inverted.

        Returns
        -------
        boolean
            Whether the colormap is inverted.
        """
        return self.get_value("renderConfig.isInverted")

    @property
    def alpha(self) -> float:
        """The alpha value of this layer in the color blending.

        Returns
        -------
        number
            The alpha value, between 0 and 1.
        """
        return self.color_blending.get_value(f"alpha[{self.layer_id}]")

    def delete(self) -> None:
        """Delete this layer from its parent color blending."""
        self.color_blending.delete_layer(self.layer_id)

    @validate(InstanceOf(Image))
    def set_image(self, image: Image) -> None:
        """Set the image for this layer.

        Parameters
        ----------
        image : {0}
            The image to set.
        """
        self.color_blending.set_layer_image(self.layer_id, image)

    @validate(Number(0, 1))
    def set_alpha(self, alpha: float) -> None:
        """Set the alpha value for the layer in the color blending.

        Parameters
        ----------
        alpha : {0}
            The alpha value.
        """
        self.color_blending.call_action("setAlpha", self.layer_id, alpha)

    @validate(Constant(Colormap), Boolean())
    def set_colormap(self, colormap: Colormap, invert: bool = False) -> None:
        """Set the colormap for the layer in the color blending.

        Parameters
        ----------
        colormap : {0}
            The colormap.
        invert : {1}
            Whether the colormap should be inverted. This is false by default.
        """
        self.call_action("renderConfig.setColorMap", colormap)
        self.call_action("renderConfig.setInverted", invert)


class ColorBlending(View, BasePathMixin):
    """This object represents a color blending image in a session.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session object associated with this color blending.
    color_blending_id : integer
        The id of the backing ``ColorBlendingStore`` on the frontend.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session object associated with this color blending.
    color_blending_id : integer
        The id of the backing ``ColorBlendingStore`` on the frontend.
    """

    VIEW_TYPE = ImageType.COLOR_BLENDING

    def __init__(self, session: Session, color_blending_id: int) -> None:
        super().__init__(session)
        self.color_blending_id = color_blending_id

        path = "imageViewConfigStore.colorBlendingImageMap"
        self._base_path = f"{path}[{self.color_blending_id}]"
        self._frame = Macro("", self._base_path)

    @property
    def _stable_id(self):
        return self.color_blending_id

    def __repr__(self):
        """A human-readable representation of this color blending object."""
        cls = type(self).__name__

        try:
            index = self.view_index
        except CartaScriptingException:
            return f"[Closed] {cls}(view_index=None, color_blending_id={self.color_blending_id})"

        try:
            name = self.file_name
        except CartaScriptingException:
            return f"[Closed] {cls}(view_index={index}, color_blending_id={self.color_blending_id})"

        return f"{cls}(view_index={index}, color_blending_id={self.color_blending_id}, file_name={name!r})"

    # METADATA

    @property
    def _base_frame(self):
        """The base image, or ``None`` if the session has no spatial reference.

        The frontend then lists the other layers as the frames of the color blending, so the base image is not read from
        them.
        """
        image_id = none_if_null(lambda: self.get_value("baseFrame", return_path="frameInfo.fileId"))
        return None if image_id is None else Image(self.session, image_id)

    @property
    def _navigation_image(self):
        return self._base_frame

    @property
    def file_name(self) -> str:
        """The name of the image.

        Returns
        -------
        string
            The image name.
        """
        return self.get_value("filename")

    # LAYERS

    @property
    def alphas(self) -> list[float]:
        """The alpha value list for the color blending layers.

        Returns
        -------
        list of float
            The alpha values.
        """
        return self.get_value("alpha")

    @property
    def depth(self) -> int:
        """The number of layers in the color blending.

        Returns
        -------
        integer
            The number of layers.
        """
        return self.get_value("frames.length")

    @validate(Evaluate(IterableOf, Number(0, 1), Attr("depth"), Attr("depth")))
    def set_alphas(self, alpha_list: Collection[float]) -> None:
        """Set the alpha value for the color blending layers.

        Parameters
        ----------
        alpha_list : {0}
            The alpha values.
        """
        for alpha, layer in zip(alpha_list, self.layers()):
            layer.set_alpha(alpha)

    @validate(NoneOr(Evaluate(IterableOf, Evaluate(Number, 0, Attr("depth"), Number.INCLUDE_MIN, step=1))))
    def layers(self, layer_ids: Collection[int] | None = None) -> list[Layer]:
        """Return all or selected Layer objects for this color blending.

        When no layer IDs are supplied, all layers are returned. When layer
        IDs are supplied, the layers are returned in the requested order.
        Duplicate layer IDs are preserved.

        Parameters
        ----------
        layer_ids : {0}
            The layer IDs to return. By default, all layers are returned.

        Returns
        -------
        list of :obj:`carta.color_blending.Layer`
            The requested layers.
        """
        if layer_ids is None:
            layer_ids = range(self.depth)
        return Layer.from_list(self, layer_ids)

    @validate(InstanceOf(Image))
    def add_layer(self, image: Image) -> None:
        """Add a new layer to the color blending.

        Parameters
        ----------
        image : :obj:`carta.image.Image`
            The image to add.
        """
        self.call_action("addSelectedFrame", image._frame)

    @validate(Evaluate(Number, 0, Attr("depth"), Number.INCLUDE_MIN, step=1))
    def delete_layer(self, layer_index: int) -> None:
        """Delete a layer from the color blending.

        Parameters
        ----------
        layer_index : {0}
            The layer index. If the base layer (layer_index = 0) is deleted,
            the next layer becomes the spatial reference. If it is the only
            layer, the color blending is closed.
        """
        if layer_index == 0:
            layers = self.layers()
            if len(layers) == 1:
                self.close()
                return

            Image(self.session, layers[1].image_id).make_spatial_reference()
            return
        self.call_action("deleteSelectedFrame", layer_index - 1)

    @validate(
        Evaluate(Number, 0, Attr("depth"), Number.INCLUDE_MIN, step=1),
        InstanceOf(Image),
    )
    def set_layer_image(self, layer_index: int, image: Image) -> None:
        """Set the image for a layer at a specified index in the color blending.

        Parameters
        ----------
        layer_index : {0}
            The layer index. If the base layer (layer_index = 0) is selected,
            ``image`` becomes the new spatial reference. Otherwise, the
            specified secondary layer is replaced.
        image : {1}
            The image to set.

        Raises
        ------
        CartaValidationFailed
            If ``image`` is already present in this color blending.
        """
        image_id = image.image_id
        layer_image_ids = self.get_value("frames", return_path="frameInfo.fileId")
        if image_id in layer_image_ids:
            raise CartaValidationFailed(f"Image with image_id={image_id} is already in the color blending layers.")

        if layer_index == 0:
            image.set_spatial_matching(True)
            image.make_spatial_reference()
            return
        self.call_action("setSelectedFrame", layer_index - 1, image._frame)

    # RENDERING

    @validate(Constant(ColormapSet))
    def set_colormap_set(self, colormap_set: ColormapSet) -> None:
        """Set the colormap set for the color blending.

        Parameters
        ----------
        colormap_set : {0}
            The colormap set.
        """
        self.call_action("applyColormapSet", colormap_set)

    # STATE

    def describe(self) -> dict[str, Any]:
        """The current state of the color blending, in one dictionary.

        The keys are the names of the properties of the color blending, such as ``"raster_visible"``, ``"zoom_level"`` and ``"is_active"``, and ``"layers"`` lists the layers with the properties of :obj:`carta.color_blending.Layer`. The values are converted to plain JSON values in the same way as by :obj:`carta.image.Image.describe`. ``alphas`` and ``depth`` are left out, because the layers give them.

        The view of a color blending is the view of its base image, which is the spatial reference. If the spatial reference has been cleared, ``"center"``, ``"zoom_level"`` and ``"view_bounds"`` are ``None``.

        This reads the state in three requests, so a view which is opened or closed between them can give a ``"view_index"`` of ``None``.

        Returns
        -------
        dict
            The state of the color blending.

        Raises
        ------
        CartaBadID
            If the color blending is no longer open.
        """
        blending, layers = self._values()
        return json_value(self._state(blending, layers, self.session._app_state()))

    def _values(self):
        """Read the values of the color blending and of its layers."""
        color_blending_id = self.color_blending_id
        try:
            blending = self.session.get_value(
                f"imageViewConfigStore.colorBlendingImageMap[{color_blending_id}]",
                return_path=[
                    "id",
                    "filename",
                    "alpha",
                    "isRasterVisible",
                    "isContourVisible",
                    "isVectorOverlayVisible",
                    "baseFrame.center?",
                    "baseFrame.zoomLevel?",
                    "baseFrame.spatialReference.zoomLevel?",
                    "baseFrame.requiredFrameView?",
                ],
            )
            layers = self.session.get_value(
                f"imageViewConfigStore.colorBlendingImageMap[{color_blending_id}].frames",
                return_path=[
                    "frameInfo.fileId",
                    "frameInfo.fileInfo.name",
                    "renderConfig.colorMap",
                    "renderConfig.isInverted",
                ],
            )
        except CartaActionFailed as e:
            missing = f"Missing macro target: imageViewConfigStore.colorBlendingImageMap[{color_blending_id}]"
            if (e.frontend_message or "").startswith(missing):
                raise CartaBadID(f"No color blending with color_blending_id={color_blending_id} is open.") from e
            raise
        return blending, layers

    @staticmethod
    def _state(blending, layers, app):
        """The values of the properties of a color blending, from the values read by :obj:`carta.color_blending.ColorBlending._values` and :obj:`carta.session.Session._app_state`."""
        color_blending_id = blending["id"]
        reference_zoom = blending["baseFrame.spatialReference.zoomLevel"]
        zoom = blending["baseFrame.zoomLevel"]
        center = blending["baseFrame.center"]
        bounds = blending["baseFrame.requiredFrameView"]
        # The base layer is the spatial reference. Without one, the layers are the other layers.
        has_base = zoom is not None
        key = (ImageType.COLOR_BLENDING, color_blending_id)
        return {
            "color_blending_id": color_blending_id,
            "view_index": app["view_indices"].get(key),
            "file_name": blending["filename"],
            "is_active": app["active_view"] == key,
            "raster_visible": blending["isRasterVisible"],
            "contour_visible": blending["isContourVisible"],
            "vector_overlay_visible": blending["isVectorOverlayVisible"],
            "center": (center["x"], center["y"]) if has_base else None,
            "zoom_level": (zoom if reference_zoom is None else reference_zoom) if has_base else None,
            "view_bounds": ViewBounds(bounds["xMin"], bounds["xMax"], bounds["yMin"], bounds["yMax"])
            if has_base
            else None,
            "layers": [
                {
                    "layer_id": layer_id,
                    "image_id": layer["frameInfo.fileId"],
                    "file_name": layer["frameInfo.fileInfo.name"],
                    "colormap": None
                    if layer["renderConfig.colorMap"] == "custom"
                    else Colormap(layer["renderConfig.colorMap"]),
                    "colormap_inverted": layer["renderConfig.isInverted"],
                    # Like Layer.alpha, and like the image the frontend draws, also without a base layer.
                    "alpha": blending["alpha"][layer_id],
                }
                for layer_id, layer in enumerate(layers)
            ],
        }

    # VISIBILITY

    @property
    def raster_visible(self) -> bool:
        """Whether the raster component is visible.

        Returns
        -------
        boolean
            Whether the raster component is visible.
        """
        return self.get_value("isRasterVisible")

    @property
    def contour_visible(self) -> bool:
        """Whether the contour component is visible.

        Returns
        -------
        boolean
            Whether the contour component is visible.
        """
        return self.get_value("isContourVisible")

    @property
    def vector_overlay_visible(self) -> bool:
        """Whether the vector overlay is visible.

        Returns
        -------
        boolean
            Whether the vector overlay is visible.
        """
        return self.get_value("isVectorOverlayVisible")

    @validate(Boolean())
    def set_raster_visible(self, state: bool) -> None:
        """Set the raster component visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        is_visible = self.get_value("isRasterVisible")
        if is_visible != state:
            self.call_action("toggleRasterVisible")

    @validate(Boolean())
    def set_contour_visible(self, state: bool) -> None:
        """Set the contour component visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        is_visible = self.get_value("isContourVisible")
        if is_visible != state:
            self.call_action("toggleContourVisible")

    @validate(Boolean())
    def set_vector_overlay_visible(self, state: bool) -> None:
        """Set the vector overlay visibility.

        Parameters
        ----------
        state : {0}
            The desired visibility state.
        """
        is_visible = self.get_value("isVectorOverlayVisible")
        if is_visible != state:
            self.call_action("toggleVectorOverlayVisible")

    # CLOSE

    def close(self) -> None:
        """Close this color blending object."""
        self.session.call_action("imageViewConfigStore.removeColorBlending", self._frame)
