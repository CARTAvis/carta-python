import pytest

from carta.image import Image, RestoringBeam
from carta.session import Session
from carta.view import View
from carta.units import WorldValue
from carta.util import CartaActionFailed, CartaBadID, CartaValidationFailed, Point as Pt
from carta.constants import (
    CoordinateSystem as CS,
    ImageType,
    Polarization as Pol,
    NumberFormat as NF,
    SpatialAxis as SA,
    PaletteColor as PC,
    BeamType as BT,
    SpectralSystem as SS,
    SpectralType as ST,
    SpectralUnit as SU,
    FrequencyUnit as FU,
)
from tests.helpers import with_astropy, with_units


# FIXTURES


@pytest.fixture
def get_value(image, mock_get_value):
    return mock_get_value(image)


@pytest.fixture
def call_action(image, mock_call_action):
    return mock_call_action(image)


@pytest.fixture
def property_(image, mock_property):
    return mock_property("carta.image.Image")


@pytest.fixture
def method(image, mock_method):
    return mock_method(image)


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def session_get_value(session, mock_get_value):
    return mock_get_value(session)


@pytest.fixture
def session_method(session, mock_method):
    return mock_method(session)


# TESTS

# CREATING AN IMAGE


@pytest.mark.parametrize(
    "args,kwargs,expected_params",
    [
        # Open a plain image
        (
            ["subdir", "image.fits", "", False, False],
            {},
            ["openFile", "/my_data/subdir", "image.fits", "", False, False],
        ),
        # Open an expression
        (
            ["subdir", "2*image.fits", "", False, True],
            {},
            ["openFile", "/my_data/subdir", "2*image.fits", "", True, False],
        ),
        # Append a plain image
        (
            ["subdir", "image.fits", "", True, False],
            {},
            ["appendFile", "/my_data/subdir", "image.fits", "", False, True, False],
        ),
        # Append an expression
        (
            ["subdir", "2*image.fits", "", True, True],
            {},
            ["appendFile", "/my_data/subdir", "2*image.fits", "", True, True, False],
        ),
        # Open a plain image; update the file browser directory
        (
            ["subdir", "image.fits", "", False, False],
            {"update_directory": True},
            ["openFile", "/my_data/subdir", "image.fits", "", False, True],
        ),
        # Append a plain image; don't set it to active
        (
            ["subdir", "image.fits", "", True, False],
            {"make_active": False},
            ["appendFile", "/my_data/subdir", "image.fits", "", False, False, False],
        ),
    ],
)
def test_new(session, session_call_action, session_method, args, kwargs, expected_params):
    session_method("pwd", ["/my_data"])
    session_call_action.side_effect = [123]

    image_object = Image.new(session, *args, **kwargs)

    session_call_action.assert_called_with(*expected_params, return_path="frameInfo.fileId")

    assert type(image_object) is Image
    assert image_object.session == session
    assert image_object.image_id == 123


# SUBOBJECTS


@pytest.mark.parametrize(
    "name,classname",
    [
        ("raster", "Raster"),
        ("contours", "Contours"),
        ("vectors", "VectorOverlay"),
        ("wcs", "ImageWCSOverlay"),
        ("regions", "RegionSet"),
    ],
)
def test_subobjects(image, name, classname):
    assert getattr(image, name).__class__.__name__ == classname


# SIMPLE PROPERTIES TODO to be completed.


@pytest.mark.parametrize(
    "property_name,expected_path",
    [
        ("file_name", "frameInfo.fileInfo.name"),
        ("directory", "frameInfo.directory"),
        ("width", "frameInfo.fileInfoExtended.width"),
    ],
)
def test_simple_properties(image, property_name, expected_path, get_value):
    getattr(image, property_name)
    get_value.assert_called_with(expected_path)


# TODO tests for all existing functions to be filled in


def test_make_active(image, session_call_action):
    image.make_active()
    session_call_action.assert_called_with("setActiveImageById", ImageType.FRAME, 0)


def test_make_spatial_reference_disables_color_blending_alert(image, session_call_action):
    image.make_spatial_reference()
    session_call_action.assert_called_once_with("setSpatialReference", image._frame, False)


def test_view_is_abstract(session):
    with pytest.raises(TypeError, match=r"abstract method.*_stable_id"):
        View(session)


def test_view_make_active_uses_subclass_ids(session, session_call_action):
    # Verify the shared View.make_active dispatches setActiveImageById
    # with Image.VIEW_TYPE and its stable ID exactly once.
    Image(session, 42).make_active()
    session_call_action.assert_called_once_with("setActiveImageById", ImageType.FRAME, 42)


def test_view_class_resolves_registered_subclasses():
    from carta.color_blending import ColorBlending

    assert View.view_class(ImageType.FRAME) is Image
    assert View.view_class(ImageType.COLOR_BLENDING) is ColorBlending


def test_view_index_uses_subclass_ids(session, mocker):
    find = mocker.patch.object(session, "_find_view_index", return_value=5)
    from carta.color_blending import ColorBlending

    assert ColorBlending(session, 42).view_index == 5
    find.assert_called_once_with(ImageType.COLOR_BLENDING, 42)


def test_view_subclass_requires_view_type():
    with pytest.raises(AttributeError, match="has no attribute 'VIEW_TYPE'"):

        class Dummy(View):
            pass


def test_view_index_uses_find_view_index(session, mocker, image):
    find = mocker.patch.object(session, "_find_view_index", return_value=3)
    # Image with image_id=0 at view index 3.
    assert image.view_index == 3
    find.assert_called_once_with(ImageType.FRAME, 0)


def test_view_index_raises_when_missing(session, mocker):
    mocker.patch.object(session, "_find_view_index", side_effect=CartaBadID)
    img = Image(session, 3)
    with pytest.raises(CartaBadID):
        img.view_index


@pytest.fixture
def no_requests(session, mocker):
    """Fail the test if the session sends any request to the frontend."""
    for name in ("call_action", "get_value", "_find_view_index"):
        mocker.patch.object(session, name, side_effect=AssertionError(f"{name} should not be called"))


def test_image_repr_sends_no_request(image, no_requests):
    assert repr(image) == "Image(image_id=0)"


def test_image_repr_shows_cached_file_name(image, no_requests):
    image._cache = {"file_name": "cube.fits"}
    assert repr(image) == "Image(image_id=0, file_name='cube.fits')"


def test_images_are_equal_by_session_and_id(session, no_requests):
    assert Image(session, 1) == Image(session, 1)
    assert hash(Image(session, 1)) == hash(Image(session, 1))
    assert Image(session, 1) != Image(session, 2)
    assert Image(session, 1) in [Image(session, 2), Image(session, 1)]
    assert len({Image(session, 1), Image(session, 1), Image(session, 2)}) == 2
    assert {Image(session, 1): "a"}[Image(session, 1)] == "a"


def test_images_of_different_sessions_are_not_equal():
    assert Image(Session(0, None), 1) != Image(Session(0, None), 1)


def test_image_is_not_equal_to_other_types(session):
    from carta.color_blending import ColorBlending

    assert Image(session, 1) != ColorBlending(session, 1)
    assert Image(session, 1) != 1
    assert Image(session, 1).__eq__(1) is NotImplemented


@pytest.mark.parametrize("channel", [0, 10, 19])
def test_set_channel_valid(image, channel, call_action, property_):
    property_("depth", 20)

    image.set_channel(channel)
    call_action.assert_called_with("setChannel", channel, True)


@pytest.mark.parametrize("polarization", [Pol.I, Pol.PLINEAR])
@pytest.mark.parametrize("recursive", [True, False])
def test_set_polarization(image, call_action, property_, polarization, recursive):
    property_("polarizations", [Pol.I, Pol.Q, Pol.U, Pol.V, Pol.PLINEAR])

    image.set_polarization(polarization, recursive)
    call_action.assert_called_with("setStokes", polarization, recursive)


