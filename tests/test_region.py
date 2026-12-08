import pytest
import math

from carta.region import Region, AnnulusRegion, HasSizeMixin, _is_number_pair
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
    mock_from_list = mocker.patch.object(Region, "from_list")
    image.regions.list(ignore_cursor)
    regionset_get_value.assert_called_with("regionList")
    mock_from_list.assert_called_with(image.regions, expected_items)


def test_regionset_get(mocker, image, regionset_get_value):
    regionset_get_value.side_effect = [RT.RECTANGLE]
    mock_existing = mocker.patch.object(Region, "existing")
    image.regions.get(1)
    regionset_get_value.assert_called_with("regionMap[1]", return_path="regionType")
    mock_existing.assert_called_with(RT.RECTANGLE, image.regions, 1)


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
@pytest.mark.parametrize("region_ids,expected_region_ids", [(None, [2, 3, 4]), ([2, 3], [2, 3]), ([4], [4])])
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
    regionset_get_value.side_effect = [[1, 2, 3, 4]]
    image.regions.export_to("output_region_file", coordinate_type, file_type, region_ids)
    session_call_action.assert_called_with(
        "exportRegions",
        "/path/to/directory/",
        "output_region_file",
        coordinate_type,
        file_type,
        expected_region_ids,
        image._frame,
    )
    if region_ids is None:
        regionset_get_value.assert_called_once_with("regionList", return_path="id")
    else:
        regionset_get_value.assert_not_called()


def test_regionset_add_region(mocker, image):
    mock_new = mocker.patch.object(Region, "new")
    image.regions.add_region(RT.RECTANGLE, [(10, 10), (100, 100)], 90, "name")
    mock_new.assert_called_with(image.regions, RT.RECTANGLE, [(10, 10), (100, 100)], 90, "name")


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
def test_regionset_add_region_annulus(mocker, image, region_type):
    mock_new = mocker.patch.object(Region, "new")
    image.regions.add_region(region_type, [(10, 10), (20, 30), (10, 15)], 45, "name")
    mock_new.assert_called_with(image.regions, region_type, [(10, 10), (20, 30), (10, 15)], 45, "name")


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize(
    "points,message",
    [
        ([(10, 10), (20, 30)], "three points"),
        ([(10, 10), (20, 30), (10, 15), (5, 5)], "three points"),
        ([(10, 10), (0, 30), (0, 15)], "greater than zero"),
        ([(10, 10), (20, 30), (-10, -15)], "greater than zero"),
        ([(10, 10), (20, 30), (20, 30)], "smaller than"),
        ([(10, 10), (20, 30), (40, 60)], "smaller than"),
        ([(10, 10), (20, 30), (10, 10)], "same ratio"),
        ([(10, 10), (1000, 1000), (999.5, 999.5)], "0.999"),
    ],
)
def test_regionset_add_region_annulus_rejects_bad_axes(mocker, image, region_type, points, message):
    mock_new = mocker.patch.object(Region, "new")
    with pytest.raises(CartaValidationFailed, match=message):
        image.regions.add_region(region_type, points)
    mock_new.assert_not_called()


