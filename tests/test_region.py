import json

import pytest
import math

from carta.image import Image
from carta.region import Region, HasSizeMixin, _is_number_pair
from carta.session import Session
from carta.units import WorldValue
from carta.constants import (
    RegionType as RT,
    FileType as FT,
    CoordinateType as CT,
    AnnotationFontStyle as AFS,
    AnnotationFont as AF,
    PointShape as PS,
    TextPosition as TP,
    SpatialAxis as SA,
    NumberFormat as NF,
    CoordinateSystem as CS,
)
from carta.util import Point as Pt, Macro, CartaActionFailed, CartaBadID, CartaBadResponse, CartaValidationFailed
from tests.helpers import with_numpy, with_units

# FIXTURES

# Session and image mocks


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def session_method(session, mock_method):
    return mock_method(session)


@pytest.fixture
def image_method(image, mock_method):
    return mock_method(image)


@pytest.fixture(autouse=True)
def owner(request, image, mocker):
    """The image which owns the regions: the image itself, as if it is not matched to another one."""
    if "matched_image" not in request.fixturenames:
        mocker.patch("carta.region.RegionSet.owner", new_callable=mocker.PropertyMock, return_value=image)


@pytest.fixture
def matched_image(session, mocker):
    """An image which is matched to the image 7."""
    key = "spatialReference.frameInfo.fileId"
    values = {"frameMap[3]": {key: 7}, "frameMap[7]": {key: None}}
    mocker.patch.object(session, "get_value", side_effect=lambda path, return_path=None: values[path])
    return Image(session, 3)


def _number(value):
    """The number in a mocked coordinate or size, without its unit."""
    if isinstance(value, str):
        value = value.removesuffix("deg").rstrip('"')
    return int(float(value))


@pytest.fixture
def mock_to_world(image_method):
    return image_method("to_world_coordinate_points", lambda l: [(f"{x}deg", f"{y}deg") for (x, y) in l])


@pytest.fixture
def mock_to_angular(image_method):
    # The frontend gives the sizes as numbers in arcseconds.
    return image_method("to_angular_size_points", lambda l: [(x / 10, y / 10) for (x, y) in l])


# Regionset mocks


@pytest.fixture
def regionset_get_value(image, mock_get_value):
    return mock_get_value(image.regions)


@pytest.fixture
def regionset_call_action(image, mock_call_action):
    return mock_call_action(image.regions)


@pytest.fixture
def regionset_method(image, mock_method):
    return mock_method(image.regions)


@pytest.fixture
def mock_from_world(regionset_method):
    return regionset_method("_from_world_coordinates", lambda l: [(_number(x), _number(y)) for (x, y) in l])


@pytest.fixture
def mock_from_angular(regionset_method):
    return regionset_method("_from_angular_sizes", lambda l: [(_number(x), _number(y)) for (x, y) in l])


# The region-specific mocks are all factories, so that they can be used to mock different region subclasses (specified by region type)


@pytest.fixture
def region(image, mock_property):
    def func(region_type=None, region_id=0):
        clazz = Region if region_type is None else Region.region_class(region_type)
        mock_property(f"carta.region.{clazz.__name__}")("region_type", region_type)
        reg = clazz(image.regions, region_id)
        return reg

    return func


@pytest.fixture
def get_value(mocker):
    def func(reg, mock_value=None):
        return mocker.patch.object(reg, "get_value", return_value=mock_value)

    return func


@pytest.fixture
def call_action(mock_call_action):
    def func(reg):
        return mock_call_action(reg)

    return func


@pytest.fixture
def property_(mock_property):
    def func(reg):
        return mock_property(f"carta.region.{reg.__class__.__name__}")

    return func


@pytest.fixture
def method(mock_method):
    def func(reg):
        return mock_method(reg)

    return func


# TESTS

# REGION SET


@pytest.mark.parametrize(
    "ignore_cursor,expected_items",
    [
        (True, [2, 3]),
        (False, [1, 2, 3]),
    ],
)
def test_regionset_list(mocker, image, regionset_get_value, ignore_cursor, expected_items):
    regionset_get_value.side_effect = [[1, 2, 3]]
    mock_from_list = mocker.patch.object(Region, "_from_list")
    image.regions.list(ignore_cursor)
    regionset_get_value.assert_called_with("regionList")
    mock_from_list.assert_called_with(image.regions, expected_items)


def test_regionset_get(mocker, image, regionset_get_value):
    regionset_get_value.side_effect = [RT.RECTANGLE]
    mock_existing = mocker.patch.object(Region, "_existing")
    image.regions.get(1)
    regionset_get_value.assert_called_with("regionMap[1]", return_path="regionType")
    mock_existing.assert_called_with(RT.RECTANGLE, image.regions, 1)


@pytest.mark.parametrize("region_id", [-1, 1.5])
def test_regionset_get_refuses_values_which_are_not_ids(image, regionset_get_value, region_id):
    with pytest.raises(CartaValidationFailed):
        image.regions.get(region_id)
    regionset_get_value.assert_not_called()


@pytest.mark.parametrize("region_ids", ["2", {2: 3}, [1.9], [-1]])
def test_regionset_export_to_refuses_region_ids_which_are_not_a_collection(
    image, session_method, session_call_action, region_ids
):
    session_method("resolve_file_path", ["/path/to/directory/"])
    with pytest.raises(CartaValidationFailed):
        image.regions.export_to("output_region_file", CT.WORLD, FT.CRTF, region_ids)
    session_call_action.assert_not_called()


@pytest.mark.parametrize("error", [CartaBadResponse("no region"), CartaActionFailed("no region")])
def test_regionset_get_missing_region(image, regionset_get_value, error):
    regionset_get_value.side_effect = error

    with pytest.raises(CartaBadID, match="Could not find region with ID 7"):
        image.regions.get(7)


def test_regionset_import_from(mocker, image, session_method, session_call_action):
    session_method("resolve_file_path", ["/path/to/directory/"])
    session_call_action.side_effect = [FT.CRTF, None]
    image.regions.import_from("input_region_file")
    session_call_action.assert_has_calls(
        [
            mocker.call(
                "backendService.getRegionFileInfo",
                "/path/to/directory/",
                "input_region_file",
                return_path="fileInfo.type",
            ),
            mocker.call("importRegion", "/path/to/directory/", "input_region_file", FT.CRTF, image._frame),
        ]
    )


@pytest.mark.parametrize("coordinate_type", [CT.PIXEL, CT.WORLD])
@pytest.mark.parametrize("file_type", [FT.CRTF, FT.DS9_REG])
@pytest.mark.parametrize(
    "region_ids,expected_region_ids", [(None, None), ([2, 3], [2, 3]), ([4], [4]), ({4, 2}, [2, 4])]
)
def test_regionset_export_to_projects_region_ids(
    mocker,
    image,
    session_method,
    session_call_action,
    regionset_get_value,
    coordinate_type,
    file_type,
    region_ids,
    expected_region_ids,
):
    session_method("resolve_file_path", ["/path/to/directory/"])
    image.regions.export_to("output_region_file", coordinate_type, file_type, region_ids)
    settings = {
        "directory": "/path/to/directory/",
        "filename": "output_region_file",
        "fileType": "CRTF" if file_type == FT.CRTF else "DS9",
        "coordinateType": "world" if coordinate_type == CT.WORLD else "pixel",
        "canOverwrite": False,
    }
    if region_ids is not None:
        settings["regionIds"] = expected_region_ids
    session_call_action.assert_called_with("scripting.exportRegions", image.image_id, settings)
    if region_ids is not None:
        regionset_get_value.assert_not_called()


def test_regionset_add_region(mocker, image):
    mock_new = mocker.patch.object(Region, "_new")
    image.regions.add_region(RT.RECTANGLE, [(10, 10), (100, 100)], 90, "name")
    mock_new.assert_called_with(image.regions, RT.RECTANGLE, [(10, 10), (100, 100)], 90, "name")


def test_annulus_types():
    assert (RT.ANNULUS.is_annotation, RT.ANNULUS.label) == (False, "Annulus")
    assert (RT.ANNANNULUS.is_annotation, RT.ANNANNULUS.label) == (True, "Annulus - Ann")


def test_annulus_axes(region, get_value, call_action, mocker):
    reg = region(RT.ANNULUS)
    values = {"size": {"x": 8, "y": 4}, "innerSize": {"x": 4, "y": 2}}
    mocker.patch.object(reg, "get_value", side_effect=values.__getitem__)
    assert (reg.semi_axes, reg.inner_semi_axes, reg.size) == ((8, 4), (4, 2), (8, 16))
    mock_call = call_action(reg.session)
    reg.set_inner_semi_axes((6, 3))
    mock_call.assert_called_with("scripting.setAnnulusAxes", 0, 0, Pt(8, 4), Pt(6, 3))
    reg.set_axes((10, 10), (5, 5))
    mock_call.assert_called_with("scripting.setAnnulusAxes", 0, 0, Pt(10, 10), Pt(5, 5))