def test_set_polarization_invalid(image, call_action, property_):
    property_("polarizations", [Pol.I])

    with pytest.raises(CartaValidationFailed):
        image.set_polarization(Pol.Q)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "channel,error_contains",
    [
        (20, "must be smaller"),
        (1.5, "not an increment of 1"),
        (-3, "must be greater or equal"),
    ],
)
def test_set_channel_invalid(image, channel, error_contains, property_):
    property_("depth", 20)

    with pytest.raises(CartaValidationFailed) as e:
        image.set_channel(channel)
    assert error_contains in str(e.value)


@pytest.mark.parametrize("x", [-30, 0, 10, 12.3, 30])
@pytest.mark.parametrize("y", [-30, 0, 10, 12.3, 30])
def test_set_center_valid_pixels(image, property_, call_action, x, y):
    # Currently we have no range validation, for consistency with WCS coordinates.
    property_("width", 20)
    property_("height", 20)

    image.set_center(x, y)
    call_action.assert_called_with("setCenter", x, y)


def test_set_center_with_numpy_pixels(image, property_, call_action):
    np = pytest.importorskip("numpy")
    image.set_center(np.int64(3), np.float32(4.5))
    call_action.assert_called_with("setCenter", np.int64(3), np.float32(4.5))


def converted_center(action, *args, **kwargs):
    """A frontend which converts every world point to the image position (5, 6)."""
    return [{"x": 5, "y": 6}] if action == "getImagePosFromWCS" else None


@pytest.fixture
def world_settings(image, mocker):
    def func(x_fmt=NF.DEGREES, y_fmt=NF.DEGREES, system="ICRS", header=(None, None, None)):
        mocker.patch("carta.wcs_overlay.Global._header_sky_system", return_value=header)
        return mocker.patch.object(image, "_world_settings", return_value=(x_fmt, y_fmt, system))

    return func


@pytest.mark.parametrize(
    "x,y,x_fmt,y_fmt,system,x_norm,y_norm",
    [
        ("123deg", "12 deg", NF.DEGREES, NF.DEGREES, "ICRS", "123", "12"),
        ("12:34:56.789", "12:34:56.789", NF.HMS, NF.DMS, "ICRS", "12:34:56.789", "12:34:56.789"),
        ("12h34m56.789s", "12d34m56.789s", NF.HMS, NF.DMS, "ICRS", "12:34:56.789", "12:34:56.789"),
        ("12h34m56.789s", "5h34m56.789s", NF.HMS, NF.HMS, "ICRS", "12:34:56.789", "5:34:56.789"),
        ("12d34m56.789s", "12d34m56.789s", NF.DMS, NF.DMS, "ICRS", "12:34:56.789", "12:34:56.789"),
        # The input does not depend on the number format
        ("187.5deg", "-30.5deg", NF.HMS, NF.DMS, "ICRS", "12:30:00", "-30:30:00"),
        ("12h30m", "-30d30m", NF.DEGREES, NF.DEGREES, "ICRS", "187.5", "-30.5"),
        # Values with colons are hours for the right ascension of an equatorial system
        ("12:30:00", "-30:30:00", NF.DEGREES, NF.DEGREES, "ICRS", "187.5", "-30.5"),
        ("12:30:00", "-30:30:00", NF.DEGREES, NF.DEGREES, "GALACTIC", "12.5", "-30.5"),
        ("12:30:00", "-30:30:00", NF.DMS, NF.DMS, "ICRS", "12:30:00", "-30:30:00"),
        (
            WorldValue(187.5, SA.X, CS.ICRS),
            WorldValue(-30.5, SA.Y, CS.ICRS),
            NF.DEGREES,
            NF.DEGREES,
            "ICRS",
            "187.5",
            "-30.5",
        ),
        (
            with_units(lambda u: 187.5 * u.deg),
            with_astropy(lambda u, coords: coords.Angle("-30d30m")),
            NF.DEGREES,
            NF.DEGREES,
            "ICRS",
            "187.5",
            "-30.5",
        ),
    ],
)
def test_set_center_valid_wcs(
    image, property_, world_settings, call_action, x, y, x_fmt, y_fmt, system, x_norm, y_norm
):
    property_("valid_wcs", True)
    world_settings(x_fmt, y_fmt, system)
    call_action.side_effect = converted_center

    image.set_center(x, y)
    (action, [point]), _ = call_action.call_args_list[0]
    assert (action, point.x, point.y) == ("getImagePosFromWCS", x_norm, y_norm)
    call_action.assert_called_with("setCenter", 5, 6)


@pytest.mark.parametrize("system,frame", [("ICRS", "icrs"), ("FK5", "fk5"), ("GALACTIC", "galactic")])
def test_set_center_skycoord(image, property_, world_settings, call_action, system, frame):
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import SkyCoord

    property_("valid_wcs", True)
    world_settings(NF.DEGREES, NF.DEGREES, system)
    coord = SkyCoord(187.5 * u.deg, -30.5 * u.deg, frame="icrs")

    call_action.side_effect = converted_center
    image.set_center(coord)

    expected = coord.transform_to(frame).spherical
    (action, [point]), _ = call_action.call_args_list[0]
    assert action == "getImagePosFromWCS"
    assert float(point.x) == pytest.approx(expected.lon.deg, abs=1e-9)
    assert float(point.y) == pytest.approx(expected.lat.deg, abs=1e-9)
    call_action.assert_called_with("setCenter", 5, 6)


@pytest.mark.parametrize(
    "x,y,wcs,system,error_contains",
    [
        ("abc", "def", True, "ICRS", "Invalid function parameter"),
        ("123", "12", True, "ICRS", "Invalid function parameter"),
        ("123deg", "12deg", False, "ICRS", "does not contain valid WCS information"),
        (123, "12deg", True, "ICRS", "Cannot mix image and world coordinates"),
        ("123deg", 12, True, "ICRS", "Cannot mix image and world coordinates"),
        ("123deg", None, True, "ICRS", "needs both x and y"),
        (
            with_astropy(lambda u, coords: coords.SkyCoord(1 * u.deg, 2 * u.deg)),
            "12deg",
            True,
            "ICRS",
            "not a SkyCoord and y",
        ),
        (
            with_astropy(lambda u, coords: coords.SkyCoord(1 * u.deg, 2 * u.deg)),
            None,
            True,
            "ECLIPTIC",
            "cannot be converted to the ECLIPTIC coordinate system",
        ),
        (WorldValue(1, SA.X, CS.FK5), WorldValue(2, SA.Y, CS.FK5), True, "ICRS", "is in the FK5 system"),
        ("123deg", "100deg", True, "ICRS", "outside the permitted latitude range"),
    ],
)
def test_set_center_invalid(image, property_, world_settings, call_action, x, y, wcs, system, error_contains):
    property_("width", 200)
    property_("height", 200)
    property_("valid_wcs", wcs)
    world_settings(NF.DEGREES, NF.DEGREES, system)

    with pytest.raises(CartaValidationFailed) as e:
        image.set_center(x, y)
    assert type(e.value) is CartaValidationFailed
    assert error_contains in str(e.value)
    call_action.assert_not_called()


@pytest.mark.parametrize("axis", [SA.X, SA.Y])
@pytest.mark.parametrize(
    "val,action,norm",
    [
        (123, "zoomToSize{0}", 123.0),
        ("123arcsec", "zoomToSize{0}Wcs", '123"'),
        ('123"', "zoomToSize{0}Wcs", '123"'),
        (with_units(lambda u: 123 * u.arcsec), "zoomToSize{0}Wcs", "2.05'"),
        ("123arcmin", "zoomToSize{0}Wcs", "123'"),
        ("123deg", "zoomToSize{0}Wcs", "123deg"),
        ("123 deg", "zoomToSize{0}Wcs", "123deg"),
    ],
)
def test_zoom_to_size(image, property_, call_action, axis, val, action, norm):
    property_("valid_wcs", True)
    image.zoom_to_size(val, axis)
    call_action.assert_called_with(action.format(axis.upper()), norm)