@pytest.mark.parametrize(
    "region_type,is_annotation,label",
    [
        (RT.ELLIPSE, False, "Ellipse"),
        (RT.ANNELLIPSE, True, "Ellipse - Ann"),
        (RT.ANNULUS, False, "Annulus"),
        (RT.ANNANNULUS, True, "Annulus - Ann"),
    ],
)
def test_region_type_annotation_and_label(region_type, is_annotation, label):
    assert region_type.is_annotation == is_annotation
    assert region_type.label == label


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
def test_region_class_annulus(region_type):
    assert Region.region_class(region_type) is AnnulusRegion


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
            [(10, 10), (20, 30), (10, 15)],
            {},
            [RT.ANNULUS, [(10, 10), (20, 30), (10, 15)], 0, ""],
            {},
        ),
        (
            "add_annulus",
            [("10deg", "10deg"), (-20, -30), (10, -15)],
            {},
            [RT.ANNULUS, [(10, 10), (20, 30), (10, 15)], 0, ""],
            {},
        ),
        (
            "add_annulus",
            [(10, 10), (20, 30), (10, 15)],
            {"annotation": True, "rotation": 45, "name": "my region"},
            [RT.ANNANNULUS, [(10, 10), (20, 30), (10, 15)], 45, "my region"],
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

    getattr(image.regions, func)(*args, **kwargs)

    mock_add_region.assert_called_with(*expected_args, **expected_kwargs)

    if func == "add_text":
        mock_set_text.assert_called_with(args[2])


def test_regionset_clear(mocker, image, regionset_method, method, region):
    regionlist = [region(), region(), region()]
    mock_deletes = [method(r)("delete", None) for r in regionlist]
    regionset_method("list", [regionlist])

    image.regions.clear()

    for m in mock_deletes:
        m.assert_called_with()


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
        # Corners only + alias that deletes
        ("to_polygon", [], {}, [(45.0, 10.0), (-5.0, 10.0), (-5.0, 50.0), (45.0, 50.0)], True),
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
    property_(reg)("line_width", 1)
    property_(reg)("dash_length", 2)
    mock_delete = method(reg)("delete", None)

    polygon = region(region_type=RT.POLYGON)
    mock_add_polygon.return_value = polygon
    mock_set_color = mocker.patch.object(polygon, "set_color")
    mock_set_line_style = mocker.patch.object(polygon, "set_line_style")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polygon.assert_called_with(
        expected_vertices, annotation=(region_type == RT.ANNRECTANGLE), name="something"
    )
    mock_set_color.assert_called_with("green")
    mock_set_line_style.assert_called_with(1, 2)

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
        # Endpoints and midpoint only + alias that deletes
        ("to_polyline", [], {}, [(10, 10), (20, 20), (30, 30)], True),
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
    property_(reg)("line_width", 1)
    property_(reg)("dash_length", 2)
    mock_delete = method(reg)("delete", None)

    polyline = region(region_type=RT.POLYLINE)
    mock_add_polyline.return_value = polyline
    mock_set_color = mocker.patch.object(polyline, "set_color")
    mock_set_line_style = mocker.patch.object(polyline, "set_line_style")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polyline.assert_called_with(expected_vertices, annotation=(region_type == RT.ANNLINE), name="something")
    mock_set_color.assert_called_with("green")
    mock_set_line_style.assert_called_with(1, 2)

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
        # Specific number of vertices + alias that deletes
        ("to_polygon", [], {"num_vertices": 8}, 8, True),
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
    property_(reg)("line_width", 1)
    property_(reg)("dash_length", 2)
    mock_delete = method(reg)("delete", None)

    polygon = region(region_type=RT.POLYGON)
    mock_add_polygon.return_value = polygon
    mock_set_color = mocker.patch.object(polygon, "set_color")
    mock_set_line_style = mocker.patch.object(polygon, "set_line_style")

    getattr(reg, func)(*args, **kwargs)

    mock_add_polygon.assert_called_with(mocker.ANY, annotation=(region_type == RT.ANNELLIPSE), name="something")
    assert len(mock_add_polygon.call_args.args[0]) == expected_num_vertices
    mock_set_color.assert_called_with("green")
    mock_set_line_style.assert_called_with(1, 2)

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


@pytest.mark.parametrize("region_type", set(RT) - {RT.POINT, RT.ANNPOINT})
def test_size(region, get_value, region_type):
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 20, "y": 30})

    size = reg.size

    reg_get_value.assert_called_with("size")
    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE, RT.ANNULUS, RT.ANNANNULUS}:
        # The frontend size returned for an ellipse or an annulus is the semi-axes, which we double and swap
        assert size == (60, 40)
    else:
        assert size == (20, 30)


@pytest.mark.parametrize("region_type", set(RT) - {RT.POINT, RT.ANNPOINT})
def test_wcs_size(region, get_value, property_, mock_to_angular, mocker, region_type):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    reg = region(region_type)

    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE}:
        # Bypasses wcsSize to call own (overridden) size and converts to angular units
        property_(reg)("size", (20, 30))
    elif region_type in {RT.ANNULUS, RT.ANNANNULUS}:
        # The frontend gives the semi-axes in arcseconds, which we double and swap
        reg_get_value = get_value(reg, {"x": 20, "y": 30})
    else:
        reg_get_value = get_value(reg, {"x": "20", "y": "30"})

    size = reg.wcs_size

    if region_type in {RT.ELLIPSE, RT.ANNELLIPSE}:
        mock_to_angular.assert_called_with([(20, 30)])
        assert size == ('2.0"', '3.0"')
    elif region_type in {RT.ANNULUS, RT.ANNANNULUS}:
        reg_get_value.assert_called_with("wcsSize")
        assert size == ('60"', '40"')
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


