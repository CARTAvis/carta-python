import math

import pytest

from carta.constants import RegionType, SpatialAxis, TextPosition
from carta.image import Image
from carta.scale_bar import ScaleBar, ScaleBarLength, _length_arcsec
from carta.session import Session
from carta.util import CartaBadID, CartaValidationFailed
from tests.helpers import with_units

LINE, TEXT = RegionType.ANNLINE, RegionType.ANNTEXT


def geometry(**values):
    """A view of 160 x 80 image pixels inside a 100 x 100 image, at zoom 2."""
    state = {
        "isValidWcs": True,
        "isPVImage": False,
        "isSwappedZ": False,
        "isUVImage": False,
        "zoomLevel": 2.0,
        "aspectRatio": 1,
        "requiredFrameView": {"xMin": -30.5, "xMax": 129.5, "yMin": 9.5, "yMax": 89.5},
        "frameInfo.fileInfoExtended.width": 100,
        "frameInfo.fileInfoExtended.height": 100,
    }
    state.update(values)
    return state


@pytest.fixture
def frontend(image, mocker):
    """An image which is not spatially matched, with 10 pixels per arcsecond and no regions."""
    mocker.patch.object(Image, "spatial_matching", new_callable=mocker.PropertyMock, return_value=False)
    mocker.patch.object(Session, "device_pixel_ratio", new_callable=mocker.PropertyMock, return_value=1.0)
    mocks = mocker.Mock()
    mocks.geometry = mocker.patch.object(image, "_scale_bar_geometry", return_value=geometry())
    mocks.entries = mocker.patch.object(image, "_region_entries", return_value=[])
    mocks.pixels = mocker.patch.object(
        image, "from_angular_size", side_effect=lambda size, axis: float(size.removesuffix("arcsec")) * 10
    )
    mocks.add_line = mocker.patch.object(image.regions, "add_line")
    mocks.add_text = mocker.patch.object(image.regions, "add_text")
    return mocks


# LENGTHS


@pytest.mark.parametrize(
    "length,distance,arcsec,label",
    [
        ("1arcsec", None, 1, '1"'),
        ("1ARCSEC", None, 1, '1"'),
        ("0.5 arcmin", None, 30, "0.5'"),
        (with_units(lambda u: 2 * u.arcsec), None, 2, '2"'),
        ("100 au", "100 pc", 1, "100 au"),
        ("100au", "0.1 kpc", 1, "100 au"),
        ("0.01 pc", 2062.6480624709636, 1, "0.01 pc"),
        (with_units(lambda u: 50 * u.au), with_units(lambda u: 100 * u.pc), 0.5, "50 AU"),
        # The label keeps the unit of the length.
        ("50 mas", None, 0.05, "50 mas"),
        ("100uas", None, 1e-4, "100 µas"),
        ("2deg", None, 7200, "2°"),
        (with_units(lambda u: 1 * u.arcmin), None, 60, "1'"),
        (with_units(lambda u: 50 * u.mas), None, 0.05, "50 mas"),
        (with_units(lambda u: 0.5 * u.deg), None, 1800, "0.5°"),
    ],
)
def test_length(length, distance, arcsec, label):
    value, default_label = _length_arcsec(length, distance)
    assert value == pytest.approx(arcsec)
    assert default_label == label


@pytest.mark.parametrize(
    "length,distance,error",
    [
        ("100 au", None, "needs a distance"),
        ("1arcsec", "100 pc", "only used with a physical length"),
        ("100 au", "0 pc", "must be a positive"),
        ("0arcsec", None, "must be a positive"),
        ("1e400 au", "100 pc", "'1e400 au' is not finite"),
        ("100 au", "1e400 pc", "'1e400 pc' is not finite"),
        (with_units(lambda u: [1, 2] * u.arcsec), None, "is not an angle"),
        (with_units(lambda u: [100, 200] * u.au), "100 pc", "is not an angle"),
    ],
)
def test_length_invalid(length, distance, error):
    with pytest.raises(CartaValidationFailed, match=error):
        _length_arcsec(length, distance)


def test_add_scale_bar_options_are_keyword_only(image, frontend):
    with pytest.raises(TypeError, match="takes at most 1 positional argument but 2 were given"):
        image.add_scale_bar('1"', "top-left")


@pytest.mark.parametrize("length", [10, "10", "10 m", None, "1 ARCSECS", with_units(lambda u: [1, 2] * u.arcsec)])
def test_add_scale_bar_refuses_length_without_unit(image, frontend, length):
    with pytest.raises(CartaValidationFailed):
        image.add_scale_bar(length)
    frontend.add_line.assert_not_called()


# DRAWING