@pytest.mark.parametrize("axis", [SA.X, SA.Y])
@pytest.mark.parametrize(
    "val,wcs,error_contains",
    [
        ("123px", True, "Invalid function parameter"),
        ("123", True, "Invalid function parameter"),
        ("abc", True, "Invalid function parameter"),
        ("123arcsec", False, "does not contain valid WCS information"),
    ],
)
def test_zoom_to_size_invalid(image, property_, axis, val, wcs, error_contains):
    property_("valid_wcs", wcs)
    with pytest.raises(CartaValidationFailed) as e:
        image.zoom_to_size(val, axis)
    assert error_contains in str(e.value)


def test_zoom_to_size_with_a_numpy_pixel_size(image, property_, call_action):
    np = pytest.importorskip("numpy")
    image.zoom_to_size(np.float32(123), SA.X)
    call_action.assert_called_with("zoomToSizeX", 123.0)


def test_set_zoom_level_with_a_numpy_number(image, call_action):
    np = pytest.importorskip("numpy")
    image.set_zoom_level(np.float32(2))
    call_action.assert_called_once_with("setZoom", np.float32(2), True)


def test_navigation_image_is_self(image):
    assert image._navigation_image is image


@pytest.mark.parametrize("args,expected", [((2,), (2, True)), ((3.5, False), (3.5, False))])
def test_set_zoom_level(image, call_action, args, expected):
    image.set_zoom_level(*args)
    call_action.assert_called_once_with("setZoom", *expected)


@pytest.mark.parametrize("zoom,absolute", [("2", True), (2, "yes"), (0, True), (-1, True), (-2, False)])
def test_set_zoom_level_invalid(image, call_action, zoom, absolute):
    with pytest.raises(CartaValidationFailed, match="Invalid function parameter"):
        image.set_zoom_level(zoom, absolute)
    call_action.assert_not_called()


def test_from_world_coordinate_points(image, call_action, world_settings):
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import SkyCoord

    world_settings(NF.HMS, NF.DMS, "ICRS")
    call_action.return_value = [{"x": 1, "y": 2}, {"x": 3, "y": 4}, {"x": 5, "y": 6}]
    points = image.from_world_coordinate_points(
        [("187.5deg", "-30.5deg"), ("12h30m", "-30d30m"), SkyCoord(187.5 * u.deg, -30.5 * u.deg)]
    )
    call_action.assert_called_with(
        "getImagePosFromWCS",
        [Pt("12:30:00", "-30:30:00"), Pt("12:30:00", "-30:30:00"), Pt("12:30:00", "-30:30:00")],
    )
    assert points == [(1, 2), (3, 4), (5, 6)]


def test_from_world_coordinate_points_reports_points_the_frontend_cannot_convert(image, call_action, world_settings):
    world_settings()
    call_action.return_value = [{"x": 1, "y": 2}]
    with pytest.raises(CartaValidationFailed, match="Could not convert all world coordinate points"):
        image.from_world_coordinate_points([("1deg", "2deg"), ("3deg", "4deg")])


@pytest.mark.parametrize("points", [[(1, 2), (3, 4)], [("1", "2")]])
def test_from_world_coordinate_points_invalid(image, points):
    with pytest.raises(CartaValidationFailed) as e:
        image.from_world_coordinate_points(points)
    assert "not a pair of world coordinates, or a SkyCoord" in str(e.value)


def test_to_world_coordinate_points(image, call_action, world_settings):
    world_settings(NF.HMS, NF.DMS, "ICRS")
    call_action.return_value = [{"x": "12:30:00", "y": "-30:30:00"}, {"x": "0:00:00.5", "y": "1:00:00"}]
    points = image.to_world_coordinate_points([(1, 2), (3, 4)])
    call_action.assert_called_with("getWCSFromImagePos", [Pt(1, 2), Pt(3, 4)])
    assert points == [
        (WorldValue(187.5, SA.X, CS.ICRS), WorldValue(-30.5, SA.Y, CS.ICRS)),
        (WorldValue(0.5 * 15 / 3600, SA.X, CS.ICRS), WorldValue(1, SA.Y, CS.ICRS)),
    ]


def test_to_world_coordinate_points_round_trip(image, call_action, world_settings):
    world_settings(NF.DEGREES, NF.DEGREES, "ICRS")
    call_action.return_value = [{"x": "187.5", "y": "-30.5"}]
    [(x, y)] = image.to_world_coordinate_points([(1, 2)])

    call_action.return_value = [{"x": 1, "y": 2}]
    assert image.from_world_coordinate_points([(x, y)]) == [(1, 2)]
    call_action.assert_called_with("getImagePosFromWCS", [Pt("187.5", "-30.5")])


def test_to_world_coordinate_points_strings(image, call_action, world_settings):
    settings = world_settings()
    call_action.return_value = [{"x": "1", "y": "2"}, {"x": "3", "y": "4"}]
    points = image.to_world_coordinate_points([(1, 2), (3, 4)], output="strings")
    assert points == [("1", "2"), ("3", "4")]
    settings.assert_called_once()


def test_to_world_coordinate_points_skycoord(image, call_action, world_settings):
    pytest.importorskip("astropy")
    world_settings(NF.DEGREES, NF.DEGREES, "FK5")
    call_action.return_value = [{"x": "187.5", "y": "-30.5"}]
    [coord] = image.to_world_coordinate_points([(1, 2)], output="skycoord")
    assert coord.frame.name == "fk5"
    assert coord.ra.deg == pytest.approx(187.5)
    assert coord.dec.deg == pytest.approx(-30.5)


def test_to_world_coordinate_points_reports_points_the_frontend_cannot_convert(image, call_action, world_settings):
    world_settings()
    call_action.return_value = []
    with pytest.raises(CartaValidationFailed, match="Could not convert all image coordinate points"):
        image.to_world_coordinate_points([(1, 2)])


def test_to_world_coordinate_points_invalid(image):
    with pytest.raises(CartaValidationFailed) as e:
        image.to_world_coordinate_points([("1", "2"), ("3", "4"), ("5", "6")])
    assert "not a pair of finite numbers" in str(e.value)


def test_world_settings(image, mocker):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    mocker.patch("carta.wcs_overlay.Numbers.format", new_callable=mocker.PropertyMock, return_value=(NF.HMS, NF.DMS))
    mocker.patch(
        "carta.wcs_overlay.Global.effective_coordinate_system", new_callable=mocker.PropertyMock, return_value=CS.FK5
    )
    assert image._world_settings() == (NF.HMS, NF.DMS, CS.FK5)


def test_world_settings_without_wcs(image, mocker):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=False)
    with pytest.raises(CartaValidationFailed, match="no valid WCS information"):
        image._world_settings()


def test_world_settings_with_image_coordinate_system(image, mocker):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    mocker.patch(
        "carta.wcs_overlay.Global.effective_coordinate_system", new_callable=mocker.PropertyMock, return_value=CS.IMAGE
    )
    with pytest.raises(CartaValidationFailed, match="coordinate system is image coordinates"):
        image._world_settings()


def test_world_coordinate_conversions_of_no_points(image, call_action):
    assert image.from_world_coordinate_points([]) == []
    assert image.to_world_coordinate_points([]) == []
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "size,axis,expected_call",
    [
        ('100"', SA.X, ("getImageXValueFromArcsec", 100)),
        ('100"', SA.Y, ("getImageYValueFromArcsec", 100)),
        (with_units(lambda u: 100 * u.arcsec), SA.X, ("getImageXValueFromArcsec", 100)),
    ],
)
def test_from_angular_size(image, call_action, property_, size, axis, expected_call):
    property_("valid_wcs", True)
    image.from_angular_size(size, axis)
    call_action.assert_called_with(*expected_call)