@pytest.mark.parametrize(
    "func,args,kwargs,expected_args,expected_kwargs",
    [
        ("add_point", [(10, 10)], {}, [RT.POINT, [(10, 10)]], {"name": ""}),
        ("add_point", [("10deg", "10deg")], {}, [RT.POINT, [(10, 10)]], {"name": ""}),
        ("add_point", [(10, 10)], {"annotation": True}, [RT.ANNPOINT, [(10, 10)]], {"name": ""}),
        ("add_point", [(10, 10)], {"name": "my region"}, [RT.POINT, [(10, 10)]], {"name": "my region"}),
        ("add_rectangle", [(10, 10), (20, 30)], {}, [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""], {}),
        (
            "add_rectangle",
            [("10deg", "10deg"), ("20deg", "30deg")],
            {},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        ("add_rectangle", [("10deg", "10deg"), (20, 30)], {}, [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""], {}),
        ("add_rectangle", [(10, 10), ("20deg", "30deg")], {}, [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""], {}),
        (
            "add_rectangle",
            [(10, 10), (20, 30)],
            {"annotation": True},
            [RT.ANNRECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        (
            "add_rectangle",
            [(10, 10), (20, 30)],
            {"name": "my region"},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, "my region"],
            {},
        ),
        ("add_rectangle", [(10, 10), (20, 30)], {"rotation": 45}, [RT.RECTANGLE, [(10, 10), (20, 30)], 45, ""], {}),
        ("add_rectangle_from_corners", [(0, -5), (20, 25)], {}, [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""], {}),
        (
            "add_rectangle_from_corners",
            [("0deg", "-5deg"), ("20deg", "25deg")],
            {},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        (
            "add_rectangle_from_corners",
            [("0deg", "-5deg"), (20, 25)],
            {},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        (
            "add_rectangle_from_corners",
            [(0, -5), ("20deg", "25deg")],
            {},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        (
            "add_rectangle_from_corners",
            [(0, -5), (20, 25)],
            {"annotation": True},
            [RT.ANNRECTANGLE, [(10, 10), (20, 30)], 0, ""],
            {},
        ),
        (
            "add_rectangle_from_corners",
            [(0, -5), (20, 25)],
            {"name": "my region"},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 0, "my region"],
            {},
        ),
        (
            "add_rectangle_from_corners",
            [(0, -5), (20, 25)],
            {"rotation": 45},
            [RT.RECTANGLE, [(10, 10), (20, 30)], 45, ""],
            {},
        ),
        ("add_ellipse", [(10, 10), (10, 15)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse", [("10deg", "10deg"), ("10deg", "15deg")], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse", [("10deg", "10deg"), (10, 15)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse", [(10, 10), ("10deg", "15deg")], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse", [(10, 10), (10, 15)], {"annotation": True}, [RT.ANNELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        (
            "add_ellipse",
            [(10, 10), (10, 15)],
            {"name": "my region"},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 0, "my region"],
            {},
        ),
        ("add_ellipse", [(10, 10), (10, 15)], {"rotation": 45}, [RT.ELLIPSE, [(10, 10), (10, 15)], 45, ""], {}),
        (
            "add_annulus",
            [(10, 10), (10, 15), (4, 6)],
            {},
            [RT.ANNULUS, [(10, 10), (10, 15), (4, 6)], 0, ""],
            {},
        ),
        (
            "add_annulus",
            [("10deg", "10deg"), ("10deg", "15deg"), (4, 6)],
            {"rotation": 45, "annotation": True, "name": "ring"},
            [RT.ANNANNULUS, [(10, 10), (10, 15), (4, 6)], 45, "ring"],
            {},
        ),
        ("add_ellipse_from_size", [(10, 10), (30, 20)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        (
            "add_ellipse_from_size",
            [("10deg", "10deg"), ("30deg", "20deg")],
            {},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""],
            {},
        ),
        ("add_ellipse_from_size", [("10deg", "10deg"), (30, 20)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse_from_size", [(10, 10), ("30deg", "20deg")], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        (
            "add_ellipse_from_size",
            [(10, 10), (30, 20)],
            {"annotation": True},
            [RT.ANNELLIPSE, [(10, 10), (10, 15)], 0, ""],
            {},
        ),
        (
            "add_ellipse_from_size",
            [(10, 10), (30, 20)],
            {"name": "my region"},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 0, "my region"],
            {},
        ),
        (
            "add_ellipse_from_size",
            [(10, 10), (30, 20)],
            {"rotation": 45},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 45, ""],
            {},
        ),
        ("add_ellipse_from_corners", [(-5, 0), (25, 20)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        (
            "add_ellipse_from_corners",
            [("-5deg", "0deg"), ("25deg", "20deg")],
            {},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""],
            {},
        ),
        ("add_ellipse_from_corners", [("-5deg", "0deg"), (25, 20)], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        ("add_ellipse_from_corners", [(-5, 0), ("25deg", "20deg")], {}, [RT.ELLIPSE, [(10, 10), (10, 15)], 0, ""], {}),
        (
            "add_ellipse_from_corners",
            [(-5, 0), (25, 20)],
            {"annotation": True},
            [RT.ANNELLIPSE, [(10, 10), (10, 15)], 0, ""],
            {},
        ),
        (
            "add_ellipse_from_corners",
            [(-5, 0), (25, 20)],
            {"name": "my region"},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 0, "my region"],
            {},
        ),
        (
            "add_ellipse_from_corners",
            [(-5, 0), (25, 20)],
            {"rotation": 45},
            [RT.ELLIPSE, [(10, 10), (10, 15)], 45, ""],
            {},
        ),
        (
            "add_polygon",
            [[(10, 10), (20, 20), (30, 30)]],
            {},
            [RT.POLYGON, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polygon",
            [[("10deg", "10deg"), ("20deg", "20deg"), ("30deg", "30deg")]],
            {},
            [RT.POLYGON, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polygon",
            [[(10, 10), (20, 20), (30, 30)]],
            {"annotation": True},
            [RT.ANNPOLYGON, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polygon",
            [[(10, 10), (20, 20), (30, 30)]],
            {"name": "my region"},
            [RT.POLYGON, [(10, 10), (20, 20), (30, 30)]],
            {"name": "my region"},
        ),
        ("add_line", [(10, 10), (20, 20)], {}, [RT.LINE, [(10, 10), (20, 20)]], {"name": ""}),
        ("add_line", [("10deg", "10deg"), ("20deg", "20deg")], {}, [RT.LINE, [(10, 10), (20, 20)]], {"name": ""}),
        ("add_line", [(10, 10), (20, 20)], {"annotation": True}, [RT.ANNLINE, [(10, 10), (20, 20)]], {"name": ""}),
        (
            "add_line",
            [(10, 10), (20, 20)],
            {"name": "my region"},
            [RT.LINE, [(10, 10), (20, 20)]],
            {"name": "my region"},
        ),
        (
            "add_polyline",
            [[(10, 10), (20, 20), (30, 30)]],
            {},
            [RT.POLYLINE, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polyline",
            [[("10deg", "10deg"), ("20deg", "20deg"), ("30deg", "30deg")]],
            {},
            [RT.POLYLINE, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polyline",
            [[(10, 10), (20, 20), (30, 30)]],
            {"annotation": True},
            [RT.ANNPOLYLINE, [(10, 10), (20, 20), (30, 30)]],
            {"name": ""},
        ),
        (
            "add_polyline",
            [[(10, 10), (20, 20), (30, 30)]],
            {"name": "my region"},
            [RT.POLYLINE, [(10, 10), (20, 20), (30, 30)]],
            {"name": "my region"},
        ),
        ("add_vector", [(10, 10), (20, 20)], {}, [RT.ANNVECTOR, [(10, 10), (20, 20)]], {"name": ""}),
        (
            "add_vector",
            [("10deg", "10deg"), ("20deg", "20deg")],
            {},
            [RT.ANNVECTOR, [(10, 10), (20, 20)]],
            {"name": ""},
        ),
        (
            "add_vector",
            [(10, 10), (20, 20)],
            {"name": "my region"},
            [RT.ANNVECTOR, [(10, 10), (20, 20)]],
            {"name": "my region"},
        ),
        ("add_text", [(10, 10), (20, 20), "text goes here"], {}, [RT.ANNTEXT, [(10, 10), (20, 20)], 0, ""], {}),
        (
            "add_text",
            [("10deg", "10deg"), ("20deg", "20deg"), "text goes here"],
            {},
            [RT.ANNTEXT, [(10, 10), (20, 20)], 0, ""],
            {},
        ),
        (
            "add_text",
            [("10deg", "10deg"), (20, 20), "text goes here"],
            {},
            [RT.ANNTEXT, [(10, 10), (20, 20)], 0, ""],
            {},
        ),
        (
            "add_text",
            [(10, 10), ("20deg", "20deg"), "text goes here"],
            {},
            [RT.ANNTEXT, [(10, 10), (20, 20)], 0, ""],
            {},
        ),
        (
            "add_text",
            [(10, 10), (20, 20), "text goes here"],
            {"name": "my region"},
            [RT.ANNTEXT, [(10, 10), (20, 20)], 0, "my region"],
            {},
        ),
        (
            "add_text",
            [(10, 10), (20, 20), "text goes here"],
            {"rotation": 45},
            [RT.ANNTEXT, [(10, 10), (20, 20)], 45, ""],
            {},
        ),
        ("add_compass", [(10, 10), 100], {}, [RT.ANNCOMPASS, [(10, 10), (100, 100)]], {"name": ""}),
        ("add_compass", [("10deg", "10deg"), 100], {}, [RT.ANNCOMPASS, [(10, 10), (100, 100)]], {"name": ""}),
        (
            "add_compass",
            [(10, 10), 100],
            {"name": "my region"},
            [RT.ANNCOMPASS, [(10, 10), (100, 100)]],
            {"name": "my region"},
        ),
        ("add_ruler", [(10, 10), (20, 20)], {}, [RT.ANNRULER, [(10, 10), (20, 20)]], {"name": ""}),
        ("add_ruler", [("10deg", "10deg"), ("20deg", "20deg")], {}, [RT.ANNRULER, [(10, 10), (20, 20)]], {"name": ""}),
        (
            "add_ruler",
            [(10, 10), (20, 20)],
            {"name": "my region"},
            [RT.ANNRULER, [(10, 10), (20, 20)]],
            {"name": "my region"},
        ),
    ],
)
def test_regionset_add_region_with_type(
    mocker,
    image,
    regionset_method,
    mock_from_world,
    mock_from_angular,
    region,
    func,
    args,
    kwargs,
    expected_args,
    expected_kwargs,
):
    mock_add_region = regionset_method("add_region", None)

    if func == "add_text":
        text_annotation = region(region_type=RT.ANNTEXT)
        mock_add_region.return_value = text_annotation
        mock_set_text = mocker.patch.object(text_annotation, "set_text")
        measure = mocker.patch.object(text_annotation, "_measure", return_value=False)

    getattr(image.regions, func)(*args, **kwargs)

    mock_add_region.assert_called_with(*expected_args, **expected_kwargs)

    if func == "add_text":
        mock_set_text.assert_called_with(args[2])
        measure.assert_called_once_with(False)


def test_regionset_clear(image, session_call_action):
    image.regions.clear()
    session_call_action.assert_called_with("scripting.clearRegions", image.image_id, {"canDeleteShared": False})
    image.regions.clear(shared=True)
    session_call_action.assert_called_with("scripting.clearRegions", image.image_id, {"canDeleteShared": True})


def test_regionset_selection(mocker, image, regionset_get_value, session_call_action, region):
    regionset_get_value.return_value = [{"id": 7, "type": RT.RECTANGLE}]
    [selected] = image.regions.selected
    assert (selected.region_id, selected.region_set) == (7, image.regions)
    image.regions.select([selected, 9])
    session_call_action.assert_called_with("scripting.selectRegions", image.image_id, [7, 9])
    image.regions.select([])
    session_call_action.assert_called_with("scripting.selectRegions", image.image_id, [])
    for wrong in ([-1], ["source"], selected):
        with pytest.raises(CartaValidationFailed):
            image.regions.select(wrong)


def test_text_box(mocker, image, regionset_method, region, session_call_action, caplog):
    text = region(region_type=RT.ANNTEXT)
    mocker.patch.object(text, "set_text")
    regionset_method("add_region", None).return_value = text
    session_call_action.return_value = {"width": 50, "height": 20, "isTextCutOff": True}
    image.regions.add_text((10, 20), text="S1")
    assert session_call_action.call_args.args[-1] == {"shouldFit": True}
    assert not caplog.records
    image.regions.add_text((10, 20), (5, 5), "S1: 5.77 Jy")
    assert session_call_action.call_args.args[-1] == {"shouldFit": False}
    assert "fit_to_text()" in caplog.text
    assert text.is_cut_off
    with pytest.raises(CartaValidationFailed, match="Give the text"):
        image.regions.add_text((10, 20))


@pytest.fixture
def no_requests(session, mocker):
    """Fail the test if the session sends any request to the frontend."""
    for name in ("call_action", "get_value"):
        mocker.patch.object(session, name, side_effect=AssertionError(f"{name} should not be called"))


def test_existing_region_caches_its_type_and_repr_sends_no_request(image, no_requests):
    reg = Region._existing(RT.RECTANGLE, image.regions, 3)

    assert reg.region_type is RT.RECTANGLE
    assert repr(reg) == "RectangularRegion(region_id=3, type=Rectangle)"


def test_region_repr_without_cached_type_sends_no_request(image, no_requests):
    assert repr(Region(image.regions, 3)) == "Region(region_id=3)"


def test_regions_are_equal_by_session_and_id(session, image, no_requests):
    other_image = Image(session, 1)
    rect = Region._existing(RT.RECTANGLE, image.regions, 3)

    # Matched images share their regions, so the image does not matter.
    assert rect == Region._existing(RT.RECTANGLE, other_image.regions, 3)
    assert hash(rect) == hash(Region._existing(RT.RECTANGLE, other_image.regions, 3))
    assert rect != Region._existing(RT.RECTANGLE, image.regions, 4)
    assert len({rect, Region(image.regions, 3), Region(image.regions, 4)}) == 2
    assert rect != Region(Image(Session(0, None), 0).regions, 3)
    assert rect.__eq__(image) is NotImplemented


def test_cursor_regions_are_equal_only_for_the_same_image(session, image, no_requests):
    other_image = Image(session, 1)

    assert Region(image.regions, 0) == Region(Image(session, 0).regions, 0)
    assert Region(image.regions, 0) != Region(other_image.regions, 0)
    assert hash(Region(image.regions, 0)) != hash(Region(other_image.regions, 0))


def test_region_type(image, get_value):
    reg = Region(image.regions, 0)  # Bypass the default to test the real region_type
    reg_get_value = get_value(reg, 3)

    region_type = reg.region_type

    reg_get_value.assert_called_with("regionType")
    assert region_type == RT.RECTANGLE


@pytest.mark.parametrize("region_type", {RT.RECTANGLE, RT.ANNRECTANGLE})
@pytest.mark.parametrize(
    "func,args,kwargs,expected_vertices,expected_delete",
    (
        # Corners only
        # (Note: apparent brc is actual blc because rectangle is rotated)
        ("as_polygon", [], {}, [(45.0, 10.0), (-5.0, 10.0), (-5.0, 50.0), (45.0, 50.0)], False),
        # Corners only + delete
        ("as_polygon", [], {"delete": True}, [(45.0, 10.0), (-5.0, 10.0), (-5.0, 50.0), (45.0, 50.0)], True),
        # Oversampling; default density of 10 vertices per degree; just enough for 1 extra vertex per long side
        (
            "as_polygon",
            [],
            {"oversampling": True},
            [(45.0, 10.0), (20.0, 10.0), (-5.0, 10.0), (-5.0, 50.0), (20.0, 50.0), (45.0, 50.0)],
            False,
        ),
        # Oversampling; density of 20 vertices per degree; 3 extra per long side + 1 extra per short side
        (
            "as_polygon",
            [],
            {"oversampling": True, "density": 20},
            [
                (45.0, 10.0),
                (32.5, 10.0),
                (20.0, 10.0),
                (7.5, 10.0),
                (-5.0, 10.0),
                (-5.0, 30.0),
                (-5.0, 50.0),
                (7.5, 50.0),
                (20.0, 50.0),
                (32.5, 50.0),
                (45.0, 50.0),
                (45.0, 30.0),
            ],
            False,
        ),
        # Oversampling; very low density; won't drop below 4 corners
        (
            "as_polygon",
            [],
            {"oversampling": True, "density": 1},
            [(45.0, 10.0), (-5.0, 10.0), (-5.0, 50.0), (45.0, 50.0)],
            False,
        ),
    ),
)
def test_rectangle_to_polygon(
    mocker,
    regionset_method,
    region,
    property_,
    method,
    region_type,
    func,
    args,
    kwargs,
    expected_vertices,
    expected_delete,
):
    mock_add_polygon = regionset_method("add_polygon", None)

    reg = region(region_type)
    property_(reg)("center", (20, 30))
    property_(reg)("size", (40, 50))
    property_(reg)("wcs_size", ("0.1deg", "0.2deg"))
    property_(reg)("rotation", 90)
    property_(reg)("name", "something")
    property_(reg)("color", "green")
    # A region read from a file can have a style outside the ranges of set_line_style.
    property_(reg)("line_width", 12)
    property_(reg)("dash_length", 60)
    mock_delete = method(reg)("delete", None)

    polygon = region(region_type=RT.POLYGON)
    mock_add_polygon.return_value = polygon
    mock_set_color = mocker.patch.object(polygon, "set_color")
    mock_call_action = mocker.patch.object(polygon, "call_action")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polygon.assert_called_with(
        expected_vertices, annotation=(region_type == RT.ANNRECTANGLE), name="something"
    )
    mock_set_color.assert_called_with("green")
    mock_call_action.assert_has_calls([mocker.call("setLineWidth", 12), mocker.call("setDashLength", 60)])

    if expected_delete:
        mock_delete.assert_called()
    else:
        mock_delete.assert_not_called()


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE})
@pytest.mark.parametrize(
    "func,args,kwargs,expected_vertices,expected_delete",
    (
        # Endpoints and midpoint only
        ("as_polyline", [], {}, [(10, 10), (20, 20), (30, 30)], False),
        # Endpoints and midpoint only + delete
        ("as_polyline", [], {"delete": True}, [(10, 10), (20, 20), (30, 30)], True),
        # Oversampling; default density of 10 vertices per degree - 5 segments
        (
            "as_polyline",
            [],
            {"oversampling": True},
            [(10.0, 10.0), (14.0, 14.0), (18.0, 18.0), (22.0, 22.0), (26.0, 26.0), (30.0, 30.0)],
            False,
        ),
        # Oversampling; density of 20 vertices per degree - 10 segments
        (
            "as_polyline",
            [],
            {"oversampling": True, "density": 20},
            [
                (10.0, 10.0),
                (12.0, 12.0),
                (14.0, 14.0),
                (16.0, 16.0),
                (18.0, 18.0),
                (20.0, 20.0),
                (22.0, 22.0),
                (24.0, 24.0),
                (26.0, 26.0),
                (28.0, 28.0),
                (30.0, 30.0),
            ],
            False,
        ),
        # Oversampling; very low density; won't fall below 3 vertices
        ("as_polyline", [], {"oversampling": True, "density": 1}, [(10, 10), (20, 20), (30, 30)], False),
    ),
)
def test_line_to_polyline(
    mocker,
    regionset_method,
    region,
    property_,
    method,
    region_type,
    func,
    args,
    kwargs,
    expected_vertices,
    expected_delete,
):
    mock_add_polyline = regionset_method("add_polyline", None)

    reg = region(region_type)

    property_(reg)("endpoints", [(10, 10), (30, 30)])
    property_(reg)("wcs_length", "0.5deg")
    property_(reg)("name", "something")
    property_(reg)("color", "green")
    # A region read from a file can have a style outside the ranges of set_line_style.
    property_(reg)("line_width", 12)
    property_(reg)("dash_length", 60)
    mock_delete = method(reg)("delete", None)

    polyline = region(region_type=RT.POLYLINE)
    mock_add_polyline.return_value = polyline
    mock_set_color = mocker.patch.object(polyline, "set_color")
    mock_call_action = mocker.patch.object(polyline, "call_action")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polyline.assert_called_with(expected_vertices, annotation=(region_type == RT.ANNLINE), name="something")
    mock_set_color.assert_called_with("green")
    mock_call_action.assert_has_calls([mocker.call("setLineWidth", 12), mocker.call("setDashLength", 60)])

    if expected_delete:
        mock_delete.assert_called()
    else:
        mock_delete.assert_not_called()


@pytest.mark.parametrize("region_type", {RT.ELLIPSE, RT.ANNELLIPSE})
@pytest.mark.parametrize(
    "func,args,kwargs,expected_num_vertices,expected_delete",
    (
        # Specific number of vertices
        ("as_polygon", [], {"num_vertices": 8}, 8, False),
        # Specific number of vertices + delete
        ("as_polygon", [], {"num_vertices": 8, "delete": True}, 8, True),
        # Default density of 10 vertices per degree; perimeter approx. 2 deg -> 20 vertices
        ("as_polygon", [], {}, 20, False),
        # Density of 20 vertices per degree -> 40 vertices
        ("as_polygon", [], {"density": 20}, 40, False),
        # Density of 5 vertices per degree -> would be 10, but minimum is 12
        ("as_polygon", [], {"density": 5}, 12, False),
    ),
)
def test_ellipse_to_polygon(
    mocker,
    regionset_method,
    region,
    property_,
    method,
    region_type,
    func,
    args,
    kwargs,
    expected_num_vertices,
    expected_delete,
):
    mock_add_polygon = regionset_method("add_polygon", None)

    reg = region(region_type)
    property_(reg)("center", (20, 30))
    property_(reg)("semi_axes", (20, 25))
    property_(reg)("wcs_semi_axes", ("0.2deg", "0.42deg"))
    property_(reg)("rotation", 45)
    property_(reg)("name", "something")
    property_(reg)("color", "green")
    # A region read from a file can have a style outside the ranges of set_line_style.
    property_(reg)("line_width", 12)
    property_(reg)("dash_length", 60)
    mock_delete = method(reg)("delete", None)

    polygon = region(region_type=RT.POLYGON)
    mock_add_polygon.return_value = polygon
    mock_set_color = mocker.patch.object(polygon, "set_color")
    mock_call_action = mocker.patch.object(polygon, "call_action")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polygon.assert_called_with(mocker.ANY, annotation=(region_type == RT.ANNELLIPSE), name="something")
    assert len(mock_add_polygon.call_args.args[0]) == expected_num_vertices
    mock_set_color.assert_called_with("green")
    mock_call_action.assert_has_calls([mocker.call("setLineWidth", 12), mocker.call("setDashLength", 60)])

    if expected_delete:
        mock_delete.assert_called()
    else:
        mock_delete.assert_not_called()


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE})
def test_center(region, get_value, region_type):
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 20, "y": 30})

    center = reg.center

    reg_get_value.assert_called_with("center")
    assert center == (20, 30)


@pytest.mark.parametrize("region_type", {RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE})
def test_center_poly(region, method, property_, region_type):
    reg = region(region_type)
    property_(reg)("vertices", [(10, 20), (20, 40), (30, 30)])

    center = reg.center

    assert center == (20, 30)


@pytest.mark.parametrize("region_type", {t for t in RT})
def test_wcs_center(region, property_, mock_to_world, region_type):
    reg = region(region_type)
    property_(reg)("center", (20, 30))

    wcs_center = reg.wcs_center

    mock_to_world.assert_called_with([(20, 30)])
    assert wcs_center == ("20deg", "30deg")


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POINT, RT.ANNPOINT})
def test_size(region, get_value, region_type):
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 20, "y": 30})

    size = reg.size

    reg_get_value.assert_called_with("size")
    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE, RT.ANNULUS, RT.ANNANNULUS}:
        assert size == (60, 40)  # The frontend size returned for an ellipse is the semi-axes, which we double and swap
    else:
        assert size == (20, 30)


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POINT, RT.ANNPOINT})
def test_wcs_size(region, get_value, property_, mock_to_angular, mocker, region_type):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    reg = region(region_type)

    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE, RT.ANNULUS, RT.ANNANNULUS}:
        # Bypasses wcsSize to call own (overridden) size and converts to angular units
        property_(reg)("size", (20, 30))
    else:
        reg_get_value = get_value(reg, {"x": "20", "y": "30"})

    size = reg.wcs_size

    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE, RT.ANNULUS, RT.ANNANNULUS}:
        mock_to_angular.assert_called_with([(20, 30)])
        assert size == ('2.0"', '3.0"')
    else:
        reg_get_value.assert_called_with("wcsSize")
        assert size == ('20"', '30"')


