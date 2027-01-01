"""Tests for the describe methods.

The main tests run both the describe methods and the properties against the same fake frontend, so that a
difference between a property and its value in a description is caught.
"""

import copy
import inspect
import json
import re

import pytest

from carta.color_blending import ColorBlending, Layer
from carta.constants import Colormap as CM
from carta.constants import ImageType
from carta.constants import Scaling as SC
from carta.contours import Contours
from carta.image import Image
from carta.raster import Raster
from carta.session import Session
from carta.util import CartaActionFailed, CartaBadID, json_value
from carta.vector_overlay import VectorOverlay
from carta.view import ViewBounds

# FAKE FRONTEND


def render_config(**values):
    config = {
        "colorMap": "viridis",
        "isInverted": False,
        "numSteps": 0,
        "scaling": 1,
        "alpha": 1000,
        "gamma": 1,
        "scaleMinVal": -0.5,
        "scaleMaxVal": 2.5,
        "selectedPercentileVal": 99.5,
        "clipRule": None,
        "clipRegionId": None,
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
        "beamProperties": {"majorAxis": 0.5, "minorAxis": 0.25, "angle": -30.0, "x": 5, "y": 2.5},
        "restFreqStore": {"restFreqInHz": 230.538e9},
        "chosen": {"channel": 2, "pixels": {"masks": [{"stokes": 0, "min": 0.5, "isInsideHidden": False}]}},
        "requiredPolarization": 1,
        "polarizations": [1],
        "stokesNumbers": [0],
        "spectralSystem": "LSRK",
        "spectralType": "VRAD",
        "spectralUnit": "km/s",
        "isValidWcs": True,
        "isPVImage": False,
        "center": {"x": 4.5, "y": 9.5},
        "zoomLevel": 2.0,
        "requiredFrameView": {"xMin": 0, "xMax": 10, "yMin": 1, "yMax": 21},
        "isOffsetCoord": False,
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
        beamProperties=None,
        isOffsetCoord=True,
        offsetCenter={"x": 3.0, "y": 4.0},
        restFreqStore={"restFreqInHz": None},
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
        "baseFrame": first,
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
            "panelRows": 2,
            "panelColumns": 3,
            "multiPanelMode": "fixed",
            "colorBlendingImageMap": {0: blending},
        },
        "fullViewWidth": 800,
        "fullViewHeight": 600,
        "pixelRatio": 2,
        "imageRatio": 1,
        "isReadOnly": False,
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


def script_state(is_detailed):
    """The regions of both images, which are matched, the widgets and the animator."""
    region = {
        "regionId": 5,
        "name": "source",
        "regionType": 4,
        "center": {"x": 1, "y": 2},
        "size": {"x": 3, "y": 4},
        "rotation": 0,
        "color": "#2EE6D6",
        "isLocked": False,
        "isVisible": True,
        "isSelected": True,
        "isAddedByScript": False,
    }
    images = [{"fileId": i, "ownerId": 0, "sharedWith": [1 - i], "count": 1, "selectedRegionIds": [5]} for i in (0, 1)]
    if is_detailed:
        images = [{**image, "regions": [region]} for image in images]
    animation = {"isPlaying": False, "mode": "channel", "playMode": "forward", "step": 1, "frameRate": 5}
    shown = {"fileId": 0, "channels": [0, 9], "channel": 3, "stokes": "I", "imageIndex": 0}
    widgets = [{"id": "image-view", "type": "image-view", "title": "", "place": "docked"}]
    return {"images": images, "widgets": widgets, "animation": {**animation, **shown}}


class FakeFrontend:
    def __init__(self, store):
        self.store = store
        self.requests = []

    def call_action(self, path, *args, **kwargs):
        if path == "scripting.getState":
            return script_state(*args)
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


# PROPERTIES WHICH A DESCRIPTION MUST CONTAIN
#
# Every public property must be in the description of its object, unless it is listed here. A new property
# makes these tests fail until it is added to the description or to the exclusions.