@pytest.mark.parametrize(
    "convert",
    [
        lambda image: image.from_angular_size('100"', SA.X),
        lambda image: image.from_angular_size_points([('1"', '2"')]),
        lambda image: image.to_angular_size_points([(1, 2)]),
    ],
)
def test_angular_sizes_need_valid_wcs(image, call_action, property_, convert):
    property_("valid_wcs", False)
    with pytest.raises(CartaValidationFailed, match="no valid WCS information, so angular sizes cannot be used"):
        convert(image)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "convert,returned",
    [
        (lambda image: image.from_angular_size('100"', SA.X), None),
        (lambda image: image.to_angular_size_points([(1, 2)]), {"x": None, "y": 3.0}),
    ],
)
def test_angular_sizes_need_a_known_pixel_size(image, call_action, property_, convert, returned):
    property_("valid_wcs", True)
    call_action.return_value = returned
    with pytest.raises(CartaValidationFailed, match="angular size of a pixel of this image is not known"):
        convert(image)


@pytest.mark.parametrize(
    "size,error_contains",
    [
        (100, "not an angular size"),
        ("100", "not an angular size with a unit"),
        ("100abc", "not an angular size with a unit"),
    ],
)
def test_from_angular_size_invalid(image, size, error_contains):
    with pytest.raises(CartaValidationFailed) as e:
        image.from_angular_size(size, SA.X)
    assert error_contains in str(e.value)


def test_from_angular_size_points(mocker, image, method):
    mock_from_angular_size = method("from_angular_size", [1, 2, 3, 4])
    points = image.from_angular_size_points([('1"', '2"'), ("3arcmin", "4arcmin")])
    mock_from_angular_size.assert_has_calls(
        [
            mocker.call('1"', SA.X),
            mocker.call('2"', SA.Y),
            mocker.call("3arcmin", SA.X),
            mocker.call("4arcmin", SA.Y),
        ]
    )
    assert points == [(1, 2), (3, 4)]


def test_to_angular_size_points(mocker, image, call_action, property_):
    property_("valid_wcs", True)
    call_action.side_effect = [{"x": 1.5, "y": 2}, {"x": 3, "y": 4}]
    points = image.to_angular_size_points([(1, 2), (3, 4)])
    call_action.assert_has_calls(
        [
            mocker.call("getWcsSizeInArcsec", Pt(1, 2)),
            mocker.call("getWcsSizeInArcsec", Pt(3, 4)),
        ]
    )
    assert points == [(1.5, 2), (3, 4)]


# PER-IMAGE WCS


def test_set_custom_colorbar_label(session, image, call_action, mock_method):
    label_set_custom_text = mock_method(session.wcs.colorbar.label)("set_custom_text", None)
    image.wcs.colorbar.label.set_text("Custom text here!")
    call_action.assert_called_with("setColorbarLabelCustomText", "Custom text here!")
    label_set_custom_text.assert_called_with(True)


def test_colorbar_label(image, get_value):
    get_value.side_effect = ["Custom text here!"]
    text = image.wcs.colorbar.label.text
    get_value.assert_called_with("colorbarLabelCustomText")
    assert text == "Custom text here!"


def test_set_custom_title(session, image, call_action, mock_method):
    title_set_custom_text = mock_method(session.wcs.title)("set_custom_text", None)
    image.wcs.title.set_text("Custom text here!")
    call_action.assert_called_with("setTitleCustomText", "Custom text here!")
    title_set_custom_text.assert_called_with(True)


def test_title(image, get_value):
    get_value.side_effect = ["Custom text here!"]
    text = image.wcs.title.text
    get_value.assert_called_with("titleCustomText")
    assert text == "Custom text here!"


def test_beam_set_position(mocker, image, session_call_action):
    image.wcs.beam.set_position(2, 3)
    session_call_action.assert_has_calls(
        [
            mocker.call("frameMap[0].overlayBeamSettings.setShiftX", 2),
            mocker.call("frameMap[0].overlayBeamSettings.setShiftY", 3),
        ]
    )


def test_beam_position(mocker, image, session_get_value):
    session_get_value.side_effect = [2, 3]
    pos_x, pos_y = image.wcs.beam.position
    session_get_value.assert_has_calls(
        [
            mocker.call("frameMap[0].overlayBeamSettings.shiftX", return_path=None),
            mocker.call("frameMap[0].overlayBeamSettings.shiftY", return_path=None),
        ]
    )
    assert pos_x == 2
    assert pos_y == 3


def test_beam_set_type(image, session_call_action):
    image.wcs.beam.set_type(BT.SOLID)
    session_call_action.assert_called_with("frameMap[0].overlayBeamSettings.setType", BT.SOLID)


def test_beam_type(image, session_get_value):
    session_get_value.side_effect = ["solid"]
    beam_type = image.wcs.beam.type
    session_get_value.assert_called_with("frameMap[0].overlayBeamSettings.type", return_path=None)
    assert beam_type is BT.SOLID


def test_beam_set_color(image, session_call_action):
    image.wcs.beam.set_color(PC.ROSE)
    session_call_action.assert_called_with("frameMap[0].overlayBeamSettings.setColor", PC.ROSE)


def test_beam_color(image, session_get_value):
    session_get_value.side_effect = ["auto-rose"]
    color = image.wcs.beam.color
    session_get_value.assert_called_with("frameMap[0].overlayBeamSettings.color", return_path=None)
    assert color is PC.ROSE


def test_beam_set_visible(image, session_call_action):
    image.wcs.beam.set_visible(True)
    session_call_action.assert_called_with("frameMap[0].overlayBeamSettings.setVisible", True)


def test_beam_show_hide(mocker, image, session_call_action):
    image.wcs.beam.show()
    image.wcs.beam.hide()
    session_call_action.assert_has_calls(
        [
            mocker.call("frameMap[0].overlayBeamSettings.setVisible", True),
            mocker.call("frameMap[0].overlayBeamSettings.setVisible", False),
        ]
    )


def test_beam_visible(image, session_get_value):
    session_get_value.side_effect = [True]
    visible = image.wcs.beam.visible
    session_get_value.assert_called_with("frameMap[0].overlayBeamSettings.isVisible", return_path=None)
    assert visible


def test_beam_set_width(image, session_call_action):
    image.wcs.beam.set_width(2)
    session_call_action.assert_called_with("frameMap[0].overlayBeamSettings.setWidth", 2)


def test_beam_width(image, session_get_value):
    session_get_value.side_effect = [2]
    width = image.wcs.beam.width
    session_get_value.assert_called_with("frameMap[0].overlayBeamSettings.width", return_path=None)
    assert width == 2


def test_spectral_systems_supported(image, get_value):
    get_value.side_effect = [{"LSRK", "LSRD"}]
    systems = image.spectral_systems_supported
    get_value.assert_called_with("spectralSystemsSupported")
    assert systems == {SS.LSRK, SS.LSRD}


def test_spectral_coordinate_types_supported(image, get_value):
    get_value.side_effect = [
        {
            "one": {"type": "AWAV", "unit": "Angstrom"},
            "two": {"type": "AWAV", "unit": "m"},
            "three": {"type": "FREQ", "unit": "GHz"},
        }
    ]
    types = image.spectral_coordinate_types_supported
    get_value.assert_called_with("spectralCoordsSupported")
    assert types == {ST.AWAV, ST.FREQ}


def test_spectral_coordinate_types_supported_ignores_unsupported_types(image, get_value):
    get_value.side_effect = [
        {
            "one": {"type": "CHANNEL", "unit": ""},
            "two": {"type": None, "unit": ""},
            "three": {"type": "NATIVE", "unit": ""},
            "four": {"type": "FREQ", "unit": "GHz"},
        }
    ]
    assert image.spectral_coordinate_types_supported == {ST.FREQ}


@pytest.mark.parametrize("is_pv", [True, False])
def test_set_spectral_system(image, property_, call_action, is_pv):
    # Cubes use the spectral system too, for their channel values.
    property_("is_pv", is_pv)
    property_("spectral_systems_supported", {SS.LSRK, SS.LSRD})
    image.set_spectral_system(SS.LSRK)
    call_action.assert_called_with("setSpectralSystem", SS.LSRK)