@pytest.mark.parametrize("region_type", [RT.RECTANGLE, RT.ELLIPSE, RT.LINE])
def test_wcs_size_needs_valid_wcs(region, get_value, mocker, region_type):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=False)
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 1, "y": 2})
    with pytest.raises(CartaValidationFailed, match="angular sizes cannot be used"):
        reg.wcs_size
    # An ellipse reads its size in pixels first, but no region converts it to angular units.
    assert mocker.call("wcsSize") not in reg_get_value.call_args_list


def test_control_points(region, get_value):
    reg = region()
    get_value(reg, [{"x": 1, "y": 2}, {"x": 3, "y": 4}, {"x": 5, "y": 6}])
    points = reg.control_points
    assert points == [(1, 2), (3, 4), (5, 6)]


@pytest.mark.parametrize(
    "method_name,value_name",
    [
        ("name", "name"),
        ("color", "color"),
    ],
)
def test_common_properties(region, get_value, method_name, value_name):
    reg = region()
    mock_value_getter = get_value(reg, "dummy")
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == "dummy"


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POINT, RT.ANNPOINT})
@pytest.mark.parametrize(
    "method_name,value_name",
    [
        ("line_width", "lineWidth"),
        ("dash_length", "dashLength"),
    ],
)
def test_line_style_properties(region, get_value, region_type, method_name, value_name):
    reg = region(region_type)
    mock_value_getter = get_value(reg, "dummy")
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == "dummy"


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE})
@pytest.mark.parametrize(
    "value,expected_value",
    [
        ((20, 30), Pt(20, 30)),
        (("20deg", "30deg"), Pt(20, 30)),
    ],
)
def test_set_center(region, mock_from_world, call_action, region_type, value, expected_value):
    reg = region(region_type)
    mock_call = call_action(reg)
    reg.set_center(value)
    mock_call.assert_called_with("setCenter", expected_value)