@pytest.mark.parametrize("region_type", set(RT) - {RT.POINT, RT.ANNPOINT})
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
    set(RT)
    - {RT.POINT, RT.ANNPOINT, RT.POLYGON, RT.POLYLINE, RT.ANNPOLYGON, RT.ANNPOLYLINE, RT.ANNULUS, RT.ANNANNULUS},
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
    elif region_type in {RT.ELLIPSE, RT.ANNELLIPSE}:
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


@pytest.mark.parametrize("region_type", set(RT) - {RT.POINT, RT.ANNPOINT})
def test_scale(region, method, property_, region_type):
    reg = region(region_type)
    property_(reg)("size", (20, 30))
    mock_set_size = method(reg)("set_size", None)

    reg.scale(2)

    mock_set_size.assert_called_with((40, 60))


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


@pytest.mark.parametrize("region_type", set(RT) - {RT.POINT, RT.ANNPOINT})
@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([2, 3], {}, [("setLineWidth", 2), ("setDashLength", 3)]),
        ([2], {"dash_length": 3}, [("setLineWidth", 2), ("setDashLength", 3)]),
        ([], {"line_width": 2}, [("setLineWidth", 2)]),
    ],
)
def test_set_line_style(mocker, region, call_action, region_type, args, kwargs, expected_calls):
    reg = region(region_type)
    mock_call = call_action(reg)
    reg.set_line_style(*args, **kwargs)
    mock_call.assert_has_calls([mocker.call(*c) for c in expected_calls])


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


def test_focus(region, call_action):
    reg = region()
    mock_call = call_action(reg)
    reg.focus()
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

    mock_export.assert_called_with(*expected_params, [reg.region_id])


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
        RT.ANNTEXT,
        RT.ANNVECTOR,
        RT.ANNRULER,
    },
)
def test_set_rotation(region, call_action, region_type):
    reg = region(region_type)
    mock_call = call_action(reg)
    reg.set_rotation(45)
    mock_call.assert_called_with("setRotation", 45)


@pytest.mark.parametrize(
    "region_type",
    {
        RT.LINE,
        RT.ANNLINE,
        RT.RECTANGLE,
        RT.ANNRECTANGLE,
        RT.ELLIPSE,
        RT.ANNELLIPSE,
        RT.ANNTEXT,
        RT.ANNVECTOR,
        RT.ANNRULER,
    },
)
@pytest.mark.parametrize("rotation", [10, "10deg", with_units(lambda u: 10 * u.deg), "600arcmin"])
def test_rotate(region, call_action, property_, region_type, rotation):
    reg = region(region_type)
    property_(reg)("rotation", 45)
    mock_call_action = call_action(reg)

    reg.rotate(rotation)

    (action, angle) = mock_call_action.call_args.args
    assert action == "setRotation"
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


