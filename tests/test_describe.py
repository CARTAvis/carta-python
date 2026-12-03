"""Tests for the describe methods.

The main tests run both the describe methods and the properties against the same fake frontend, so that a
difference between a property and its value in a description is caught.
"""

import copy
import json
import re

import pytest

from carta.color_blending import ColorBlending
from carta.constants import Colormap as CM
from carta.constants import ImageType
from carta.constants import Scaling as SC
from carta.image import Image
from carta.util import CartaActionFailed, CartaBadID, json_value
from carta.view import ViewBounds

# FAKE FRONTEND


def render_config(**values):
    config = {
        "colorMap": "viridis",
        "isInverted": False,
        "scaling": 1,
        "alpha": 1000,
        "gamma": 1,
        "scaleMinVal": -0.5,
        "scaleMaxVal": 2.5,
        "selectedPercentileVal": 99.5,
        "bias": 0,
        "contrast": 1,
        "isVisible": True,
    }
    config.update(values)
    return config


def contour_config(**values):
    config = {
        "isEnabled": True,
        "levels": [0.1, 0.2],
        "smoothingMode": 2,
        "smoothingFactor": 4,
        "dashMode": "Negative only",
        "thickness": 1.5,
        "isColormapEnabled": False,
        "color": {"r": 255, "g": 0, "b": 0, "a": 1},
        "colormap": "viridis",
        "colormapBias": 0,
        "colormapContrast": 1,
        "isVisible": True,
    }
    config.update(values)
    return config


def vector_overlay_config(**values):
    config = {
        "isEnabled": False,
        "angularSource": 1,
        "intensitySource": 0,
        "pixelAveraging": 4,
        "isFractionalIntensity": False,
        "isThresholdEnabled": True,
        "threshold": 0.01,
        "thresholdOption": 14,
        "isDebiasing": False,
        "qError": 0,
        "uError": 0,
        "intensityMin": None,
        "intensityMax": 3.0,
        "lengthMin": 0,
        "lengthMax": 20,
        "rotationOffset": 0,
        "thickness": 1,
        "isColormapEnabled": True,
        "color": {"r": 0, "g": 0, "b": 0, "a": 1},
        "colormap": "magma",
        "colormapBias": 0,
        "colormapContrast": 1,
        "isVisible": True,
    }
    config.update(values)
    return config


def frame(image_id, **values):
    store = {
        "id": image_id,
        "frameInfo": {
            "fileId": image_id,
            "fileInfo": {"name": f"image{image_id}.fits"},
            "directory": "/data",
            "fileInfoExtended": {"width": 10, "height": 20, "depth": 5, "stokes": 1, "dimensions": 3},
        },
        "requiredUnit": "Jy/beam",
        "requiredChannel": 2,
        "requiredPolarization": 1,
        "spectralSystem": "LSRK",
        "spectralType": "VRAD",
        "spectralUnit": "km/s",
        "isValidWcs": True,
        "isPVImage": False,
        "center": {"x": 4.5, "y": 9.5},
        "zoomLevel": 2.0,
        "requiredFrameView": {"xMin": 0, "xMax": 10, "yMin": 1, "yMax": 21},
        "spatialReference": None,
        "spectralReference": None,
        "rasterScalingReference": None,
        "renderConfig": render_config(),
        "contourConfig": contour_config(),
        "vectorOverlayConfig": vector_overlay_config(),
        "cursorInfo": {"posImageSpace": {"x": 1.5, "y": 2.5}},
    }
    store.update(values)
    return store