@pytest.mark.parametrize("region_type", {RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE})
@pytest.mark.parametrize(
    "value,expected_value",
    [
        ((15, 25), [(5, 15), (15, 35), (25, 25)]),
        (("15deg", "25deg"), [(5, 15), (15, 35), (25, 25)]),
    ],
)
def test_set_center_poly(region, mock_from_world, method, property_, region_type, value, expected_value):
    reg = region(region_type)

    property_(reg)("vertices", [(10, 10), (20, 30), (30, 20)])
    property_(reg)("center", (20, 20))
    mock_set_vertices = method(reg)("set_vertices", None)
    reg.set_center(value)

    mock_set_vertices.assert_called_with(expected_value)


@pytest.mark.parametrize("region_type", {t for t in RT})
@pytest.mark.parametrize(
    "value,expected_value",
    [
        ((20, 30), (40, 50)),
        (("20deg", "30deg"), (40, 50)),
    ],
)
def test_translate(region, mock_from_world, mock_from_angular, method, property_, region_type, value, expected_value):
    reg = region(region_type)
    property_(reg)("center", (20, 20))
    mock_set_center = method(reg)("set_center", None)

    reg.translate(value)

    mock_set_center.assert_called_with(expected_value)


@pytest.mark.parametrize(
    "region_type",
    {t for t in RT} - {RT.POINT, RT.ANNPOINT, RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE},
)
@pytest.mark.parametrize(
    "value,expected_value",
    [
        ((20, 30), Pt(20, 30)),
        ((-20, -30), Pt(20, 30)),
        (("20deg", "30deg"), Pt(20, 30)),
        (("-20deg", "-30deg"), Pt(20, 30)),
    ],
)
def test_set_size(region, mock_from_angular, call_action, region_type, value, expected_value):
    reg = region(region_type)
    mock_call = call_action(reg)
    reg.set_size(value)

    if region_type == RT.ANNCOMPASS:
        mock_call.assert_called_with("setLength", min(expected_value.x, expected_value.y))
    elif region_type in {RT.ELLIPSE, RT.ANNELLIPSE, RT.ANNULUS, RT.ANNANNULUS}:
        mock_call.assert_called_with("setSize", Pt(expected_value.y / 2, expected_value.x / 2))
    else:
        mock_call.assert_called_with("setSize", expected_value)