@pytest.mark.parametrize("region_type", {RT.ANNTEXT, RT.ANNCOMPASS, RT.ANNRULER})
@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([AF.COURIER, 20, AFS.BOLD], {}, [("setFont", AF.COURIER), ("setFontSize", 20), ("setFontStyle", AFS.BOLD)]),
        (
            [],
            {"font": AF.COURIER, "font_size": 20, "font_style": AFS.BOLD},
            [("setFont", AF.COURIER), ("setFontSize", 20), ("setFontStyle", AFS.BOLD)],
        ),
        ([AF.COURIER], {"font_style": AFS.BOLD}, [("setFont", AF.COURIER), ("setFontStyle", AFS.BOLD)]),
        ([], {"font_size": 20}, [("setFontSize", 20)]),
    ],
)
def test_set_font(mocker, region, call_action, region_type, args, kwargs, expected_calls):
    reg = region(region_type)
    mock_action_caller = call_action(reg)
    reg.set_font(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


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


@pytest.mark.parametrize("region_type", {RT.ANNVECTOR, RT.ANNCOMPASS})
@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([2, 20], {}, [("setPointerWidth", 2), ("setPointerLength", 20)]),
        ([], {"pointer_length": 20}, [("setPointerLength", 20)]),
    ],
)
def test_set_pointer_style(mocker, region, call_action, region_type, args, kwargs, expected_calls):
    reg = region(region_type)
    mock_action_caller = call_action(reg)
    reg.set_pointer_style(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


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


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize("method_name,value_name", [("semi_axes", "size"), ("inner_semi_axes", "innerSize")])
def test_annulus_axes(region, get_value, region_type, method_name, value_name):
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 20, "y": 30})

    value = getattr(reg, method_name)

    reg_get_value.assert_called_with(value_name)
    assert value == (20, 30)


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize(
    "method_name,value_name", [("wcs_semi_axes", "wcsSize"), ("wcs_inner_semi_axes", "wcsInnerSize")]
)
def test_annulus_wcs_axes(mocker, region, get_value, region_type, method_name, value_name):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    reg = region(region_type)
    reg_get_value = get_value(reg, {"x": 20, "y": 30.5})

    value = getattr(reg, method_name)

    reg_get_value.assert_called_with(value_name)
    assert value == ('20"', '30.5"')


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize("method_name", ["wcs_semi_axes", "wcs_inner_semi_axes", "wcs_size"])
@pytest.mark.parametrize(
    "valid_wcs,value,message",
    [
        (False, {"x": 20, "y": 30}, "no valid WCS"),
        (True, {"x": None, "y": None}, "not known"),
    ],
)
def test_annulus_wcs_axes_need_angular_sizes(
    mocker, region, get_value, region_type, method_name, valid_wcs, value, message
):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=valid_wcs)
    reg = region(region_type)
    get_value(reg, value)

    with pytest.raises(CartaValidationFailed, match=message):
        getattr(reg, method_name)


@pytest.fixture
def annulus_scale(mocker, image):
    """The frontend gives 0.2 arcseconds per pixel along the north-south axis and 0.1 along the east-west axis."""
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    return mocker.patch.object(image, "call_action", return_value={"x": 0.2, "y": 0.1})


def test_add_annulus_converts_angular_sizes_as_the_frontend_does(image, regionset_method, annulus_scale):
    mock_add_region = regionset_method("add_region", None)

    image.regions.add_annulus((10, 10), ('4"', '-3"'), ("2arcsec", "1.5arcsec"), rotation=30)

    annulus_scale.assert_called_with("getAnnulusWcsAxisScale", 30)
    mock_add_region.assert_called_with(RT.ANNULUS, [(10, 10), (20, 30), (10, 15)], 30, "")