def app_store():
    """Two images, the second spatially matched to the first, and a color blending of both, which is active."""
    first = frame(0)
    second = frame(
        1,
        spatialReference=first,
        zoomLevel=1.0,
        requiredUnit="",
        requiredPolarization=None,
        spectralSystem="",
        spectralType="",
        spectralUnit="",
        renderConfig=render_config(colorMap="custom", selectedPercentileVal=-1, scaling=0),
        contourConfig=contour_config(isColormapEnabled=True, colormap="inferno"),
        vectorOverlayConfig=vector_overlay_config(isColormapEnabled=False, isDebiasing=True, qError=0.1, uError=0.2),
    )
    blending = {
        "id": 0,
        "filename": "Color blending 1",
        "alpha": [1, 0.5],
        "isRasterVisible": True,
        "isContourVisible": False,
        "isVectorOverlayVisible": True,
        "frames": [first, second],
    }
    return {
        "frameMap": {0: first, 1: second},
        "frames": [first, second],
        "activeImage": {"type": ImageType.COLOR_BLENDING, "store": blending},
        "activeFrame": first,
        "spatialReference": first,
        "spectralReference": None,
        "rasterScalingReference": None,
        "imageViewConfigStore": {
            "imageListSummary": [
                {"type": ImageType.FRAME, "id": 0},
                {"type": ImageType.FRAME, "id": 1},
                {"type": ImageType.COLOR_BLENDING, "id": 0},
            ],
            "imagePanelMode": "fixed",
            "colorBlendingImageMap": {0: blending},
        },
        "preferenceStore": {"imagePanelRows": 2, "imagePanelColumns": 3, "imagePanelMode": "fixed"},
        "fullViewWidth": 800,
        "fullViewHeight": 600,
        "pixelRatio": 2,
        "imageRatio": 1,
    }


MISSING = object()


def lookup(value, path):
    """Follow a path like lodash's get: return MISSING if any step is missing or has a null parent."""
    for step in re.findall(r"[^.\[\]]+", path):
        if isinstance(value, dict):
            key = int(step) if step.isdigit() and int(step) in value else step
            if key not in value:
                return MISSING
            value = value[key]
        elif isinstance(value, list) and step.isdigit() and int(step) < len(value):
            value = value[int(step)]
        elif isinstance(value, list) and step == "length":
            value = len(value)
        else:
            return MISSING
    return value


def fail(message):
    raise CartaActionFailed("failed", frontend_message=message)


def select(value, return_path):
    """Apply a return path to one object, as ScriptingService.selectReturnPath does."""
    if isinstance(return_path, str):
        selected = lookup(value, return_path)
        if selected is MISSING:
            fail(f"Response path not found: {return_path}")
        return selected
    entries = {path.removesuffix("?"): path for path in return_path} if isinstance(return_path, list) else return_path
    result = {}
    for key, path in entries.items():
        optional = path.endswith("?")
        selected = lookup(value, path.removesuffix("?"))
        if selected is MISSING:
            if not optional:
                fail(f"Response path not found: {path}")
            selected = None
        result[key] = selected
    return result


class FakeFrontend:
    def __init__(self, store):
        self.store = store
        self.requests = []

    def call_action(self, path, *args, **kwargs):
        assert path == "imageViewConfigStore.getImageListIndex", path
        views = self.store["imageViewConfigStore"]["imageListSummary"]
        return next((index for index, view in enumerate(views) if (view["type"], view["id"]) == tuple(args)), -1)

    def get_value(self, path, return_path=None):
        self.requests.append(path)
        target = self.store if path == "@app" else lookup(self.store, path)
        if target is MISSING:
            fail(f"Missing macro target: {path}")
        if return_path is None:
            return copy.deepcopy(target)
        if target is None or not isinstance(target, (dict, list)):
            fail("Cannot read response path from a non-object response: x")
        if isinstance(target, list):
            return copy.deepcopy([select(item, return_path) for item in target])
        if path.endswith("Map"):
            return copy.deepcopy({str(key): select(item, return_path) for key, item in target.items()})
        return copy.deepcopy(select(target, return_path))


@pytest.fixture
def frontend(session, mocker):
    fake = FakeFrontend(app_store())
    mocker.patch.object(session, "get_value", side_effect=fake.get_value)
    mocker.patch.object(session, "call_action", side_effect=fake.call_action)
    return fake