def test_set_spectral_system_without_spectral_axis(image, property_, call_action):
    property_("spectral_systems_supported", set())
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_system(SS.LSRK)
    assert "no spectral system which CARTA can convert" in str(e.value)
    call_action.assert_not_called()


@pytest.mark.parametrize("supported", [None, []])
def test_spectral_systems_supported_without_spectral_axis(image, get_value, supported):
    get_value.side_effect = [supported]
    assert image.spectral_systems_supported == set()


def test_spectral_coordinate_types_supported_without_spectral_axis(image, get_value):
    get_value.side_effect = [None]
    assert image.spectral_coordinate_types_supported == set()


def test_set_spectral_system_bad_system(image, property_):
    property_("spectral_systems_supported", {SS.LSRK, SS.LSRD})
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_system(SS.BARY)
    assert "Unsupported system: BARYCENT" in str(e.value)


@pytest.mark.parametrize("is_pv", [True, False])
def test_set_spectral_coordinate(image, property_, call_action, is_pv):
    property_("is_pv", is_pv)
    property_("spectral_coordinate_types_supported", {ST.VRAD, ST.VOPT})
    image.set_spectral_coordinate(ST.VRAD, SU.MS)
    call_action.assert_called_with("setSpectralCoordinate", "Radio velocity (m/s)")


def test_set_spectral_coordinate_default_unit(image, property_, call_action):
    property_("spectral_coordinate_types_supported", {ST.VRAD, ST.VOPT})
    image.set_spectral_coordinate(ST.VRAD)
    call_action.assert_called_with("setSpectralCoordinate", "Radio velocity (km/s)")


def test_set_spectral_coordinate_without_spectral_axis(image, property_, call_action):
    property_("spectral_coordinate_types_supported", set())
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_coordinate(ST.VRAD)
    assert "no spectral axis which CARTA can convert" in str(e.value)
    call_action.assert_not_called()


def test_set_spectral_coordinate_bad_type(image, property_):
    property_("spectral_coordinate_types_supported", {ST.VRAD, ST.VOPT})
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_coordinate(ST.FREQ)
    assert "Unsupported type: Frequency" in str(e.value)


def test_set_spectral_coordinate_bad_unit(image, property_):
    property_("spectral_coordinate_types_supported", {ST.VRAD, ST.VOPT})
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_coordinate(ST.VRAD, SU.HZ)
    assert "Unsupported unit: Hz" in str(e.value)


@pytest.mark.parametrize("spectral_type", [ST.CHANNEL, ST.NATIVE])
def test_set_spectral_coordinate_rejects_contract_only_types(image, property_, call_action, spectral_type):
    property_("is_pv", True)
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_coordinate(spectral_type)
    assert spectral_type.name in str(e.value)
    call_action.assert_not_called()


@pytest.mark.parametrize("spectral_unit", [SU.M_SQUARE, SU.MM_SQUARE, SU.UM_SQUARE, SU.NM_SQUARE, SU.ANGSTROM_SQUARE])
def test_set_spectral_coordinate_rejects_contract_only_units(image, property_, call_action, spectral_unit):
    property_("is_pv", True)
    with pytest.raises(CartaValidationFailed) as e:
        image.set_spectral_coordinate(ST.WAVE, spectral_unit)
    assert spectral_unit.name in str(e.value)
    call_action.assert_not_called()


def test_set_center_refuses_a_point_without_image_position(image, property_, world_settings, call_action):
    property_("valid_wcs", True)
    world_settings()
    call_action.return_value = [{"x": -1.7976931348623157e308, "y": -1.7976931348623157e308}]
    with pytest.raises(CartaValidationFailed, match="outside the range of its projection"):
        image.set_center("89deg", "22deg")
    assert all(c.args[0] != "setCenter" for c in call_action.call_args_list)


@pytest.mark.parametrize(
    "size,action",
    [(100, "zoomToSizeX"), ("2arcsec", "zoomToSizeXWcs")],
)
def test_zoom_to_size_raises_when_the_frontend_rejects_it(image, property_, call_action, size, action):
    property_("valid_wcs", True)
    call_action.return_value = False
    with pytest.raises(CartaActionFailed, match="could not zoom") as e:
        image.zoom_to_size(size, SA.X)
    assert e.value.path.endswith(f".{action}")


@pytest.mark.parametrize(
    "bad",
    [
        {"x": -1.7976931348623157e308, "y": -1.7976931348623157e308},
        {"x": None, "y": None},
        {"x": 10.0, "y": None},
    ],
)
def test_from_world_coordinate_points_refuses_points_without_position(image, world_settings, call_action, bad):
    world_settings()
    call_action.return_value = [{"x": 1.0, "y": 2.0}, bad]
    with pytest.raises(CartaValidationFailed, match="outside the range of its projection"):
        image.from_world_coordinate_points([("269deg", "-22deg"), ("89deg", "22deg")])


@pytest.mark.parametrize(
    "bad",
    [
        {"x": None, "y": None},
        {"x": "<bad>", "y": "<bad>"},
        {"x": "12:00:00", "y": None},
        {"x": "INF", "y": "-30:00:00"},
        {"x": "12:00:00", "y": "-INF"},
    ],
)
@pytest.mark.parametrize("output", ["values", "strings"])
def test_to_world_coordinate_points_refuses_points_without_world_position(
    image, call_action, world_settings, bad, output
):
    world_settings()
    call_action.return_value = [{"x": "12:00:00", "y": "-30:00:00"}, bad]
    with pytest.raises(CartaValidationFailed, match="has no world position"):
        image.to_world_coordinate_points([(1, 2), (3, 4)], output=output)


@pytest.mark.parametrize(
    "system,formats", [(None, (NF.DEGREES, NF.DEGREES)), (CS.ICRS, ValueError("None is not a valid NumberFormat"))]
)
def test_world_settings_without_session_wcs_settings(image, mocker, system, formats):
    mocker.patch("carta.image.Image.valid_wcs", new_callable=mocker.PropertyMock, return_value=True)
    mocker.patch(
        "carta.wcs_overlay.Global.effective_coordinate_system", new_callable=mocker.PropertyMock, return_value=system
    )
    kwargs = {"side_effect": formats} if isinstance(formats, Exception) else {"return_value": formats}
    mocker.patch("carta.wcs_overlay.Numbers.format", new_callable=mocker.PropertyMock, **kwargs)
    with pytest.raises(CartaValidationFailed, match="no world coordinate settings"):
        image._world_settings()


@pytest.mark.parametrize("output", ["values", "strings", "skycoord"])
def test_to_world_coordinate_points_checks_the_settings_for_every_output(image, mocker, call_action, output):
    mocker.patch.object(image, "_world_settings", side_effect=CartaValidationFailed("image coordinates"))
    with pytest.raises(CartaValidationFailed, match="image coordinates"):
        image.to_world_coordinate_points([(1, 2)], output=output)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "system,header,expected_frame",
    [
        # AST reports the equinox J1975 of an FK5 header as a Besselian epoch.
        ("FK5", ("FK5", "1975.0007435379207", "1975.0007435379207"), {"frame": "fk5", "equinox": "J1975.0"}),
        ("FK5", ("FK5", "2010.0", "2010.0"), {"frame": "fk5", "equinox": "J2010.0"}),
        ("FK5", ("FK5", "J1975", None), {"frame": "fk5", "equinox": "J1975.0"}),
        ("FK5", ("ICRS", "1975.0007435379207", None), {"frame": "fk5", "equinox": "J2000.0"}),
        ("FK5", ("FK5", None, None), {"frame": "fk5", "equinox": "J2000.0"}),
        (
            "FK4",
            ("FK4", "1950.0", "1959.9990552476081"),
            {"frame": "fk4", "equinox": "B1950.0", "obstime": "B1959.9990552476081"},
        ),
        ("FK4", ("FK4", "B1900", "J2000"), {"frame": "fk4", "equinox": "B1900.0", "obstime": "J2000.0"}),
        ("FK4", ("FK5", "1975.0", "1975.0"), {"frame": "fk4", "equinox": "B1950.0", "obstime": "B1950.0"}),
    ],
)
def test_world_coordinates_use_the_header_equinox_for_the_header_system(
    image, call_action, world_settings, system, header, expected_frame
):
    Time = pytest.importorskip("astropy.time").Time
    world_settings(NF.DEGREES, NF.DEGREES, system, header=header)
    call_action.return_value = [{"x": "187.5", "y": "-30.5"}]
    [coord] = image.to_world_coordinate_points([(1, 2)], output="skycoord")
    assert coord.frame.name == expected_frame["frame"]
    assert abs((coord.frame.equinox - Time(expected_frame["equinox"])).jd) < 0.01
    if "obstime" in expected_frame:
        assert abs((coord.frame.obstime - Time(expected_frame["obstime"])).jd) < 0.01

    # A SkyCoord in that frame is converted back without precession.
    call_action.reset_mock()
    call_action.side_effect = converted_center
    image.from_world_coordinate_points([coord])
    (action, [point]), _ = call_action.call_args_list[0]
    assert float(point.x) == pytest.approx(187.5, abs=1e-9)
    assert float(point.y) == pytest.approx(-30.5, abs=1e-9)