@pytest.mark.parametrize("valid_wcs,message", [(False, "no valid WCS"), (True, "not known")])
def test_add_annulus_angular_sizes_need_a_pixel_size(mocker, image, regionset_method, valid_wcs, message):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=valid_wcs)
    mocker.patch.object(image, "call_action", return_value={"x": None, "y": None})
    mock_add_region = regionset_method("add_region", None)

    with pytest.raises(CartaValidationFailed, match=message):
        image.regions.add_annulus((10, 10), ('4"', '3"'), ('2"', '1.5"'))

    mock_add_region.assert_not_called()


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize("semi_axes", [(20, 30), (-20, -30), ('4"', '3"')])
def test_annulus_set_semi_axes(region, property_, call_action, annulus_scale, region_type, semi_axes):
    reg = region(region_type)
    property_(reg)("rotation", 45)
    mock_call = call_action(reg)

    reg.set_semi_axes(semi_axes)

    mock_call.assert_called_with("setSize", Pt(20, 30))
    if isinstance(semi_axes[0], str):
        annulus_scale.assert_called_with("getAnnulusWcsAxisScale", 45)


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize("size", [(60, 40), (-60, -40), ('6"', '8"')])
def test_annulus_set_size(region, property_, call_action, annulus_scale, region_type, size):
    reg = region(region_type)
    property_(reg)("rotation", 45)
    mock_call = call_action(reg)

    reg.set_size(size)

    # The width is twice the east-west semi-axis, and the height is twice the north-south semi-axis.
    mock_call.assert_called_with("setSize", Pt(20, 30))


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize(
    "method_name,value", [("set_semi_axes", (0, 30)), ("set_size", (0, 0)), ("set_size", ('0"', '4"'))]
)
def test_annulus_set_outer_size_rejects_zero(
    region, property_, call_action, annulus_scale, region_type, method_name, value
):
    reg = region(region_type)
    property_(reg)("rotation", 0)
    mock_call = call_action(reg)

    with pytest.raises(CartaValidationFailed, match="greater than zero"):
        getattr(reg, method_name)(value)

    mock_call.assert_not_called()


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
def test_annulus_scale(region, property_, call_action, region_type):
    reg = region(region_type)
    property_(reg)("semi_axes", (20, 30))
    mock_call = call_action(reg)

    reg.scale(2)

    mock_call.assert_called_with("setSize", Pt(40, 60))


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize("inner_semi_axes", [(10, 15), (-10, -15), ('2"', '1.5"')])
def test_annulus_set_inner_semi_axes(region, property_, call_action, annulus_scale, region_type, inner_semi_axes):
    reg = region(region_type)
    property_(reg)("semi_axes", (20, 30))
    property_(reg)("rotation", 45)
    mock_call = call_action(reg)

    reg.set_inner_semi_axes(inner_semi_axes)

    mock_call.assert_called_with("setInnerSize", Pt(10, 15))


@pytest.mark.parametrize("region_type", [RT.ANNULUS, RT.ANNANNULUS])
@pytest.mark.parametrize(
    "inner_semi_axes,message",
    [
        ((0, 0), "greater than zero"),
        ((20, 30), "smaller than"),
        ((10, 10), "same ratio"),
        ((19.99, 29.985), "0.999"),
    ],
)
def test_annulus_set_inner_semi_axes_rejects_bad_axes(
    region, property_, call_action, region_type, inner_semi_axes, message
):
    reg = region(region_type)
    property_(reg)("semi_axes", (20, 30))
    property_(reg)("rotation", 0)
    mock_call = call_action(reg)

    with pytest.raises(CartaValidationFailed, match=message):
        reg.set_inner_semi_axes(inner_semi_axes)

    mock_call.assert_not_called()


@pytest.mark.parametrize("semi_axes", [(4507.0, 111.62033), (20, 30), (0.3, 0.7), (1e6, 3.3)])
def test_annulus_accepts_the_largest_inner_ellipse_of_the_frontend(region, property_, call_action, semi_axes):
    # The frontend multiplies the outer semi-axes by 0.999, which can give a ratio just above 0.999 when divided back.
    inner = tuple(value * 0.999 for value in semi_axes)
    reg = region(RT.ANNULUS)
    property_(reg)("semi_axes", semi_axes)
    property_(reg)("rotation", 0)
    mock_call = call_action(reg)

    reg.set_inner_semi_axes(inner)

    mock_call.assert_called_with("setInnerSize", Pt(*inner))