@pytest.mark.parametrize(
    "corner,start,end",
    [
        # The visible part of the image is x -0.5..99.5 and y 9.5..89.5, with margins of 5 and 4 pixels.
        ("bottom-left", (4.5, 13.5), (24.5, 13.5)),
        ("bottom-right", (74.5, 13.5), (94.5, 13.5)),
        # At the top, the line is below the label: 1.3 * 20 screen pixels at zoom 2 are 13 image pixels.
        ("top-left", (4.5, 72.5), (24.5, 72.5)),
        ("top-right", (74.5, 72.5), (94.5, 72.5)),
    ],
)
def test_add_scale_bar(image, frontend, corner, start, end):
    bar = image.add_scale_bar("2arcsec", corner=corner)
    assert bar == ScaleBar(image, 1)
    frontend.pixels.assert_called_once_with("2arcsec", SpatialAxis.X)
    frontend.add_line.assert_called_once_with(
        pytest.approx(start), pytest.approx(end), annotation=True, name="Scale bar 1"
    )
    (center, box, label), kwargs = frontend.add_text.call_args
    assert center == pytest.approx(((start[0] + end[0]) / 2, start[1]))
    assert box == pytest.approx((2 * 20, 2 * 1.3 * 20))
    assert (label, kwargs) == ('2"', {"name": "Scale bar 1"})
    text = frontend.add_text.return_value
    text.set_text_position.assert_called_once_with(TextPosition.TOP)
    text.set_font.assert_called_once_with(font_size=20)
    # Locked regions are drawn with less opacity, so the scale bar is not locked.
    text.lock.assert_not_called()
    frontend.add_line.return_value.lock.assert_not_called()


@pytest.mark.parametrize(
    "corner,y",
    [
        ("bottom-left", 13.5),
        # The label is 1.3 * 20 CSS pixels high, which is 26 image pixels at zoom 2 with a device pixel ratio of 2.
        ("top-left", 89.5 - 4 - 26),
    ],
)
def test_add_scale_bar_high_resolution(image, frontend, mocker, corner, y):
    mocker.patch.object(Session, "device_pixel_ratio", new_callable=mocker.PropertyMock, return_value=2.0)
    image.add_scale_bar("2arcsec", corner=corner)
    (start, end), _ = frontend.add_line.call_args
    assert (start[1], end[1]) == pytest.approx((y, y))
    (_, box, _), _ = frontend.add_text.call_args
    assert box == pytest.approx((2 * 20 * 2, 2 * 1.3 * 20 * 2))


def test_add_scale_bar_text_box_for_aspect_ratio_and_lines(image, frontend):
    frontend.geometry.return_value = geometry(aspectRatio=2)
    image.add_scale_bar("2arcsec", label="2 arcsec\nlong line", font_size=10, corner="top-left")
    (start, _), _ = frontend.add_line.call_args
    # Two lines of label: (2 + 0.3) * 10 CSS pixels are 11.5 image pixels at zoom 2.
    assert start[1] == pytest.approx(89.5 - 4 - 11.5)
    (_, box, _), _ = frontend.add_text.call_args
    assert box == pytest.approx((9 * 10 / 2, 2 * 2.3 * 10))


def test_add_scale_bar_style_and_label(image, frontend, mocker):
    mocker.patch.object(Session, "device_pixel_ratio", new_callable=mocker.PropertyMock, return_value=2.0)
    image.add_scale_bar("100 au", label="100 AU at 100 pc", distance="100 pc", color="red", line_width=3, font_size=10)
    line, text = frontend.add_line.return_value, frontend.add_text.return_value
    line.set_color.assert_called_once_with("red")
    line.set_line_style.assert_called_once_with(line_width=3)
    text.set_color.assert_called_once_with("red")
    text.set_font.assert_called_once_with(font_size=10)
    (_, box, label), _ = frontend.add_text.call_args
    assert label == "100 AU at 100 pc"
    # The box is in device pixels.
    assert box == pytest.approx((16 * 10 * 2, 2 * 1.3 * 10 * 2))


def test_add_scale_bar_numbers(image, frontend):
    frontend.entries.return_value = [
        {"regionId": 0, "regionType": RegionType.POINT, "name": ""},
        {"regionId": 1, "regionType": LINE, "name": "Scale bar 2"},
        {"regionId": 2, "regionType": TEXT, "name": "Scale bar 7"},
    ]
    assert image.add_scale_bar("1arcsec") == ScaleBar(image, 8)
    assert frontend.add_line.call_args.kwargs["name"] == "Scale bar 8"