EXCLUDED = {
    Image: {
        "axes",
        "header",
        "polarizations",
        "spectral_systems_supported",
        "spectral_coordinate_types_supported",
        # A list with one value per channel; "spectral_coordinate", "spectral_system" and "rest_frequency" describe it.
        "spectral_axis",
        # "shape" gives these.
        "width",
        "height",
        "depth",
        "num_polarizations",
        "ndim",
        # An object with its own requests.
        "mask",
        "scale_bar",
    },
    # "clip_region_id" gives the ID.
    Raster: {"clip_region"},
    # "layers" gives these.
    ColorBlending: {"alphas", "depth"},
    # The view index of the layer's image, which is in the description of the image.
    Layer: {"view_index"},
    # Client settings and the frontend version, which are not part of the state. The time series needs its own request.
    Session: {"theme", "default_timeout", "carta_version", "time_series", "time_series_steps"},
}


def properties(cls):
    names = {
        name for name, value in inspect.getmembers(cls) if isinstance(value, property) and not name.startswith("_")
    }
    return sorted(names - EXCLUDED.get(cls, set()))


IMAGE_PROPERTIES = properties(Image)
RASTER_PROPERTIES = properties(Raster)
CONTOUR_PROPERTIES = properties(Contours)
VECTOR_OVERLAY_PROPERTIES = properties(VectorOverlay)
COLOR_BLENDING_PROPERTIES = properties(ColorBlending)
LAYER_PROPERTIES = properties(Layer)
SESSION_PROPERTIES = properties(Session)
REGION_KEYS = {"num_regions", "selected_regions", "regions_shared_with"}


# IMAGE


@pytest.mark.parametrize("image_id", [0, 1])
def test_image_describe_matches_the_properties(session, frontend, image_id):
    image = Image(session, image_id)
    described = image.describe()

    assert set(described) == {*IMAGE_PROPERTIES, *REGION_KEYS, "regions", "image_id", "raster", "contours", "vectors"}
    for name in IMAGE_PROPERTIES:
        assert described[name] == json_value(getattr(image, name)), name
    for key, obj, names in (
        ("raster", image.raster, RASTER_PROPERTIES),
        ("contours", image.contours, CONTOUR_PROPERTIES),
        ("vectors", image.vectors, VECTOR_OVERLAY_PROPERTIES),
    ):
        assert set(described[key]) - {"clip_region_id"} == set(names), key
        for name in names:
            assert described[key][name] == json_value(getattr(obj, name)), f"{key}.{name}"
    json.dumps(described)


def test_image_describe_values(session, frontend):
    described = Image(session, 1).describe()
    assert described["shape"] == [5, 20, 10]
    [region] = described["regions"]
    assert (region["region_id"], region["region_type"], region["center"]) == (5, "ELLIPSE", [1, 2])
    assert region["is_selected"] and "text" not in region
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
    assert Image(session, 1).is_active is True
    assert Image(session, 0).describe()["is_active"] is False
    # The base image of the active color blending is not active.
    frontend.store["activeImage"] = {"type": ImageType.COLOR_BLENDING, "store": {"id": 0}}
    assert Image(session, 0).describe()["is_active"] is False
    assert Image(session, 0).is_active is False


def test_image_describe_of_a_closed_image(session, frontend):
    with pytest.raises(CartaBadID, match="image_id=7"):
        Image(session, 7).describe()


def test_image_describe_does_not_hide_other_missing_targets(session, mocker):
    mocker.patch.object(
        session, "get_value", side_effect=CartaActionFailed("failed", frontend_message="Missing macro target: frameMap")
    )
    with pytest.raises(CartaActionFailed) as e:
        Image(session, 7).describe()
    assert not isinstance(e.value, CartaBadID)


# COLOR BLENDING