# PLAIN JSON VALUES


def test_json_value_converts_enums_named_tuples_and_tuples():
    value = {"a": (SC.LOG, CM.VIRIDIS), "b": [ViewBounds(0, 1, 2, 3)], "c": None, "d": "text"}
    assert json_value(value) == {
        "a": ["LOG", "VIRIDIS"],
        "b": [{"x_min": 0, "x_max": 1, "y_min": 2, "y_max": 3}],
        "c": None,
        "d": "text",
    }


# IMAGE


IMAGE_PROPERTIES = (
    "image_id",
    "view_index",
    "file_name",
    "directory",
    "shape",
    "unit",
    "channel",
    "polarization",
    "spectral_system",
    "spectral_coordinate",
    "valid_wcs",
    "is_pv",
    "center",
    "zoom_level",
    "view_bounds",
    "is_spatial_reference",
    "spatial_matching",
    "is_spectral_reference",
    "spectral_matching",
    "is_raster_scaling_reference",
    "raster_scaling_matching",
)

RASTER_PROPERTIES = (
    "colormap",
    "colormap_inverted",
    "scaling",
    "alpha",
    "gamma",
    "clip",
    "clip_rank",
    "bias",
    "contrast",
    "visible",
)

CONTOUR_PROPERTIES = (
    "applied",
    "levels",
    "smoothing_mode",
    "smoothing_factor",
    "dash_mode",
    "thickness",
    "color",
    "colormap",
    "bias",
    "contrast",
    "visible",
)

VECTOR_OVERLAY_PROPERTIES = (
    "applied",
    "angular_source",
    "intensity_source",
    "pixel_averaging",
    "fractional_intensity",
    "threshold",
    "threshold_option",
    "debiasing",
    "intensity_range",
    "length_range",
    "rotation_offset",
    "thickness",
    "color",
    "colormap",
    "bias",
    "contrast",
    "visible",
)


@pytest.mark.parametrize("image_id", [0, 1])
def test_image_describe_matches_the_properties(session, frontend, image_id):
    image = Image(session, image_id)
    described = image.describe()

    assert set(described) == {*IMAGE_PROPERTIES, "is_active", "raster", "contours", "vectors"}
    for name in IMAGE_PROPERTIES:
        assert described[name] == json_value(getattr(image, name)), name
    for key, obj, names in (
        ("raster", image.raster, RASTER_PROPERTIES),
        ("contours", image.contours, CONTOUR_PROPERTIES),
        ("vectors", image.vectors, VECTOR_OVERLAY_PROPERTIES),
    ):
        assert set(described[key]) == set(names), key
        for name in names:
            assert described[key][name] == json_value(getattr(obj, name)), f"{key}.{name}"
    assert described["is_active"] is False
    json.dumps(described)


def test_image_describe_values(session, frontend):
    described = Image(session, 1).describe()
    assert described["shape"] == [5, 20, 10]
    assert described["unit"] is None
    assert described["polarization"] is None
    assert described["spectral_coordinate"] is None
    assert described["zoom_level"] == 2.0  # the zoom level of the spatial reference
    assert described["view_bounds"] == {"x_min": 0, "x_max": 10, "y_min": 1, "y_max": 21}
    assert (described["spatial_matching"], described["is_spatial_reference"]) == (True, False)
    assert described["raster"]["colormap"] is None
    assert described["raster"]["scaling"] == "LINEAR"
    assert described["raster"]["clip_rank"] is None
    assert (described["contours"]["color"], described["contours"]["colormap"]) == (None, "INFERNO")
    assert described["vectors"]["intensity_range"] == ["AUTO", 3.0]
    assert described["vectors"]["debiasing"] == [0.1, 0.2]
    assert described["vectors"]["threshold_option"] == "PLINEAR"