@pytest.mark.parametrize(
    "state,error",
    [
        (geometry(isValidWcs=False), "valid WCS"),
        (geometry(isPVImage=True), "not available for PV"),
        (geometry(isSwappedZ=True), "not available for PV"),
        (geometry(isUVImage=True), "not available for PV"),
        (geometry(requiredFrameView={"xMin": 200, "xMax": 300, "yMin": 0, "yMax": 50}), "does not show the image"),
        (geometry(zoomLevel=0), "has not been drawn yet"),
        # The label is 26 image pixels high at zoom 1, more than the 20 pixels between the margins.
        (
            geometry(zoomLevel=1, requiredFrameView={"xMin": 0, "xMax": 50, "yMin": 0, "yMax": 22}),
            "label .* does not fit",
        ),
    ],
)
def test_add_scale_bar_refused(image, frontend, state, error):
    frontend.geometry.return_value = state
    with pytest.raises(CartaValidationFailed, match=error):
        image.add_scale_bar("1arcsec")
    frontend.add_line.assert_not_called()


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"line_width": float("nan")}, "nan is not a finite number"),
        ({"font_size": float("inf")}, "inf is not a finite number"),
        ({"font_size": True}, "but a number was expected"),
        ({"distance": float("inf")}, "inf is not finite"),
        ({"line_width": 10.5}, "greater than upper bound"),
        ({"line_width": 0.4}, "smaller than lower bound"),
        ({"font_size": 101}, "greater than upper bound"),
    ],
)
def test_add_scale_bar_refuses_style(image, frontend, kwargs, error):
    with pytest.raises(CartaValidationFailed, match=error):
        image.add_scale_bar("1arcsec", **kwargs)
    frontend.add_line.assert_not_called()


def test_add_scale_bar_too_long(image, frontend):
    # 10 arcsec are 100 pixels, more than the 90 pixels between the margins.
    with pytest.raises(CartaValidationFailed, match="does not fit"):
        image.add_scale_bar("10arcsec")
    frontend.add_line.assert_not_called()


def test_add_scale_bar_without_pixel_scale(image, frontend):
    frontend.pixels.side_effect = None
    frontend.pixels.return_value = None
    with pytest.raises(CartaValidationFailed, match="no pixel scale"):
        image.add_scale_bar("1arcsec")


@pytest.mark.parametrize("failing", ["add_text", "set_font", "cleanup"])
def test_add_scale_bar_deletes_what_it_created_if_it_fails(image, frontend, mocker, failing):
    created = []

    def region_entries():
        return [{"regionId": i + 1, "regionType": t, "name": "Scale bar 1"} for i, t in enumerate(created)]

    frontend.entries.side_effect = region_entries
    frontend.add_line.side_effect = lambda *a, **k: created.append(LINE) or mocker.Mock()

    def add_text(*args, **kwargs):
        created.append(TEXT)
        if failing == "add_text":
            raise RuntimeError("set_text failed")
        text = mocker.Mock()
        text.set_font.side_effect = RuntimeError("set_font failed")
        return text

    frontend.add_text.side_effect = add_text
    delete = mocker.patch("carta.region.Region.delete")
    if failing == "cleanup":
        delete.side_effect = CartaBadID("gone")
    with pytest.raises(RuntimeError, match="failed"):
        image.add_scale_bar("1arcsec")
    # Both annotations, found by their name, are deleted, and an error while deleting does not hide the first one.
    assert delete.call_count == (1 if failing == "cleanup" else 2)


def test_add_scale_bar_on_a_matched_image_uses_the_spatial_reference(image, frontend, mocker):
    mocker.patch.object(Image, "spatial_matching", new_callable=mocker.PropertyMock, return_value=True)
    mocker.patch.object(Image, "is_spatial_reference", new_callable=mocker.PropertyMock, return_value=False)
    reference = Image(image.session, 5)
    mocker.patch.object(Session, "spatial_reference", new_callable=mocker.PropertyMock, return_value=reference)
    reference_geometry = mocker.patch.object(reference, "_scale_bar_geometry", return_value=geometry())
    reference_pixels = mocker.patch.object(reference, "from_angular_size", return_value=5.0)
    image.add_scale_bar("1arcsec")
    reference_geometry.assert_called_once_with()
    reference_pixels.assert_called_once_with("1arcsec", SpatialAxis.X)
    frontend.geometry.assert_not_called()
    # The regions are added to the image's region set, which the frontend shares with the reference.
    frontend.add_line.assert_called_once()


# LISTING


def entries(*items):
    """Region entries after the cursor region, which has ID 0."""
    cursor = {"regionId": 0, "regionType": RegionType.POINT, "name": ""}
    return [cursor] + [{"regionId": i, "regionType": t, "name": n} for i, (t, n) in enumerate(items, 1)]