def test_header_equinox_moves_a_skycoord(image, call_action, world_settings):
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import FK5, SkyCoord

    world_settings(NF.DEGREES, NF.DEGREES, "FK5", header=("FK5", "1975.0007435379207", "1975.0007435379207"))
    call_action.side_effect = converted_center
    coord = SkyCoord(187.5 * u.deg, -30.5 * u.deg, frame="fk5", equinox="J2000")
    image.from_world_coordinate_points([coord])
    (action, [point]), _ = call_action.call_args_list[0]
    expected = coord.transform_to(FK5(equinox="J1975")).spherical
    assert float(point.x) == pytest.approx(expected.lon.deg, abs=1e-9)
    assert float(point.y) == pytest.approx(expected.lat.deg, abs=1e-9)
    assert abs(float(point.x) - 187.5) > 0.1


def test_set_center_reports_a_center_the_frontend_refuses(image, call_action):
    call_action.return_value = False
    with pytest.raises(CartaActionFailed, match="did not accept the center"):
        image.set_center(1, 2)


@pytest.mark.parametrize("x", [float("nan"), float("inf")])
def test_set_center_refuses_a_center_which_is_not_finite(image, call_action, x):
    with pytest.raises(CartaValidationFailed, match="is not a finite number"):
        image.set_center(x, 2)
    call_action.assert_not_called()


def test_world_value_for_the_wrong_axis_uses_the_right_article(image, world_settings):
    world_settings()
    with pytest.raises(CartaValidationFailed, match="is an X coordinate"):
        image.from_world_coordinate_points([("1deg", WorldValue(1, SA.X, CS.ICRS))])


# GETTERS

NULL_RESPONSE = CartaActionFailed(
    "failed", frontend_message="Cannot read response path from a non-object response: frameInfo.fileId"
)


def values(mapping):
    """A get_value side effect which looks up the path, and raises the value if it is an exception."""

    def get(path, return_path=None):
        value = mapping[(path, return_path) if (path, return_path) in mapping else path]
        if isinstance(value, Exception):
            raise value
        return value

    return get


def test_channel_and_polarization(image, get_value):
    get_value.side_effect = values({"requiredChannel": 7, "requiredPolarization": 2})
    assert image.channel == 7
    assert image.polarization is Pol.Q


@pytest.mark.parametrize("unit,expected", [("Jy/beam", "Jy/beam"), ("", None), (None, None)])
def test_unit(image, get_value, unit, expected):
    get_value.side_effect = values({"requiredUnit": unit})
    assert image.unit == expected


# OFFSET COORDINATES


def offset_state(**values):
    state = {"isOffsetCoord": False, "isValidWcs": True, "isPVImage": False, "isSwappedZ": False, "isUVImage": False}
    state.update(values)
    return state


@pytest.mark.parametrize(
    "enabled,state,center,expected",
    [
        (True, offset_state(), None, [("toggleOffsetCoord",)]),
        (True, offset_state(isOffsetCoord=True), None, []),
        (False, offset_state(isOffsetCoord=True), None, [("toggleOffsetCoord",)]),
        (False, offset_state(), None, []),
        (True, offset_state(), (3, 4.5), [("setOffsetCenter", 3, 4.5), ("toggleOffsetCoord",)]),
        (True, offset_state(isOffsetCoord=True), (3, 4.5), [("setOffsetCenter", 3, 4.5)]),
    ],
)
def test_set_offset_coordinates(image, session_get_value, call_action, enabled, state, center, expected):
    session_get_value.return_value = state
    call_action.return_value = True
    image.set_offset_coordinates(enabled, *(center or ()))
    session_get_value.assert_called_once_with(
        "frameMap[0]", return_path=["isOffsetCoord", "isValidWcs", "isPVImage", "isSwappedZ", "isUVImage"]
    )
    assert [c.args for c in call_action.call_args_list] == expected


def test_set_offset_coordinates_world_center(image, session_get_value, property_, world_settings, call_action):
    session_get_value.return_value = offset_state()
    property_("valid_wcs", True)
    world_settings()
    call_action.side_effect = converted_center
    image.set_offset_coordinates(True, "187.5deg", "-30.5deg")
    (action, [point]), _ = call_action.call_args_list[0]
    assert (action, point.x, point.y) == ("getImagePosFromWCS", "187.5", "-30.5")
    assert [c.args for c in call_action.call_args_list[1:]] == [("setOffsetCenter", 5, 6), ("toggleOffsetCoord",)]


@pytest.mark.parametrize(
    "enabled,state,center,error",
    [
        (True, offset_state(isValidWcs=False), None, "valid WCS"),
        (True, offset_state(isPVImage=True), None, "not available for PV"),
        (True, offset_state(isSwappedZ=True), None, "not available for PV"),
        (True, offset_state(isUVImage=True), None, "not available for PV"),
        (False, offset_state(isOffsetCoord=True), (1, 2), "only be given when offset coordinates are enabled"),
        (True, offset_state(), (1, "2deg"), "Cannot mix"),
        (True, offset_state(), (float("nan"), 2), "is not a finite number"),
        (True, offset_state(), (None, 5), "needs both x and y"),
        (True, offset_state(), (None, "10deg"), "needs both x and y"),
    ],
)
def test_set_offset_coordinates_invalid(image, session_get_value, call_action, enabled, state, center, error):
    session_get_value.return_value = state
    with pytest.raises(CartaValidationFailed, match=error):
        image.set_offset_coordinates(enabled, *(center or ()))
    call_action.assert_not_called()


def test_set_offset_coordinates_refused_center(image, session_get_value, call_action):
    session_get_value.return_value = offset_state()
    call_action.return_value = False
    with pytest.raises(CartaActionFailed, match="did not accept the offset center"):
        image.set_offset_coordinates(True, 1, 2)
    call_action.assert_called_once_with("setOffsetCenter", 1, 2)


@pytest.mark.parametrize(
    "offset,expected",
    [
        ({"isOffsetCoord": True, "offsetCenter": {"x": 3, "y": 4.5}}, (3, 4.5)),
        ({"isOffsetCoord": False, "offsetCenter": {"x": 3, "y": 4.5}}, None),
        ({"isOffsetCoord": False, "offsetCenter": None}, None),
    ],
)
def test_offset_coordinates_and_center(image, session_get_value, get_value, offset, expected):
    session_get_value.return_value = offset
    get_value.return_value = offset["isOffsetCoord"]
    assert image.offset_center == expected
    session_get_value.assert_called_once_with("frameMap[0]", return_path=["isOffsetCoord", "offsetCenter?"])
    assert image.offset_coordinates is offset["isOffsetCoord"]
    get_value.assert_called_once_with("isOffsetCoord")