@pytest.mark.parametrize(
    "method_name,value_name,mocked_value,expected_value",
    [
        ("point_shape", "pointShape", 2, PS.CIRCLE),
        ("point_width", "pointWidth", 5, 5),
    ],
)
def test_point_properties(region, get_value, method_name, value_name, mocked_value, expected_value):
    reg = region(RT.ANNPOINT)
    mock_value_getter = get_value(reg, mocked_value)
    value = getattr(reg, method_name)
    mock_value_getter.assert_called_with(value_name)
    assert value == expected_value


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([PS.CIRCLE, 5], {}, [("setPointShape", PS.CIRCLE), ("setPointWidth", 5)]),
        ([], {"point_shape": PS.CIRCLE}, [("setPointShape", PS.CIRCLE)]),
        ([], {"point_width": 5}, [("setPointWidth", 5)]),
    ],
)
def test_set_point_style(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNPOINT)
    mock_action_caller = call_action(reg)
    reg.set_point_style(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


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


def test_set_text_position(region, call_action):
    reg = region(RT.ANNTEXT)
    mock_action_caller = call_action(reg)
    reg.set_text_position(TP.LOWER_LEFT)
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
    "args,kwargs,expected_calls",
    [
        (
            ["N", "E"],
            {},
            [
                ("setLabel", "N", True),
                ("setLabel", "E", False),
            ],
        ),
        (["N"], {}, [("setLabel", "N", True)]),
        ([], {"east_label": "E"}, [("setLabel", "E", False)]),
    ],
)
def test_set_label(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNCOMPASS)
    mock_action_caller = call_action(reg)
    reg.set_label(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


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
    "args,kwargs,expected_calls",
    [
        (
            [(1, 2), (3, 4)],
            {},
            [
                ("setNorthTextOffset", 1, True),
                ("setNorthTextOffset", 2, False),
                ("setEastTextOffset", 3, True),
                ("setEastTextOffset", 4, False),
            ],
        ),
        ([(1, 2)], {}, [("setNorthTextOffset", 1, True), ("setNorthTextOffset", 2, False)]),
        ([], {"east_offset": (3, 4)}, [("setEastTextOffset", 3, True), ("setEastTextOffset", 4, False)]),
    ],
)
def test_set_label_offset(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNCOMPASS)
    mock_action_caller = call_action(reg)
    reg.set_label_offset(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([True, False], {}, [("setNorthArrowhead", True), ("setEastArrowhead", False)]),
        ([True], {}, [("setNorthArrowhead", True)]),
        ([], {"east": False}, [("setEastArrowhead", False)]),
    ],
)
def test_set_arrowhead_visible(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNCOMPASS)
    mock_action_caller = call_action(reg)
    reg.set_arrowhead_visible(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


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
    "args,kwargs,expected_calls",
    [
        ([True, 5], {}, [("setAuxiliaryLineVisible", True), ("setAuxiliaryLineDashLength", 5)]),
        ([True], {}, [("setAuxiliaryLineVisible", True)]),
        ([], {"dash_length": 5}, [("setAuxiliaryLineDashLength", 5)]),
    ],
)
def test_set_auxiliary_lines_style(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNRULER)
    mock_action_caller = call_action(reg)
    reg.set_auxiliary_lines_style(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([1, 2], {}, [("setTextOffset", 1, True), ("setTextOffset", 2, False)]),
        ([1], {}, [("setTextOffset", 1, True)]),
        ([], {"offset_y": 2}, [("setTextOffset", 2, False)]),
    ],
)
def test_set_text_offset(mocker, region, call_action, args, kwargs, expected_calls):
    reg = region(RT.ANNRULER)
    mock_action_caller = call_action(reg)
    reg.set_text_offset(*args, **kwargs)
    mock_action_caller.assert_has_calls([mocker.call(*c) for c in expected_calls])


@pytest.mark.parametrize(
    "angle,expected", [(30, 30), ("30deg", 30), (with_units(lambda u: math.pi / 6 * u.rad), 30), ('1800"', 0.5)]
)
def test_set_rotation_units(region, call_action, angle, expected):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg)
    reg.set_rotation(angle)
    (action, value) = mock_call_action.call_args.args
    assert action == "setRotation"
    assert value == pytest.approx(expected)


@pytest.mark.parametrize("angle", ["30", "30px", with_units(lambda u: 30 * u.Jy)])
def test_set_rotation_rejects_values_without_an_angle_unit(region, call_action, angle):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg)
    with pytest.raises(CartaValidationFailed):
        reg.set_rotation(angle)
    mock_call_action.assert_not_called()


def test_set_rotation_in_strict_mode(region, call_action, strict_mode):
    reg = region(RT.RECTANGLE)
    mock_call_action = call_action(reg)
    with pytest.raises(CartaValidationFailed, match="Strict units are enabled"):
        reg.set_rotation(30)
    reg.set_rotation("30deg")
    reg.set_rotation(0)
    assert [c.args for c in mock_call_action.call_args_list] == [("setRotation", 30.0), ("setRotation", 0.0)]


def test_add_region_converts_rotation(mocker, image):
    mock_new = mocker.patch.object(Region, "new")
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