@pytest.mark.parametrize("region_type", {RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE})
@pytest.mark.parametrize(
    "value,expected_value",
    [
        ((20, 30), [(10.0, 5.0), (20.0, 35.0), (30.0, 20.0)]),
        ((-20, -30), [(10.0, 5.0), (20.0, 35.0), (30.0, 20.0)]),
        (("20deg", "30deg"), [(10.0, 5.0), (20.0, 35.0), (30.0, 20.0)]),
        (("-20deg", "-30deg"), [(10.0, 5.0), (20.0, 35.0), (30.0, 20.0)]),
    ],
)
def test_set_size_poly(region, mock_from_angular, method, property_, region_type, value, expected_value):
    reg = region(region_type)
    property_(reg)("vertices", [(10, 10), (20, 30), (30, 20)])
    property_(reg)("size", (20, 20))
    property_(reg)("center", (20, 20))
    mock_set_vertices = method(reg)("set_vertices", None)

    reg.set_size(value)

    mock_set_vertices.assert_called_with(expected_value)


@pytest.mark.parametrize("region_type", {t for t in RT} - {RT.POINT, RT.ANNPOINT})
def test_scale(region, method, property_, region_type):
    reg = region(region_type)
    property_(reg)("size", (20, 30))
    mock_set_size = method(reg)("set_size", None)

    reg.scale(2)

    mock_set_size.assert_called_with((40, 60))


@pytest.mark.parametrize("factor", [0, -2])
def test_scale_refuses_factors_which_are_not_positive(region, method, property_, factor):
    reg = region(RT.RECTANGLE)
    property_(reg)("size", (20, 30))
    mock_set_size = method(reg)("set_size", None)
    with pytest.raises(CartaValidationFailed):
        reg.scale(factor)
    mock_set_size.assert_not_called()


@pytest.mark.parametrize(
    "region_type,method_name,args,kwargs,settings",
    [
        (RT.RECTANGLE, "set_line_style", [2, 3], {}, {"lineWidth": 2, "dashLength": 3}),
        (RT.LINE, "set_line_style", [], {"dash_length": 0}, {"dashLength": 0}),
        (RT.ANNRULER, "set_line_style", [2], {}, {"lineWidth": 2}),
        (
            RT.ANNTEXT,
            "set_font",
            [AF.COURIER, 20, AFS.BOLD],
            {},
            {"font": "Courier", "fontSize": 20, "fontStyle": "Bold"},
        ),
        (RT.ANNCOMPASS, "set_font", [], {"font_size": 20}, {"fontSize": 20}),
        (RT.ANNVECTOR, "set_pointer_style", [2, 3], {}, {"pointerWidth": 2, "pointerLength": 3}),
        (RT.ANNCOMPASS, "set_pointer_style", [], {"pointer_length": 3}, {"pointerLength": 3}),
        (RT.ANNPOINT, "set_point_style", [PS.CIRCLE, 5], {}, {"pointShape": 2, "pointWidth": 5}),
        # CARTA chooses the width of a crosshair.
        (RT.ANNPOINT, "set_point_style", [PS.CROSSHAIR], {}, {"pointShape": 8}),
        (RT.ANNPOINT, "set_point_style", [], {"point_gap": 50, "line_width": 3}, {"pointGap": 50, "lineWidth": 3}),
        (RT.ANNCOMPASS, "set_labels", ["N", ""], {}, {"northLabel": "N", "eastLabel": ""}),
        (RT.ANNCOMPASS, "set_label_offsets", [(1, 2)], {}, {"northTextOffset": {"x": 1, "y": 2}}),
        (RT.ANNCOMPASS, "set_label_offsets", [], {"east_offset": (3, 4)}, {"eastTextOffset": {"x": 3, "y": 4}}),
        (
            RT.ANNCOMPASS,
            "set_arrowheads_visible",
            [True, False],
            {},
            {"hasNorthArrowhead": True, "hasEastArrowhead": False},
        ),
        (
            RT.ANNRULER,
            "set_auxiliary_lines_style",
            [False, 3],
            {},
            {"isAuxiliaryLineVisible": False, "auxiliaryLineDashLength": 3},
        ),
        (RT.ANNRULER, "set_text_offset", [1, 2], {}, {"textOffset": {"x": 1, "y": 2}}),
        (RT.ANNRULER, "set_text_offset", [], {"offset_y": 0}, {"textOffset": {"y": 0}}),
        # CARTA refuses the values which are not in the range of the style.
        (RT.RECTANGLE, "set_line_style", [50], {}, {"lineWidth": 50}),
    ],
)
def test_styles_are_sent_in_one_call(mocker, region, region_type, method_name, args, kwargs, settings):
    reg = region(region_type)
    call = mocker.patch.object(reg.session, "call_action")
    getattr(reg, method_name)(*args, **kwargs)
    call.assert_called_once_with("scripting.setRegionStyle", reg.region_set.image.image_id, reg.region_id, settings)


@pytest.mark.parametrize(
    "region_type,method_name,kwargs",
    [
        (RT.RECTANGLE, "set_line_style", {"line_width": "2"}),
        (RT.ANNTEXT, "set_font", {"font_size": float("nan")}),
        (RT.ANNTEXT, "set_font", {"font": "Arial"}),
        (RT.ANNCOMPASS, "set_label_offsets", {"north_offset": (1,)}),
        (RT.ANNCOMPASS, "set_arrowheads_visible", {"north": 1}),
    ],
)
def test_styles_of_the_wrong_type(mocker, region, region_type, method_name, kwargs):
    reg = region(region_type)
    call = mocker.patch.object(reg.session, "call_action")
    with pytest.raises(CartaValidationFailed):
        getattr(reg, method_name)(**kwargs)
    call.assert_not_called()