def test_restoring_beam(image, get_value):
    get_value.return_value = {"major": 0.5, "minor": 0.25, "position_angle": -30.0}
    assert image.restoring_beam == RestoringBeam(major=0.5, minor=0.25, position_angle=-30.0)
    get_value.assert_called_with(
        "beamProperties", return_path={"major": "majorAxis", "minor": "minorAxis", "position_angle": "angle"}
    )


def test_restoring_beam_is_none_without_beam(image, get_value):
    get_value.side_effect = NULL_RESPONSE
    assert image.restoring_beam is None


@pytest.mark.parametrize("frequency", [230.538e9, None])
def test_rest_frequency(image, get_value, frequency):
    get_value.side_effect = values({"restFreqStore.restFreqInHz": frequency})
    assert image.rest_frequency == frequency


def test_polarization_is_none_without_polarization_axis(image, get_value):
    get_value.side_effect = values({"requiredPolarization": None})
    assert image.polarization is None


@pytest.mark.parametrize(
    "spectral_type,spectral_unit,expected",
    [("VRAD", "km/s", (ST.VRAD, SU.KMS)), ("CHANNEL", "", (ST.CHANNEL, None)), (None, None, None)],
)
def test_spectral_coordinate(image, get_value, spectral_type, spectral_unit, expected):
    get_value.side_effect = values({"spectralType": spectral_type, "spectralUnit": spectral_unit})
    assert image.spectral_coordinate == expected


@pytest.mark.parametrize("value,expected", [("LSRK", SS.LSRK), (None, None)])
def test_spectral_system(image, get_value, value, expected):
    get_value.return_value = value
    assert image.spectral_system is expected


@pytest.mark.parametrize("kind", ["spatial", "spectral", "raster_scaling"])
@pytest.mark.parametrize(
    "own_reference,session_reference,matched,is_reference",
    [(5, 5, True, False), (None, 0, True, True), (None, 5, False, False), (None, None, False, False)],
)
def test_matching_and_reference(image, session, mocker, kind, own_reference, session_reference, matched, is_reference):
    field = {
        "spatial": "spatialReference",
        "spectral": "spectralReference",
        "raster_scaling": "rasterScalingReference",
    }[kind]
    mocker.patch.object(
        image,
        "get_value",
        side_effect=values({(field, "frameInfo.fileId"): NULL_RESPONSE if own_reference is None else own_reference}),
    )
    mocker.patch.object(
        session,
        "get_value",
        side_effect=values(
            {(field, "frameInfo.fileId"): NULL_RESPONSE if session_reference is None else session_reference}
        ),
    )
    assert getattr(image, f"{kind}_matching") is matched
    assert getattr(image, f"is_{kind}_reference") is is_reference
    reference = getattr(session, f"{kind}_reference")
    assert (reference.image_id if reference else None) == session_reference


def test_reference_reads_raise_for_other_errors(session, mocker):
    mocker.patch.object(
        session, "get_value", side_effect=CartaActionFailed("x", frontend_message="Missing target object")
    )
    with pytest.raises(CartaActionFailed, match="x"):
        session.spatial_reference


def test_center_and_view_bounds(image, get_value):
    get_value.side_effect = values(
        {"center": {"x": 10.5, "y": 20}, "requiredFrameView": {"xMin": 1, "xMax": 9, "yMin": 2, "yMax": 8, "mip": 1}}
    )
    assert image.center == (10.5, 20)
    bounds = image.view_bounds
    assert bounds == (1, 9, 2, 8)
    assert (bounds.x_min, bounds.y_max) == (1, 8)


@pytest.mark.parametrize("reference_zoom,expected", [(None, 2.0), (4.0, 4.0)])
def test_zoom_level(image, get_value, reference_zoom, expected):
    get_value.side_effect = values(
        {
            ("spatialReference", "zoomLevel"): NULL_RESPONSE if reference_zoom is None else reference_zoom,
            "zoomLevel": 2.0,
        }
    )
    assert image.zoom_level == expected


# CHANNELS BY VELOCITY OR FREQUENCY

SPECTRAL_PATHS = [
    "frameInfo.fileInfoExtended.depth",
    "channelValues",
    "spectralType",
    "spectralUnit",
    "spectralSystem",
    "restFreqStore.restFreqInHz?",
    "spectral",
]


def spectral_state(values=(10.0, 5.0, 0.0, -5.0), spectral_type="VRAD", unit="km/s", system="LSRK", rest=230.538e9):
    return {
        "frameInfo.fileInfoExtended.depth": len(values),
        "channelValues": list(values),
        "spectralType": spectral_type,
        "spectralUnit": unit,
        "spectralSystem": system,
        "restFreqStore.restFreqInHz": rest,
        "spectral": 3,
    }


def test_spectral_axis(image, session_get_value):
    session_get_value.side_effect = [spectral_state()]
    axis = image.spectral_axis
    session_get_value.assert_called_with("frameMap[0]", return_path=SPECTRAL_PATHS)
    assert axis == ((10.0, 5.0, 0.0, -5.0), ST.VRAD, SU.KMS, SS.LSRK, 230.538e9)
    assert axis.spectral_type == ST.VRAD and axis.unit == SU.KMS and axis.system == SS.LSRK


def test_spectral_axis_channel_coordinate(image, session_get_value):
    session_get_value.side_effect = [spectral_state((0, 1, 2), "CHANNEL", "", "", None)]
    assert image.spectral_axis == ((0, 1, 2), ST.CHANNEL, None, None, None)


def test_spectral_axis_native_coordinate(image, session_get_value):
    # A spectral type which CARTA cannot convert: the values are those of the file, in its unit.
    session_get_value.side_effect = [spectral_state((1.0, 2.0), None, None, "", None)]
    assert image.spectral_axis == ((1.0, 2.0), None, None, None, None)


def test_spectral_axis_without_a_spectral_axis(image, session_get_value):
    # A cube whose third axis has no spectral type: the values are the channel indices.
    session_get_value.side_effect = [spectral_state((0, 1, 2), None, None, "", None)]
    assert image.spectral_axis == ((0, 1, 2), None, None, None, None)


def test_spectral_axis_without_values_for_some_channels(image, session_get_value):
    # AST gives the lowest float for a channel without a value, for example a frequency below zero.
    session_get_value.side_effect = [spectral_state((0.667, 1.0, 2.0, -1.7976931348623157e308), "WAVE", "m")]
    assert image.spectral_axis.values == (0.667, 1.0, 2.0, None)


def test_spectral_axis_is_none_for_one_channel(image, session_get_value):
    session_get_value.side_effect = [spectral_state((), None, None, "", None) | {"frameInfo.fileInfoExtended.depth": 1}]
    assert image.spectral_axis is None


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"velocity": "5 km/s"}, 1),
        ({"velocity": 1.0}, 2),
        ({"velocity": "-4000 m/s"}, 3),
        (with_units(lambda u: {"velocity": 7.6 * u.km / u.s}), 0),
        ({"frequency": "230.538 GHz"}, 2),
        (with_units(lambda u: {"frequency": 230.538e9 * (1 - 5e3 / 299792458.0) * u.Hz}), 1),
    ],
)
def test_find_channel(image, mocker, kwargs, expected):
    from carta.spectral import SpectralAxis

    mocker.patch.object(
        image,
        "_spectral_axis",
        return_value=(SpectralAxis((10.0, 5.0, 0.0, -5.0), ST.VRAD, SU.KMS, SS.LSRK, 230.538e9), None),
    )
    assert image.find_channel(**kwargs) == expected


@pytest.mark.parametrize("frequency,hint", [(230.538, True), ("230.538 Hz", False)])
def test_find_channel_hints_at_ghz_only_for_a_plain_number(image, mocker, frequency, hint):
    from carta.spectral import SpectralAxis

    mocker.patch.object(
        image,
        "_spectral_axis",
        return_value=(SpectralAxis((10.0, 5.0, 0.0, -5.0), ST.VRAD, SU.KMS, SS.LSRK, 230.538e9), None),
    )
    with pytest.raises(CartaValidationFailed) as e:
        image.find_channel(frequency=frequency)
    assert ("if 230.538 is in GHz" in str(e.value)) == hint