def test_color_blending_describe_matches_the_properties(session, frontend):
    blending = ColorBlending(session, 0)
    described = blending.describe()

    assert set(described) == {*COLOR_BLENDING_PROPERTIES, "color_blending_id", "layers"}
    for name in COLOR_BLENDING_PROPERTIES:
        assert described[name] == json_value(getattr(blending, name)), name
    assert described["is_active"] is True
    assert len(described["layers"]) == 2
    for described_layer, layer in zip(described["layers"], blending.layers()):
        assert set(described_layer) == {*LAYER_PROPERTIES, "layer_id"}
        for name in LAYER_PROPERTIES:
            assert described_layer[name] == json_value(getattr(layer, name)), name
        assert described_layer["layer_id"] == layer.layer_id
    assert described["layers"][1]["colormap"] is None
    json.dumps(described)


def test_color_blending_describe_without_a_base_image(session, frontend):
    blending = frontend.store["imageViewConfigStore"]["colorBlendingImageMap"][0]
    # Without a spatial reference, the frontend's layers are the other layers.
    blending["baseFrame"] = None
    blending["frames"] = blending["frames"][1:]
    color_blending = ColorBlending(session, 0)
    described = color_blending.describe()
    assert (described["center"], described["zoom_level"], described["view_bounds"]) == (None, None, None)
    assert (color_blending.center, color_blending.zoom_level, color_blending.view_bounds) == (None, None, None)
    assert [(layer["image_id"], layer["alpha"]) for layer in described["layers"]] == [(1, 1)]
    assert [layer["alpha"] for layer in described["layers"]] == [layer.alpha for layer in color_blending.layers()]


def test_color_blending_describe_of_a_closed_color_blending(session, frontend):
    with pytest.raises(CartaBadID, match="color_blending_id=4"):
        ColorBlending(session, 4).describe()


# SESSION


def test_session_describe_summary(session, frontend):
    def regions(other):
        return {"num_regions": 1, "selected_regions": [5], "regions_shared_with": [other]}

    described = session.describe()
    assert described.pop("widgets") == [{"type": "image-view", "place": "docked"}]
    animator = described.pop("animator")
    assert (animator["mode"], animator["channels"], animator["polarization"]) == ("channel", [0, 9], "I")
    assert described == {
        "images": [
            {"image_id": 0, "view_index": 0, "file_name": "image0.fits", "is_active": False, **regions(1)},
            {"image_id": 1, "view_index": 1, "file_name": "image1.fits", "is_active": False, **regions(0)},
        ],
        "color_blendings": [
            {"color_blending_id": 0, "view_index": 2, "file_name": "Color blending 1", "is_active": True}
        ],
        "active_view": {"color_blending_id": 0},
        "spatial_reference": 0,
        "spectral_reference": None,
        "raster_scaling_reference": None,
        "viewer_mode": "MULTIPLE",
        "viewer_grid": [2, 3, "FIXED"],
        "cursor": [1.5, 2.5],
        "view_size": [800, 600],
        "device_pixel_ratio": 2,
        "read_only": False,
    }
    assert len(frontend.requests) == 3


def test_session_describe_summary_matches_the_properties(session, frontend):
    described = session.describe()
    assert set(described) == {*SESSION_PROPERTIES, "images", "color_blendings", "widgets", "animator"}
    for name in ("viewer_mode", "viewer_grid", "cursor", "view_size", "device_pixel_ratio", "read_only"):
        assert described[name] == json_value(getattr(session, name)), name
    for name in ("spatial_reference", "spectral_reference", "raster_scaling_reference"):
        reference = getattr(session, name)
        assert described[name] == (None if reference is None else reference.image_id), name
    assert described["active_view"] == {"color_blending_id": session.active_view.color_blending_id}


@pytest.mark.parametrize(
    "view_type,expected",
    [
        (ImageType.FRAME, {"image_id": 5}),
        (ImageType.COLOR_BLENDING, {"color_blending_id": 5}),
        (ImageType.PV_PREVIEW, {"pv_preview_id": 5}),
    ],
)
def test_session_describe_active_view(session, frontend, view_type, expected):
    frontend.store["activeImage"] = {"type": view_type, "store": {"id": 5}}
    assert session.describe()["active_view"] == expected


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