def test_set_control_point(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.set_control_point(3, (20, 30))
    mock_call.assert_called_with("setControlPoint", 3, Pt(20, 30))


def test_set_control_points(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.set_control_points([(20, 30), (40, 50)])
    mock_call.assert_called_with("setControlPoints", [Pt(20, 30), Pt(40, 50)])


def test_set_name(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.set_name("My region name")
    mock_call.assert_called_with("setName", "My region name")


def test_set_color(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.set_color("blue")
    mock_call.assert_called_with("setColor", "blue")


def test_lock(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.lock()
    mock_call.assert_called_with("setLocked", True)


def test_unlock(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.unlock()
    mock_call.assert_called_with("setLocked", False)


def test_center_view(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.center_view()
    mock_call.assert_called_with("focusCenter")


@pytest.mark.parametrize(
    "args,kwargs,expected_params",
    [
        (["/path/to/file"], {}, ["/path/to/file", CT.WORLD, FT.CRTF]),
        (["/path/to/file", CT.PIXEL, FT.DS9_REG], {}, ["/path/to/file", CT.PIXEL, FT.DS9_REG]),
        (["/path/to/file"], {"coordinate_type": CT.PIXEL}, ["/path/to/file", CT.PIXEL, FT.CRTF]),
        (["/path/to/file"], {"file_type": FT.DS9_REG}, ["/path/to/file", CT.WORLD, FT.DS9_REG]),
    ],
)
def test_export_to(region, regionset_method, args, kwargs, expected_params):
    reg = region()
    mock_export = regionset_method("export_to", None)

    reg.export_to(*args, **kwargs)

    mock_export.assert_called_with(*expected_params, [reg.region_id], overwrite=False)
    reg.export_to(*args, **kwargs, overwrite=True)
    mock_export.assert_called_with(*expected_params, [reg.region_id], overwrite=True)


def test_delete(region, regionset_call_action):
    reg = region()
    reg.delete()
    regionset_call_action.assert_called_with(
        "deleteRegion", Macro("", f"{reg.region_set._base_path}.regionMap[{reg.region_id}]")
    )


@pytest.mark.parametrize(
    "region_type",
    {
        RT.LINE,
        RT.ANNLINE,
        RT.RECTANGLE,
        RT.ANNRECTANGLE,
        RT.ELLIPSE,
        RT.ANNELLIPSE,
        RT.ANNULUS,
        RT.ANNANNULUS,
        RT.ANNTEXT,
        RT.ANNVECTOR,
        RT.ANNRULER,
    },
)
def test_rotation(region, get_value, region_type):
    reg = region(region_type)
    mock_rotation = get_value(reg, "dummy")
    value = reg.rotation
    mock_rotation.assert_called_with("rotation")
    assert value == "dummy"


@pytest.mark.parametrize(
    "region_type",
    {
        RT.LINE,
        RT.ANNLINE,
        RT.RECTANGLE,
        RT.ANNRECTANGLE,
        RT.ELLIPSE,
        RT.ANNELLIPSE,
        RT.ANNULUS,
        RT.ANNANNULUS,
        RT.ANNTEXT,
        RT.ANNVECTOR,
        RT.ANNRULER,
    },
)
def test_set_rotation(region, call_action, region_type):
    reg = region(region_type)
    mock_call = call_action(reg.session)
    reg.set_rotation(45)
    mock_call.assert_called_with("scripting.setRegionRotation", 0, 0, 45)


@pytest.mark.parametrize(
    "region_type",
    {
        RT.LINE,
        RT.ANNLINE,
        RT.RECTANGLE,
        RT.ANNRECTANGLE,
        RT.ELLIPSE,
        RT.ANNELLIPSE,
        RT.ANNULUS,
        RT.ANNANNULUS,
        RT.ANNTEXT,
        RT.ANNVECTOR,
        RT.ANNRULER,
    },
)
@pytest.mark.parametrize("rotation", [10, "10deg", with_units(lambda u: 10 * u.deg), "600arcmin"])
def test_rotate(region, call_action, property_, region_type, rotation):
    reg = region(region_type)
    property_(reg)("rotation", 45)
    mock_call_action = call_action(reg.session)

    reg.rotate(rotation)

    (action, _, _, angle) = mock_call_action.call_args.args
    assert action == "scripting.setRegionRotation"
    assert angle == pytest.approx(55)


@pytest.mark.parametrize("region_type", {RT.POLYLINE, RT.POLYGON, RT.ANNPOLYLINE, RT.ANNPOLYGON})
def test_rotate_poly(region, method, property_, region_type):
    reg = region(region_type)
    property_(reg)("vertices", [(10, 20), (20, 40), (30, 30)])
    property_(reg)("center", (20, 30))
    mock_set_vertices = method(reg)("set_vertices", None)

    reg.rotate(90)

    # Rotation is applied anti-clockwise.
    mock_set_vertices.assert_called_with([(30.0, 20.0), (10.0, 30.0), (20.0, 40.0)])


@pytest.mark.parametrize("region_type", {RT.POLYLINE, RT.POLYGON, RT.ANNPOLYLINE, RT.ANNPOLYGON})
def test_vertices(region, property_, region_type):
    reg = region(region_type)
    property_(reg)("control_points", [(10, 10), (20, 30), (30, 20)])
    vertices = reg.vertices
    assert vertices == [(10, 10), (20, 30), (30, 20)]


@pytest.mark.parametrize("region_type", {RT.POLYLINE, RT.POLYGON, RT.ANNPOLYLINE, RT.ANNPOLYGON})
def test_wcs_vertices(region, property_, mock_to_world, region_type):
    reg = region(region_type)
    property_(reg)("control_points", [(10, 10), (20, 30), (30, 20)])
    vertices = reg.wcs_vertices
    assert vertices == [("10deg", "10deg"), ("20deg", "30deg"), ("30deg", "20deg")]


@pytest.mark.parametrize("region_type", {RT.POLYLINE, RT.POLYGON, RT.ANNPOLYLINE, RT.ANNPOLYGON})
@pytest.mark.parametrize("vertex", [(30, 40), ("30deg", "40deg")])
def test_set_vertex(region, method, mock_from_world, region_type, vertex):
    reg = region(region_type)
    mock_set_control_point = method(reg)("set_control_point", None)
    reg.set_vertex(1, vertex)
    mock_set_control_point.assert_called_with(1, (30, 40))


@pytest.mark.parametrize("region_type", {RT.POLYLINE, RT.POLYGON, RT.ANNPOLYLINE, RT.ANNPOLYGON})
@pytest.mark.parametrize(
    "vertices",
    [
        [(10, 10), (20, 30), (30, 20)],
        [("10deg", "10deg"), ("20deg", "30deg"), ("30deg", "20deg")],
    ],
)
def test_set_vertices(region, method, mock_from_world, region_type, vertices):
    reg = region(region_type)
    mock_set_control_points = method(reg)("set_control_points", None)
    reg.set_vertices(vertices)
    mock_set_control_points.assert_called_with([(10, 10), (20, 30), (30, 20)])


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
def test_endpoints(region, property_, region_type):
    reg = region(region_type)
    property_(reg)("control_points", [(10, 10), (20, 30)])
    endpoints = reg.endpoints
    assert endpoints == [(10, 10), (20, 30)]


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
def test_wcs_endpoints(region, property_, mock_to_world, region_type):
    reg = region(region_type)
    property_(reg)("control_points", [(10, 10), (20, 30)])
    endpoints = reg.wcs_endpoints
    assert endpoints == [("10deg", "10deg"), ("20deg", "30deg")]


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
def test_length(region, property_, region_type):
    reg = region(region_type)
    property_(reg)("size", (30, 40))
    length = reg.length
    assert length == 50


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
def test_wcs_length(region, property_, region_type):
    reg = region(region_type)
    property_(reg)("wcs_size", ('30"', '40"'))
    length = reg.wcs_length
    assert length == '50"'


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([(10, 10), (20, 30)], {}, [(0, (10, 10)), (1, (20, 30))]),
        ([("10deg", "10deg"), ("20deg", "30deg")], {}, [(0, (10, 10)), (1, (20, 30))]),
        ([(10, 10), ("20deg", "30deg")], {}, [(0, (10, 10)), (1, (20, 30))]),
        ([], {"start": (10, 10)}, [(0, (10, 10))]),
        ([], {"end": (20, 30)}, [(1, (20, 30))]),
    ],
)
def test_set_endpoints(mocker, region, method, mock_from_world, region_type, args, kwargs, expected_calls):
    reg = region(region_type)
    mock_set_control_point = method(reg)("set_control_point", None)
    reg.set_endpoints(*args, **kwargs)
    mock_set_control_point.assert_has_calls([mocker.call(*c) for c in expected_calls])


@pytest.mark.parametrize("region_type", {RT.LINE, RT.ANNLINE, RT.ANNVECTOR, RT.ANNRULER})
@pytest.mark.parametrize(
    "length", [math.sqrt(800), f'{math.sqrt(800)}"', with_units(lambda u: math.sqrt(800) * u.arcsec)]
)
def test_set_length(mocker, region, property_, region_type, length):
    reg = region(region_type)

    property_(reg)("length", 100)
    property_(reg)("wcs_length", '100"')
    property_(reg)("rotation", 45)
    mock_region_set_size = mocker.patch.object(HasSizeMixin, "set_size")

    reg.set_length(length)

    mock_region_set_size.assert_called()
    ((s1, s2),) = mock_region_set_size.call_args.args
    assert math.isclose(s1, 20)
    assert math.isclose(s2, -20)


def test_set_length_with_a_numpy_number(mocker, region, property_):
    np = pytest.importorskip("numpy")
    reg = region(RT.LINE)
    property_(reg)("length", 100)
    property_(reg)("rotation", 45)
    mock_region_set_size = mocker.patch.object(HasSizeMixin, "set_size")
    reg.set_length(np.float32(math.sqrt(800)))
    ((s1, s2),) = mock_region_set_size.call_args.args
    assert (s1, s2) == pytest.approx((20, -20))


def test_is_number_pair():
    assert _is_number_pair((1, 2.5))
    assert not _is_number_pair((True, 1))
    assert not _is_number_pair(("1", "2"))
    assert not _is_number_pair(1)


def test_is_number_pair_with_numpy_numbers():
    np = pytest.importorskip("numpy")
    assert _is_number_pair((np.int64(1), np.float32(2)))


@pytest.mark.parametrize("region_type", {RT.ANNTEXT, RT.ANNCOMPASS, RT.ANNRULER})
@pytest.mark.parametrize(
    "method_name,value_name,mocked_value,expected_value",
    [
        ("font_size", "fontSize", 20, 20),
        ("font_style", "fontStyle", "Bold", AFS.BOLD),
        ("font", "font", "Courier", AF.COURIER),
    ],
)
def test_font_properties(region, get_value, region_type, method_name, value_name, mocked_value, expected_value):
    reg = region(region_type)
    mock_value_getter = get_value(reg, mocked_value)
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == expected_value


@pytest.mark.parametrize("region_type", {RT.ANNVECTOR, RT.ANNCOMPASS})
@pytest.mark.parametrize(
    "method_name,value_name",
    [
        ("pointer_width", "pointerWidth"),
        ("pointer_length", "pointerLength"),
    ],
)
def test_pointer_properties(region, get_value, region_type, method_name, value_name):
    reg = region(region_type)
    mock_value_getter = get_value(reg, "dummy")
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == "dummy"


@pytest.mark.parametrize("region_type", {RT.RECTANGLE, RT.ANNRECTANGLE})
def test_corners(region, property_, region_type):
    reg = region(region_type)
    property_(reg)("center", (100, 200))
    property_(reg)("size", (30, 40))

    bottom_left, top_right = reg.corners

    assert bottom_left == (85, 180)
    assert top_right == (115, 220)


@pytest.mark.parametrize("region_type", {RT.RECTANGLE, RT.ANNRECTANGLE})
def test_wcs_corners(region, property_, mock_to_world, region_type):
    reg = region(region_type)
    property_(reg)("corners", [(85, 180), (115, 220)])

    bottom_left, top_right = reg.wcs_corners

    assert bottom_left == ("85deg", "180deg")
    assert top_right == ("115deg", "220deg")


@pytest.mark.parametrize("region_type", {RT.RECTANGLE, RT.ANNRECTANGLE})
@pytest.mark.parametrize(
    "args,kwargs,expected_args",
    [
        ([(75, 170), (135, 240)], {}, [(105.0, 205.0), (60, 70)]),
        ([(75, 170)], {}, [(95.0, 195.0), (40, 50)]),
        ([], {"top_right": (135, 240)}, [(110.0, 210.0), (50, 60)]),
    ],
)
def test_set_corners(region, method, property_, mock_from_world, region_type, args, kwargs, expected_args):
    reg = region(region_type)
    property_(reg)("corners", [(85, 180), (115, 220)])
    mock_set_control_points = method(reg)("set_control_points", None)

    reg.set_corners(*args, **kwargs)

    if expected_args is None:
        mock_set_control_points.assert_not_called()
    else:
        mock_set_control_points.assert_called_with(expected_args)


@pytest.mark.parametrize("region_type", {RT.ELLIPSE, RT.ANNELLIPSE})
def test_semi_axes(mocker, region, region_type):
    reg = region(region_type)
    mocker.patch("carta.region.HasSizeMixin.size", new_callable=mocker.PropertyMock, return_value=(20, 30))

    semi_axes = reg.semi_axes

    assert semi_axes == (20, 30)


@pytest.mark.parametrize("region_type", {RT.ELLIPSE, RT.ANNELLIPSE})
def test_wcs_semi_axes(mocker, region, region_type):
    reg = region(region_type)
    mocker.patch(
        "carta.region.HasSizeMixin.wcs_size", new_callable=mocker.PropertyMock, return_value=("20deg", "30deg")
    )

    semi_axes = reg.wcs_semi_axes

    assert semi_axes == ("20deg", "30deg")


@pytest.mark.parametrize("region_type", {RT.ELLIPSE, RT.ANNELLIPSE})
@pytest.mark.parametrize("semi_axes", [(20, 30), ("20deg", "30deg")])
def test_set_semi_axes(mocker, region, mock_from_angular, region_type, semi_axes):
    reg = region(region_type)
    mock_region_set_size = mocker.patch.object(HasSizeMixin, "set_size")

    reg.set_semi_axes(semi_axes)

    mock_region_set_size.assert_called_with((20, 30))


def test_semi_axes_of_pixels_that_are_not_square(image, mocker, session_call_action):
    # The first semi-axis is north-south, so the height of a pixel converts it. A pixel is 1" wide and 2" high here.
    mocker.patch.object(
        image, "from_angular_size_points", lambda points: [(_number(x), _number(y) / 2) for x, y in points]
    )
    mocker.patch.object(image.regions, "_from_world_coordinates", lambda points: points)
    add_region = mocker.patch.object(image.regions, "add_region")
    image.regions.add_ellipse((10, 10), ("8deg", "3deg"))
    assert add_region.call_args.args[1] == [(10, 10), (4, 3)]
    image.regions.add_annulus((10, 10), ("8deg", "4deg"), ("4deg", "2deg"))
    assert add_region.call_args.args[1] == [(10, 10), (4, 4), (2, 2)]


@pytest.mark.parametrize(
    "method_name,value_name,mocked_value,expected_value",
    [
        ("point_shape", "pointShape", 2, PS.CIRCLE),
        ("point_width", "pointWidth", 5, 5),
        ("point_gap", "pointGap", 33, 33),
        ("line_width", "lineWidth", 2, 2),
    ],
)
def test_point_properties(region, get_value, method_name, value_name, mocked_value, expected_value):
    reg = region(RT.ANNPOINT)
    mock_value_getter = get_value(reg, mocked_value)
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == expected_value


@pytest.mark.parametrize(
    "method_name,value_name,mocked_value,expected_value",
    [
        ("text", "text", "my text", "my text"),
        ("position", "position", 3, TP.LOWER_LEFT),
    ],
)
def test_text_properties(region, get_value, method_name, value_name, mocked_value, expected_value):
    reg = region(RT.ANNTEXT)
    mock_value_getter = get_value(reg, mocked_value)
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == expected_value


def test_set_text(region, call_action):
    reg = region(RT.ANNTEXT)
    mock_action_caller = call_action(reg)
    reg.set_text("my text")
    mock_action_caller.assert_called_with("setText", "my text")


def test_set_position(region, call_action):
    reg = region(RT.ANNTEXT)
    mock_action_caller = call_action(reg)
    reg.set_position(TP.LOWER_LEFT)
    mock_action_caller.assert_called_with("setPosition", TP.LOWER_LEFT)


@pytest.mark.parametrize(
    "method_name,value_names,mocked_values,expected_value",
    [
        ("labels", ["northLabel", "eastLabel"], ["N", "E"], ("N", "E")),
        ("point_length", ["length"], [100], 100),
        (
            "label_offsets",
            ["northTextOffset", "eastTextOffset"],
            [{"x": 1, "y": 2}, {"x": 3, "y": 4}],
            ((1, 2), (3, 4)),
        ),
        ("arrowheads_visible", ["hasNorthArrowhead", "hasEastArrowhead"], [True, False], (True, False)),
    ],
)
def test_compass_properties(region, mocker, method_name, value_names, mocked_values, expected_value):
    reg = region(RT.ANNCOMPASS)
    mock_value_getter = mocker.patch.object(reg, "get_value", side_effect=mocked_values)
    value = getattr(reg, method_name)
    mock_value_getter.assert_has_calls([mocker.call(name) for name in value_names])
    assert value == expected_value


@pytest.mark.parametrize(
    "args,kwargs,expected_calls,error_contains",
    [
        ([100], {}, [("setLength", 100)], None),
        (with_numpy(lambda np: [np.int64(100)]), {}, [("setLength", 100)], None),
        (['100"', SA.X], {}, [("setLength", 100)], None),
        (['100"'], {"spatial_axis": SA.X}, [("setLength", 100)], None),
        (with_units(lambda u: [100 * u.arcsec, SA.X]), {}, [("setLength", 100)], None),
        (['100"'], {}, [], "Please specify a spatial axis"),
    ],
)
def test_set_point_length(mocker, region, call_action, image_method, args, kwargs, expected_calls, error_contains):
    reg = region(RT.ANNCOMPASS)
    mock_action_caller = call_action(reg)
    image_method("from_angular_size", [100])

    if error_contains is None:
        reg.set_point_length(*args, **kwargs)
        mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])
    else:
        with pytest.raises(CartaValidationFailed) as e:
            reg.set_point_length(*args, **kwargs)
        assert error_contains in str(e.value)


@pytest.mark.parametrize(
    "method_name,value_name,mocked_value,expected_value",
    [
        ("auxiliary_lines_visible", "isAuxiliaryLineVisible", True, True),
        ("auxiliary_lines_dash_length", "auxiliaryLineDashLength", 5, 5),
        ("text_offset", "textOffset", {"x": 1, "y": 2}, (1, 2)),
    ],
)
def test_ruler_properties(region, get_value, method_name, value_name, mocked_value, expected_value):
    reg = region(RT.ANNRULER)
    mock_value_getter = get_value(reg, mocked_value)
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == expected_value


@pytest.mark.parametrize(
    "angle,expected", [(30, 30), ("30deg", 30), (with_units(lambda u: math.pi / 6 * u.rad), 30), ('1800"', 0.5)]
)
def test_set_rotation_units(region, call_action, angle, expected):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg.session)
    reg.set_rotation(angle)
    (action, _, _, value) = mock_call_action.call_args.args
    assert action == "scripting.setRegionRotation"
    assert value == pytest.approx(expected)


@pytest.mark.parametrize("angle", ["30", "30px", with_units(lambda u: 30 * u.Jy)])
def test_set_rotation_rejects_values_without_an_angle_unit(region, call_action, angle):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg.session)
    with pytest.raises(CartaValidationFailed):
        reg.set_rotation(angle)
    mock_call_action.assert_not_called()


def test_set_rotation_in_strict_mode(region, call_action, strict_mode):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg.session)
    with pytest.raises(CartaValidationFailed, match="Strict units are enabled"):
        reg.set_rotation(30)
    reg.set_rotation("30deg")
    reg.set_rotation(0)
    assert [c.args[-1] for c in mock_call_action.call_args_list] == [30.0, 0.0]