def test_scale_bars_lists_complete_pairs(image, frontend):
    frontend.entries.return_value = entries(
        (LINE, "Scale bar 1"),
        (TEXT, "Scale bar 1"),
        (LINE, "Scale bar 2"),
        (TEXT, "Scale bar 3"),
        (TEXT, "Scale bar 4"),
        (TEXT, "Scale bar 4"),
        (LINE, "scale bar 5"),
        (TEXT, "scale bar 5"),
    )
    assert image.scale_bars() == [ScaleBar(image, 1)]


def test_scale_bar_finds_its_regions_by_name(image, frontend):
    frontend.entries.return_value = entries((TEXT, "Scale bar 1"), (LINE, "Scale bar 1"), (LINE, "Scale bar 2"))
    bar = ScaleBar(image, 1)
    assert (bar.line.region_id, bar.text.region_id) == (2, 1)
    assert bar.name == "Scale bar 1"


def test_scale_bar_missing_half(image, frontend, mocker):
    frontend.entries.return_value = entries((LINE, "Scale bar 1"))
    bar = ScaleBar(image, 1)
    with pytest.raises(CartaBadID, match="Scale bar 1 has no text annotation"):
        bar.label
    delete = mocker.patch("carta.region.Region.delete")
    bar.delete()
    delete.assert_called_once_with()


def test_scale_bar_length(image, frontend, mocker):
    frontend.entries.return_value = entries((LINE, "Scale bar 1"), (TEXT, "Scale bar 1"))
    mocker.patch(
        "carta.region.LineRegion.endpoints", new_callable=mocker.PropertyMock, return_value=[(4, 4), (9.0000001, 4)]
    )
    assert ScaleBar(image, 1).length == '0.5"'
    frontend.pixels.assert_called_with("1arcsec", SpatialAxis.X)


def test_scale_bar_label_and_endpoints(image, frontend, mocker):
    frontend.entries.return_value = entries((LINE, "Scale bar 1"), (TEXT, "Scale bar 1"))
    mocker.patch("carta.region.TextAnnotation.text", new_callable=mocker.PropertyMock, return_value='1"')
    mocker.patch("carta.region.LineRegion.endpoints", new_callable=mocker.PropertyMock, return_value=[(4, 4), (14, 4)])
    bar = ScaleBar(image, 1)
    assert (bar.label, bar.endpoints) == ('1"', [(4, 4), (14, 4)])


@pytest.mark.parametrize("items,deleted", [(((LINE, "Scale bar 1"), (TEXT, "Scale bar 1")), 2), ((), 0)])
def test_scale_bar_delete(image, frontend, mocker, items, deleted):
    frontend.entries.return_value = entries(*items)
    delete = mocker.patch("carta.region.Region.delete")
    ScaleBar(image, 1).delete()
    assert delete.call_count == deleted


def test_scale_bar_length_without_pixel_scale(image, frontend, mocker):
    frontend.entries.return_value = entries((LINE, "Scale bar 1"), (TEXT, "Scale bar 1"))
    mocker.patch("carta.region.LineRegion.endpoints", new_callable=mocker.PropertyMock, return_value=[(4, 4), (9, 4)])
    frontend.pixels.side_effect = None
    frontend.pixels.return_value = None
    with pytest.raises(CartaValidationFailed, match="no pixel scale"):
        ScaleBar(image, 1).length


def test_scale_bar_equality(image, session):
    assert ScaleBar(image, 1) == ScaleBar(Image(session, 0), 1)
    assert ScaleBar(image, 1) != ScaleBar(image, 2)
    assert ScaleBar(image, 1) != ScaleBar(Image(session, 3), 1)
    assert ScaleBar(image, 1) != "Scale bar 1"


# REQUESTS


def test_region_entries_request(image, mocker):
    get_value = mocker.patch.object(image.session, "get_value", return_value=[])
    assert image._region_entries() == []
    get_value.assert_called_once_with("frameMap[0].regionSet.regions", return_path=["regionId", "regionType", "name"])


def test_scale_bar_geometry_request(image, mocker):
    get_value = mocker.patch.object(image.session, "get_value", return_value=geometry())
    assert image._scale_bar_geometry() == geometry()
    (path,), kwargs = get_value.call_args
    assert path == "frameMap[0]"
    assert set(kwargs["return_path"]) == set(geometry())


@pytest.mark.parametrize(
    "length",
    [
        with_units(lambda u: math.nan * u.arcsec),
        with_units(lambda u: math.inf * u.deg),
        with_units(lambda u: math.nan * u.au),
        with_units(lambda u: -math.inf * u.pc),
    ],
)
def test_scale_bar_length_refuses_quantities_which_are_not_finite(length):
    with pytest.raises(ValueError, match="is not finite"):
        ScaleBarLength().validate(length, None)