@pytest.mark.parametrize("kwargs", [{}, {"velocity": "5 km/s", "frequency": "230 GHz"}])
def test_find_channel_needs_one_value(image, kwargs):
    with pytest.raises(CartaValidationFailed, match="exactly one of velocity and frequency"):
        image.find_channel(**kwargs)


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"velocity": "5 GHz"}, "velocity"),
        ({"velocity": True}, "velocity"),
        ({"frequency": "5 km/s"}, "frequency"),
        (with_units(lambda u: {"frequency": 5 * u.km / u.s}), "frequency"),
    ],
)
def test_find_channel_rejects_wrong_units(image, kwargs, error):
    with pytest.raises(CartaValidationFailed, match=error):
        image.find_channel(**kwargs)


@pytest.mark.parametrize("spectral", [1, 2])
def test_spectral_axis_is_none_for_permuted_axes(image, session_get_value, spectral):
    # In a FREQ-RA-DEC cube or a position-velocity cube, the channels are not along the spectral axis.
    session_get_value.side_effect = [spectral_state((1.0, 0.9), "FREQ", "GHz") | {"spectral": spectral}]
    assert image.spectral_axis is None


def test_spectral_axis_of_a_cube_without_a_spectral_axis(image, session_get_value):
    session_get_value.side_effect = [spectral_state((0, 1, 2), None, None, "", None) | {"spectral": 0}]
    assert image.spectral_axis == ((0, 1, 2), None, None, None, None)


@pytest.mark.parametrize(
    "change,error",
    [
        ({"frameInfo.fileInfoExtended.depth": 1, "channelValues": []}, "only one channel"),
        ({"spectral": 1}, "not along its spectral axis"),
    ],
)
def test_find_channel_without_spectral_axis(image, session_get_value, change, error):
    session_get_value.side_effect = [spectral_state() | change]
    with pytest.raises(CartaValidationFailed, match=error):
        image.find_channel(velocity="5 km/s")


@pytest.mark.parametrize("spectral_type", ["CHANNEL", None])
def test_find_channel_without_convertible_spectral_axis(image, session_get_value, property_, spectral_type):
    session_get_value.side_effect = [spectral_state((0, 1, 2), spectral_type, None, "", None)]
    property_("spectral_coordinate_types_supported", set())
    with pytest.raises(CartaValidationFailed, match="no spectral axis which CARTA can convert"):
        image.find_channel(velocity="5 km/s")


def test_find_channel_suggests_another_coordinate(image, session_get_value, property_):
    # An image which shows its channel indices, but can show velocities.
    session_get_value.side_effect = [spectral_state((0, 1, 2), "CHANNEL", None, "LSRK")]
    property_("spectral_coordinate_types_supported", {ST.VRAD, ST.FREQ})
    with pytest.raises(CartaValidationFailed, match="set_spectral_coordinate"):
        image.find_channel(velocity="5 km/s")


@pytest.mark.parametrize("recursive", [True, False])
def test_set_channel_by_velocity(image, property_, call_action, mocker, recursive):
    depth = property_("depth", 4)
    find_channel = mocker.patch.object(image, "find_channel", return_value=3)
    assert image.set_channel(velocity="-5 km/s", recursive=recursive) == 3
    find_channel.assert_called_with(velocity="-5 km/s", frequency=None)
    call_action.assert_called_with("setChannel", 3, recursive)
    # Without a channel index, the number of channels is not read.
    depth.assert_not_called()


def test_set_channel_by_frequency(image, property_, call_action, mocker):
    property_("depth", 4)
    find_channel = mocker.patch.object(image, "find_channel", return_value=1)
    assert image.set_channel(frequency="230.5 GHz") == 1
    find_channel.assert_called_with(velocity=None, frequency="230.5 GHz")
    call_action.assert_called_with("setChannel", 1, True)


def test_set_channel_returns_the_channel(image, property_, call_action):
    property_("depth", 20)
    assert image.set_channel(7) == 7
    channel = image.set_channel(7.0)
    assert channel == 7 and isinstance(channel, int)
    call_action.assert_called_with("setChannel", 7, True)


@pytest.mark.parametrize(
    "args,kwargs,error",
    [
        ([], {}, "not none"),
        ([2], {"velocity": "5 km/s"}, "not channel and velocity"),
        ([], {"velocity": "5 km/s", "frequency": "230 GHz"}, "not velocity and frequency"),
    ],
)
def test_set_channel_needs_one_value(image, property_, call_action, args, kwargs, error):
    property_("depth", 20)
    with pytest.raises(CartaValidationFailed, match=error):
        image.set_channel(*args, **kwargs)
    call_action.assert_not_called()


def test_set_channel_does_not_set_a_channel_it_cannot_find(image, property_, call_action, session_get_value):
    property_("depth", 4)
    session_get_value.side_effect = [spectral_state()]
    with pytest.raises(CartaValidationFailed, match="outside the spectral axis"):
        image.set_channel(velocity="100 km/s")
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "value,expected_unit,expected_value",
    [
        (230.538e9, FU.GHZ, 230.538),
        ("230.538 GHz", FU.GHZ, 230.538),
        ("1420.4 MHz", FU.GHZ, 1.4204),
        ("500 MHz", FU.MHZ, 500),
        (2500, FU.KHZ, 2.5),
        (5, FU.HZ, 5),
    ],
)
def test_set_rest_frequency(mocker, image, call_action, value, expected_unit, expected_value):
    image.set_rest_frequency(value)
    assert call_action.call_args_list[0] == mocker.call("restFreqStore.setCustomUnit", expected_unit)
    assert call_action.call_args_list[1].args[0] == "restFreqStore.setCustomVal"
    assert call_action.call_args_list[1].args[1] == pytest.approx(expected_value)


@pytest.mark.parametrize("value", [0, -1, "-1 GHz", "230 km/s"])
def test_set_rest_frequency_invalid(image, call_action, value):
    with pytest.raises(CartaValidationFailed):
        image.set_rest_frequency(value)
    call_action.assert_not_called()


def test_set_rest_frequency_has_no_unit_parameter(image, call_action):
    with pytest.raises(TypeError):
        image.set_rest_frequency(230.538, FU.GHZ)
    call_action.assert_not_called()


def test_reset_rest_frequency(image, call_action):
    image.reset_rest_frequency()
    call_action.assert_called_with("restFreqStore.restoreDefaults")


def test_cached_values_cannot_be_changed_through_the_returned_objects(image, mocker):
    values = {
        "frameInfo.fileInfoExtended.width": 4,
        "frameInfo.fileInfoExtended.height": 3,
        "frameInfo.fileInfoExtended.depth": 2,
        "frameInfo.fileInfoExtended.stokes": 1,
        "frameInfo.fileInfoExtended.dimensions": 3,
        "polarizations": [1],
        "spectralSystemsSupported": ["LSRK"],
        "spectralCoordsSupported": {"Frequency (Hz)": {"type": "FREQ", "unit": "Hz"}},
        "frameInfo.fileInfoExtended.headerEntries": [{"name": "OBJECT", "value": "M1", "entryType": 0}],
    }
    get_value = mocker.patch.object(image, "get_value", side_effect=lambda path: values[path])

    assert image.shape == (2, 3, 4)
    assert isinstance(image.polarizations, tuple)
    assert isinstance(image.spectral_systems_supported, frozenset)
    assert isinstance(image.spectral_coordinate_types_supported, frozenset)

    header = image.header
    header["OBJECT"] = "changed"
    assert image.header["OBJECT"] == "M1"
    assert image.header is not image.header

    calls = get_value.call_count
    image.shape, image.polarizations, image.header
    assert get_value.call_count == calls