def test_add_region_converts_rotation(mocker, image):
    mock_new = mocker.patch.object(Region, "_new")
    image.regions.add_region(RT.RECTANGLE, [(10, 10), (100, 100)], "90deg", "name")
    mock_new.assert_called_with(image.regions, RT.RECTANGLE, [(10, 10), (100, 100)], 90.0, "name")


@pytest.mark.parametrize(
    "points,error",
    [
        ([("100deg", "95deg")], "outside the permitted latitude range"),
        ([(WorldValue(1, SA.X, CS.ICRS), WorldValue(2, SA.Y, CS.ICRS))], "is in the ICRS system"),
    ],
)
def test_from_world_coordinates_raises_conversion_errors(mocker, image, points, error):
    mocker.patch.object(image, "_world_settings", return_value=(NF.DEGREES, NF.DEGREES, CS.GALACTIC))
    with pytest.raises(CartaValidationFailed, match=error):
        image.regions._from_world_coordinates(points)


def test_regions_of_a_matched_image_are_in_the_pixels_of_its_reference(matched_image, session, mocker):
    converted = []

    def convert(result):
        def func(self, points, *args):
            converted.append(self.image_id)
            return result

        return func

    mocker.patch.object(Image, "from_world_coordinate_points", convert([(5, 6)]))
    mocker.patch.object(Image, "from_angular_size_points", convert([(2, 3)]))
    mocker.patch.object(Image, "to_world_coordinate_points", convert(["center"]))
    mocker.patch.object(Image, "to_angular_size_points", convert([(1, 1)]))
    regions = matched_image.regions
    assert regions.owner.image_id == 7 and Image(session, 7).regions.owner.image_id == 7
    assert regions._from_world_coordinates([("1deg", "2deg")]) == [(5, 6)]
    assert regions._from_angular_sizes([("1arcsec", "2arcsec")]) == [(2, 3)]
    ellipse = Region.region_class(RT.ELLIPSE)(regions, 1)
    mocker.patch.object(type(ellipse), "center", new_callable=mocker.PropertyMock, return_value=(5, 6))
    mocker.patch.object(type(ellipse), "size", new_callable=mocker.PropertyMock, return_value=(5, 6))
    assert ellipse.wcs_center == "center"
    assert ellipse.wcs_size == ('1"', '1"')
    assert converted == [7, 7, 7, 7]