def test_image_describe_uses_two_requests(session, frontend):
    Image(session, 0).describe()
    assert frontend.requests == ["frameMap[0]", "@app"]


def test_image_describe_is_active(session, frontend):
    frontend.store["activeImage"] = {"type": ImageType.FRAME, "store": frontend.store["frameMap"][1]}
    assert Image(session, 1).describe()["is_active"] is True
    assert Image(session, 0).describe()["is_active"] is False


def test_image_describe_of_a_closed_image(session, frontend):
    with pytest.raises(CartaBadID, match="image_id=7"):
        Image(session, 7).describe()


# COLOR BLENDING


def test_color_blending_describe(session, frontend):
    blending = ColorBlending(session, 0)
    described = blending.describe()

    for name in (
        "color_blending_id",
        "view_index",
        "file_name",
        "raster_visible",
        "contour_visible",
        "vector_overlay_visible",
        "center",
        "zoom_level",
        "view_bounds",
    ):
        assert described[name] == json_value(getattr(blending, name)), name
    assert described["is_active"] is True
    assert len(described["layers"]) == 2
    for described_layer, layer in zip(described["layers"], blending.layers()):
        for name in ("layer_id", "image_id", "file_name", "colormap", "colormap_inverted", "alpha"):
            assert described_layer[name] == json_value(getattr(layer, name)), name
    assert described["layers"][1]["colormap"] is None
    assert len(frontend.requests) >= 3
    json.dumps(described)


def test_color_blending_describe_of_a_closed_color_blending(session, frontend):
    with pytest.raises(CartaBadID, match="color_blending_id=4"):
        ColorBlending(session, 4).describe()


# SESSION


def test_session_describe_summary(session, frontend):
    described = session.describe()
    assert described == {
        "images": [
            {"image_id": 0, "view_index": 0, "file_name": "image0.fits"},
            {"image_id": 1, "view_index": 1, "file_name": "image1.fits"},
        ],
        "color_blendings": [{"color_blending_id": 0, "view_index": 2, "file_name": "Color blending 1"}],
        "active_view": {"type": "COLOR_BLENDING", "id": 0},
        "spatial_reference": 0,
        "spectral_reference": None,
        "raster_scaling_reference": None,
        "viewer_mode": "MULTIPLE",
        "viewer_grid": [2, 3, "FIXED"],
        "cursor": [1.5, 2.5],
        "view_size": [800, 600],
        "device_pixel_ratio": 2,
    }
    assert len(frontend.requests) == 3


def test_session_describe_summary_matches_the_properties(session, frontend):
    described = session.describe()
    for name in ("viewer_mode", "viewer_grid", "cursor", "view_size", "device_pixel_ratio"):
        assert described[name] == json_value(getattr(session, name)), name
    assert described["spatial_reference"] == session.spatial_reference.image_id
    assert described["spectral_reference"] is None
    active = session.active_view
    assert described["active_view"] == {"type": active.VIEW_TYPE.name, "id": active.color_blending_id}


def test_session_describe_details(session, frontend):
    described = session.describe(details=True)
    assert described["images"] == [Image(session, 0).describe(), Image(session, 1).describe()]
    assert described["color_blendings"] == [ColorBlending(session, 0).describe()]


def test_session_describe_without_images(session, frontend):
    frontend.store.update(
        frameMap={},
        frames=[],
        activeImage=None,
        activeFrame=None,
        spatialReference=None,
    )
    frontend.store["imageViewConfigStore"].update(imageListSummary=[], colorBlendingImageMap={})
    described = session.describe(details=True)
    assert (described["images"], described["color_blendings"]) == ([], [])
    assert (described["active_view"], described["cursor"], described["spatial_reference"]) == (None, None, None)


def test_session_describe_with_single_panel(session, frontend):
    frontend.store["imageViewConfigStore"]["imagePanelMode"] = "none"
    assert session.describe()["viewer_mode"] == "SINGLE"