def test_from_world_coordinates_returns_pixels_unchanged(image, mocker):
    convert = mocker.patch.object(image, "from_world_coordinate_points")
    assert image.regions._from_world_coordinates([(1, 2), (3.5, 4)]) == [(1, 2), (3.5, 4)]
    convert.assert_not_called()


def test_from_angular_sizes_returns_pixels_unchanged(image, mocker):
    convert = mocker.patch.object(image, "from_angular_size_points")
    assert image.regions._from_angular_sizes([(1, 2)]) == [(1, 2)]
    convert.assert_not_called()


def test_point_set_center_reports_a_latitude_out_of_range(region, call_action, mocker, image):
    mocker.patch.object(image, "_world_settings", return_value=(NF.DEGREES, NF.DEGREES, CS.ICRS))
    reg = region(RT.POINT)
    mock_call_action = call_action(reg)
    with pytest.raises(CartaValidationFailed, match="latitude"):
        reg.set_center(("100deg", "95deg"))
    mock_call_action.assert_not_called()


def test_add_ellipse_from_corners_accepts_sexagesimal_top_right(image, mocker):
    from_world = mocker.patch.object(
        image.regions,
        "_from_world_coordinates",
        side_effect=lambda points: [(0, 0)] if points[0][0] == 0 else [(20, 10)],
    )
    add_ellipse = mocker.patch.object(image.regions, "add_ellipse_from_size")
    image.regions.add_ellipse_from_corners((0, 0), ("12h30m00s", "-30d00m00s"))
    from_world.assert_called_with([("12h30m00s", "-30d00m00s")])
    add_ellipse.assert_called_with((10, 5), (20, 10), 0, False, "")


class FakeMatching:
    """A session in which the image 3 is matched to the image 7, and to the image 8 after a number of conversions."""

    def __init__(self, mocker, session, changes):
        self.owner, self.changes, self.sent = 7, list(changes), []
        key = "spatialReference.frameInfo.fileId"

        def get_value(path, return_path=None):
            return {key: self.owner if path == "frameMap[3]" else None}

        mocker.patch.object(session, "get_value", side_effect=get_value)
        mocker.patch.object(session, "call_action", side_effect=self.call)
        fake = self

        def convert(image, points, *args):
            owner = image.image_id
            if fake.changes:
                fake.owner = fake.changes.pop(0)
            return [(owner * 10, owner * 10) for _ in points]

        mocker.patch.object(Image, "from_world_coordinate_points", convert)
        mocker.patch.object(Image, "from_angular_size_points", convert)
        mocker.patch.object(Image, "to_world_coordinate_points", convert)

    def call(self, path, *args, **kwargs):
        expected = args[4] if path == "scripting.setAnnulusAxes" else args[1]
        self.sent.append((path, *args))
        if args[-1] in (7, 8):
            args = args[:-1]
        points = args[-1] if isinstance(args[-1], list) else args[-2:]
        self.numbers = json.dumps(points, default=lambda point: [point.x, point.y])
        if expected != self.owner:
            raise CartaActionFailed("matched", reason="region_owner_changed")
        return 12


def test_a_region_is_converted_again_when_the_image_was_matched_to_another(matched_image, session, mocker):
    fake = FakeMatching(mocker, session, [8])
    region = matched_image.regions.add_point(("1deg", "2deg"))
    assert region.region_id == 12
    assert [(path, owner) for path, _, owner, *_ in fake.sent] == [
        ("scripting.addRegion", 7),
        ("scripting.addRegion", 8),
    ]
    assert fake.sent[1][4] == [Pt(80, 80)]


@pytest.mark.parametrize(
    "region_type,change",
    [
        (RT.RECTANGLE, lambda region: region.set_center(("1deg", "2deg"))),
        (RT.RECTANGLE, lambda region: region.set_size(("1arcsec", "2arcsec"))),
        (RT.ELLIPSE, lambda region: region.set_semi_axes(("1arcsec", "2arcsec"))),
        (RT.LINE, lambda region: region.set_endpoints(end=("1deg", "2deg"))),
        (RT.POLYGON, lambda region: region.set_vertex(1, ("1deg", "2deg"))),
        (RT.POLYGON, lambda region: region.set_vertices([("1deg", "2deg")] * 3)),
        (RT.ANNCOMPASS, lambda region: region.set_size(("1arcsec", "2arcsec"))),
        (RT.ANNULUS, lambda region: region.set_axes(("2arcsec", "2arcsec"), ("1arcsec", "1arcsec"))),
    ],
)
def test_a_change_is_converted_again_when_the_image_was_matched_to_another(
    matched_image, session, mocker, region_type, change
):
    fake = FakeMatching(mocker, session, [8, 8])
    region = Region.region_class(region_type)(matched_image.regions, 1)
    change(region)
    assert len(fake.sent) == 2 and "80" in fake.numbers and "70" not in fake.numbers


def test_a_change_is_not_tried_for_ever(matched_image, session, mocker):
    fake = FakeMatching(mocker, session, [8, 7])
    with pytest.raises(CartaActionFailed):
        matched_image.regions.add_point(("1deg", "2deg"))
    assert len(fake.sent) == 2


def test_a_place_is_read_again_when_the_image_was_matched_to_another(matched_image, session, mocker):
    FakeMatching(mocker, session, [8])
    region = Region.region_class(RT.RECTANGLE)(matched_image.regions, 1)
    mocker.patch.object(type(region), "center", new_callable=mocker.PropertyMock, return_value=(5, 6))
    assert region.wcs_center == (80, 80)
