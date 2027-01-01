import os
import base64
import struct
import zlib

import pytest

from carta.export import ExportResult, png_dpi, png_size, png_with_dpi, pixels_from_cm
from carta.util import CartaActionFailed, CartaBadResponse, CartaTimeout, CartaValidationFailed


def make_png(width, height):
    """A minimal valid PNG with one grey pixel per row."""

    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def data_url(png):
    return "data:image/png;base64," + base64.b64encode(png).decode()


def test_png_size():
    assert png_size(make_png(30, 20)) == (30, 20)


def test_png_with_dpi_round_trip():
    png = make_png(3, 2)
    with_dpi = png_with_dpi(png, 300)
    assert png_dpi(with_dpi) == pytest.approx(300, rel=1e-3)
    assert png_size(with_dpi) == (3, 2)
    # A second resolution replaces the first one.
    again = png_with_dpi(with_dpi, 72)
    assert png_dpi(again) == pytest.approx(72, rel=1e-3)
    assert again.count(b"pHYs") == 1


def test_png_without_dpi():
    assert png_dpi(make_png(1, 1)) is None


def _chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)


@pytest.mark.parametrize(
    "read, kind, payload",
    [
        (png_size, b"IHDR", b"\x00" * 7),
        (png_dpi, b"pHYs", b"\x00" * 8),
    ],
)
def test_png_chunk_with_a_wrong_length(read, kind, payload):
    # The checksum is valid, so only the length shows that the chunk is damaged.
    png = make_png(1, 1)
    if kind == b"IHDR":
        png = png[:8] + _chunk(kind, payload) + png[8 + 25 :]
    else:
        png = png[:33] + _chunk(kind, payload) + png[33:]
    with pytest.raises(ValueError, match=f"the {kind!r} chunk has {len(payload)} bytes instead of"):
        read(png)


def test_not_a_png():
    with pytest.raises(ValueError, match="not a PNG"):
        png_size(b"GIF89a")


def test_pixels_from_cm():
    assert pixels_from_cm(8.5, 300) == 1004
    assert pixels_from_cm(2.54, 100) == 100


def test_export_result_size_cm():
    assert ExportResult("a.png", 1004, 502, 1, 2, 300).size_cm == pytest.approx((8.5, 4.25), rel=1e-2)
    assert ExportResult("a.png", 10, 10, 1, 1).size_cm is None


class FakeFrontend:
    """Pretends to be the frontend for export calls. It sets the size, waits for the drawing and restores the view by itself."""

    def __init__(self, png, pixel_ratio=1, lowered_ratio=None):
        self.png = png
        self.view = {"data": data_url(png), "pixelRatio": pixel_ratio, "pending": []}
        self.lowered_ratio = lowered_ratio
        # What the frontend raises, if anything
        self.error = None
        # The settings of each export
        self.exports = []
        self.timeouts = []

    def call_action(self, path, settings, timeout, response_expected):
        assert path == "scripting.exportView" and response_expected
        self.exports.append(settings)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return {"scale": min(settings.get("scale", 1), self.lowered_ratio or 10), **self.view}


@pytest.fixture
def frontend(mocker, session):
    def func(*args, headless=True, **kwargs):
        fake = FakeFrontend(*args, **kwargs)
        mocker.patch.object(session, "call_action", side_effect=fake.call_action)
        if headless:
            session._browser = mocker.Mock()
        return fake

    return func


def test_export_png_with_scale(session, frontend, tmp_path):
    fake = frontend(make_png(1000, 800), pixel_ratio=2)
    path = tmp_path / "out.png"

    result = session.export_png(str(path), scale=2, background="white")

    assert path.read_bytes() == fake.png
    assert result == ExportResult(str(path), 1000, 800, 2, 2, None)
    # One request, so that the view does not stay changed if the script ends before the next one.
    assert fake.exports == [{"format": "png", "scale": 2, "background": "white", "timeoutMs": 60000}]


def test_export_png_without_a_path_returns_the_file(session, frontend):
    fake = frontend(make_png(10, 8))
    assert session.export_png() == fake.png
    assert png_dpi(session.export_png(dpi=300)) == pytest.approx(300, rel=1e-3)


@pytest.mark.parametrize(
    "kwargs, size",
    [
        ({"width": 1004, "height": 600}, {"width": 1004, "height": 600}),
        ({"height": 200}, {"height": 200}),
        ({"width_cm": 8.5, "dpi": 300}, {"width": 1004}),
    ],
)
def test_export_png_with_a_size(session, frontend, tmp_path, kwargs, size):
    fake = frontend(make_png(1004, 600))
    session.export_png(tmp_path / "out.png", **kwargs)
    assert fake.exports == [{"format": "png", "scale": 1, "timeoutMs": 60000, **size}]


def test_export_png_with_physical_size_and_dpi(session, frontend, tmp_path):
    frontend(make_png(1004, 803))
    path = tmp_path / "out.png"
    result = session.export_png(str(path), width_cm=8.5, dpi=300, scale=2)
    assert png_dpi(path.read_bytes()) == pytest.approx(300, rel=1e-3)
    assert result.dpi == 300
    assert result.size_cm[0] == pytest.approx(8.5, rel=1e-3)


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"width_cm": 8.5}, "need dpi"),
        ({"width_cm": 8.5, "width": 100, "dpi": 300}, "either in pixels or in centimetres"),
        ({"scale": 0}, "Invalid function parameter"),
        ({"scale": 1.5}, "Invalid function parameter"),
    ],
)
def test_export_png_invalid(session, frontend, tmp_path, kwargs, error):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match=error):
        session.export_png(str(tmp_path / "out.png"), **kwargs)
    assert fake.exports == []


def test_export_png_refuses_size_in_attached_session(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), headless=False)
    with pytest.raises(CartaValidationFailed, match="use scale"):
        session.export_png(str(tmp_path / "out.png"), width=100)
    assert fake.exports == []


def test_export_png_uses_scale_in_attached_session(session, frontend, tmp_path):
    frontend(make_png(2, 2), headless=False)
    result = session.export_png(str(tmp_path / "out.png"), scale=2)
    assert result.scale == 2


def test_export_png_warns_when_the_frontend_lowers_the_scale(session, frontend, tmp_path):
    frontend(make_png(10, 10), lowered_ratio=2)
    with pytest.warns(UserWarning, match="lowered the resolution scale from 4 to 2"):
        result = session.export_png(str(tmp_path / "out.png"), scale=4)
    assert result.scale == 2


def test_export_png_strict_raises_when_the_frontend_lowers_the_scale(session, frontend, tmp_path):
    frontend(make_png(10, 10), lowered_ratio=2)
    path = tmp_path / "out.png"
    with pytest.raises(CartaValidationFailed, match="lowered the resolution scale"):
        session.export_png(str(path), scale=4, strict=True)
    assert not path.exists()


@pytest.mark.parametrize("parameter", ["width", "scale"])
def test_export_png_passes_on_what_the_frontend_refuses(session, frontend, tmp_path, parameter):
    fake = frontend(make_png(1, 1))
    fake.error = CartaValidationFailed("The view would be too small", parameter=parameter)
    with pytest.raises(CartaValidationFailed, match="too small"):
        session.export_png(tmp_path / "out.png", width=1)
    assert not (tmp_path / "out.png").exists()


def test_an_export_keeps_a_file_which_is_made_meanwhile(session, frontend, tmp_path, mocker):
    fake = frontend(make_png(2, 2))
    path = tmp_path / "out.png"
    original = fake.call_action

    def call_action(*args, **kwargs):
        path.write_bytes(b"of another program")
        return original(*args, **kwargs)

    mocker.patch.object(session, "call_action", side_effect=call_action)
    with pytest.raises(CartaValidationFailed, match="already exists") as e:
        session.export_png(path)
    assert e.value.reason == "file_exists"
    assert path.read_bytes() == b"of another program"
    session.export_png(path, overwrite=True)
    assert path.read_bytes() == fake.png


def test_view_size_and_device_pixel_ratio(session, mocker):
    values = {"pixelRatio": 6, "imageRatio": 3, "fullViewWidth": 640, "fullViewHeight": 480}
    mocker.patch.object(session, "get_value", side_effect=values.get)
    assert session.view_size == (640, 480)
    assert session.device_pixel_ratio == 2


def test_set_view_size(session, mocker):
    call_action = mocker.patch.object(session, "call_action")
    session.set_view_size(800, 600)
    call_action.assert_called_once_with("setImageViewDimensions", 800, 600)


def test_the_rendered_view_is_deprecated(session, frontend, tmp_path):
    fake = frontend(make_png(3, 2))
    path = tmp_path / "out.png"
    with pytest.warns(DeprecationWarning, match="use Session.export_png"):
        session.save_rendered_view(str(path), "white")
    with pytest.warns(DeprecationWarning, match="without a path"):
        assert session.rendered_view_data("white") == path.read_bytes() == fake.png
    with pytest.warns(DeprecationWarning, match="without a path"):
        assert session.rendered_view_url() == data_url(fake.png)
    assert [settings.get("background") for settings in fake.exports] == ["white", "white", None]


@pytest.fixture
def channel_image(mocker, image, frontend):
    mocker.patch("carta.image.Image.depth", new_callable=mocker.PropertyMock, return_value=5)
    return image, frontend(make_png(10, 8))


def test_export_channels(channel_image, tmp_path):
    image, fake = channel_image
    pattern = str(tmp_path / "c{channel:02d}.png")
    results = image.export_channels(pattern, [0, 3], scale=2, width_cm=8.5, dpi=300)

    assert [result.path for result in results] == [pattern.format(channel=0), pattern.format(channel=3)]
    assert all((result.width, result.scale, result.dpi) == (10, 2, 300) for result in results)
    assert png_dpi((tmp_path / "c03.png").read_bytes()) == pytest.approx(300, rel=1e-3)
    # Each request names the image and the channel, so that the frontend shows them for the picture, and then the view from before.
    common = {"format": "png", "scale": 2, "width": 1004, "fileId": 0, "timeoutMs": 60000}
    assert fake.exports == [{**common, "channel": 0}, {**common, "channel": 3}]


def test_export_channels_refuses_two_channels_with_the_same_file(channel_image, tmp_path):
    image, fake = channel_image
    with pytest.raises(CartaValidationFailed, match="the same file"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1, 2, 1], overwrite=True)
    assert fake.exports == []


def test_export_channels_stops_at_the_first_error(channel_image, tmp_path):
    image, fake = channel_image
    fake.error = CartaActionFailed("another image", reason="view_changed")
    with pytest.raises(CartaActionFailed, match="another image"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1, 2])
    assert len(fake.exports) == 1 and not (tmp_path / "c1.png").exists()


def test_export_channels_defaults_to_every_channel(channel_image, tmp_path):
    image, _ = channel_image
    assert len(image.export_channels(str(tmp_path / "c{channel}.png"))) == 5


def test_export_channels_checks_the_size_parameters_before_changing_anything(channel_image, tmp_path):
    image, fake = channel_image
    with pytest.raises(CartaValidationFailed, match="need dpi"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], width_cm=8.5)
    assert fake.exports == []


def test_export_channels_refuses_a_size_in_an_attached_session(channel_image, tmp_path):
    image, fake = channel_image
    image.session._browser = None
    with pytest.raises(CartaValidationFailed, match="use scale"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], width=100)
    assert fake.exports == []


@pytest.mark.parametrize(
    "pattern,channels,error",
    [
        ("same.png", None, "must contain {channel}"),
        ("c{channel}_{other}.png", None, "can only contain the {channel} field"),
        ("c{channel}.png", [5], "has 5 channels"),
        ("c{channel.missing}.png", None, "can only contain the {channel} field"),
        ("c{channel[0]}.png", None, "can only contain the {channel} field"),
    ],
)
def test_export_channels_invalid(channel_image, pattern, channels, error):
    image, fake = channel_image
    with pytest.raises(CartaValidationFailed, match=error):
        image.export_channels(pattern, channels)
    assert fake.exports == []


def test_png_parsing_stops_at_iend():
    png = make_png(2, 2) + b"trailing data"
    assert png_size(png) == (2, 2)


@pytest.mark.parametrize("cut", [10, 20, 40])
def test_truncated_png(cut):
    with pytest.raises(ValueError, match="truncated"):
        png_size(make_png(2, 2)[:cut])


def test_damaged_png():
    png = bytearray(make_png(2, 2))
    png[20] ^= 0xFF
    with pytest.raises(ValueError, match="wrong checksum"):
        png_with_dpi(bytes(png), 300)


def test_export_png_refuses_a_physical_size_below_one_pixel(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="less than one pixel"):
        session.export_png(str(tmp_path / "out.png"), width_cm=0.01, dpi=1)
    assert fake.exports == []


def test_export_png_without_an_image(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    fake.error = CartaActionFailed("no active image", reason="image_not_open")
    with pytest.raises(CartaValidationFailed, match="Open an image"):
        session.export_png(tmp_path / "out.png")
    assert not (tmp_path / "out.png").exists()


def test_export_png_accepts_a_path_object(session, frontend, tmp_path):
    frontend(make_png(4, 3))
    path = tmp_path / "out.png"
    result = session.export_png(path)
    assert path.exists()
    assert result.path == str(path)


def test_export_channels_accepts_a_path_object(channel_image, tmp_path):
    image, _ = channel_image
    results = image.export_channels(tmp_path / "c{channel}.png", [1])
    assert results[0].path == str(tmp_path / "c1.png")


def test_export_png_checks_the_directory_first(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="does not exist"):
        session.export_png(str(tmp_path / "missing" / "out.png"))
    assert fake.exports == []


def test_lowered_scale_warning_points_at_the_caller(session, frontend, tmp_path):
    frontend(make_png(500, 400), lowered_ratio=1)
    with pytest.warns(UserWarning) as record:
        session.export_png(str(tmp_path / "out.png"), scale=2)
    assert record[0].filename == __file__


def test_export_png_refuses_a_directory(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="is a directory"):
        session.export_png(tmp_path)
    assert fake.exports == []


def test_export_png_refuses_a_path_in_bytes(session, frontend, tmp_path):
    class BytesPath:
        def __fspath__(self):
            return bytes(tmp_path / "out.png")

    frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="path in bytes"):
        session.export_png(BytesPath())


def test_export_channels_checks_the_directory_of_every_channel(channel_image, tmp_path):
    image, fake = channel_image
    (tmp_path / "c0").mkdir()
    with pytest.raises(CartaValidationFailed, match="c1.*does not exist"):
        image.export_channels(str(tmp_path / "c{channel}" / "out.png"), [0, 1])
    assert fake.exports == []


def test_export_channels_formats_whole_channel_numbers(channel_image, tmp_path):
    image, _ = channel_image
    results = image.export_channels(str(tmp_path / "c{channel:02d}.png"), [1.0])
    assert results[0].path == str(tmp_path / "c01.png")


def test_export_png_refuses_a_path_ending_with_a_separator(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="is a directory"):
        session.export_png(str(tmp_path / "missing") + os.sep)
    assert fake.exports == []


def test_export_channels_checks_the_channels_before_the_directories(channel_image, tmp_path):
    image, _ = channel_image
    with pytest.raises(CartaValidationFailed, match="has 5 channels"):
        image.export_channels(str(tmp_path / "c{channel}" / "out.png"), [7])


def test_bytes_path_advice_is_kept_inside_none_or():
    from carta.validation import LocalPath, NoneOr

    class BytesPath:
        def __fspath__(self):
            return b"/tmp/chromedriver"

    with pytest.raises(ValueError, match="path in bytes is not accepted"):
        NoneOr(LocalPath()).validate(BytesPath(), None)


def test_export_png_warns_when_not_everything_is_drawn(session, frontend, tmp_path):
    fake = frontend(make_png(10, 10))
    fake.view["pending"] = ["tiles", "contours"]
    with pytest.warns(UserWarning, match="still waiting for: tiles, contours"):
        session.export_png(tmp_path / "out.png")
    assert (tmp_path / "out.png").exists()


def test_export_png_strict_raises_when_not_everything_is_drawn(session, frontend, tmp_path):
    fake = frontend(make_png(10, 10))
    fake.view["pending"] = ["tiles"]
    with pytest.raises(CartaTimeout, match="may be incomplete"):
        session.export_png(tmp_path / "out.png", strict=True)
    assert not (tmp_path / "out.png").exists()


def test_export_png_waits_longer_than_a_request(session, frontend, tmp_path):
    fake = frontend(make_png(10, 10))
    session.export_png(tmp_path / "out.png")
    assert fake.timeouts[0] > session.DRAW_TIMEOUT + session.default_timeout


@pytest.mark.parametrize("view", [None, "done", {}, {"data": "data:,"}, {"data": "data:,", "scale": 1, "pending": []}])
def test_export_png_refuses_a_view_which_cannot_be_read(session, mocker, tmp_path, view):
    mocker.patch.object(session, "call_action", return_value=view)
    with pytest.raises(CartaBadResponse, match="exported view"):
        session.export_png(tmp_path / "out.png")
    assert not (tmp_path / "out.png").exists()


def test_export_warnings_point_to_the_script(channel_image, session, tmp_path):
    image, fake = channel_image
    fake.lowered_ratio = 1
    fake.view["pending"] = ["tiles"]
    with pytest.warns(UserWarning) as direct:
        session.export_png(tmp_path / "out.png", scale=2)
    with pytest.warns(UserWarning) as through_image:
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], scale=2)
    for record in [*direct, *through_image]:
        assert record.filename == __file__
    assert len(direct) == len(through_image) == 2


@pytest.mark.parametrize(
    "uri, error, match",
    [
        ("data:,", CartaValidationFailed, "too large"),
        ("data:image/png;base64,not base64!", CartaBadResponse, "not a PNG image"),
        ("data:image/png;base64," + base64.b64encode(b"not a png").decode(), CartaBadResponse, "not a PNG image"),
        (data_url(make_png(2, 2)[:30]), CartaBadResponse, "truncated"),
    ],
)
def test_export_png_reports_image_data_which_is_not_a_png(session, frontend, tmp_path, uri, error, match):
    fake = frontend(make_png(1, 1))
    fake.view["data"] = uri
    path = tmp_path / "out.png"
    with pytest.raises(error, match=match):
        session.export_png(path, dpi=300)
    assert not path.exists()


SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="800"><text>\u03b1</text></svg>'
PDF = b"%PDF-1.7 a page"


@pytest.mark.parametrize(
    "format, data, written",
    [("svg", SVG, SVG.encode("utf-8")), ("pdf", base64.b64encode(PDF).decode(), PDF)],
)
def test_export_vector_graphics(session, frontend, tmp_path, format, data, written):
    fake = frontend(make_png(1, 1))
    fake.view.update(data=data, width=1000, height=800)
    path = tmp_path / f"out.{format}"
    export = getattr(session, f"export_{format}")

    assert export(path, scale=2, background="white") == ExportResult(str(path), 1000, 800, 1, 2, None)
    assert path.read_bytes() == written
    assert fake.exports == [{"format": format, "scale": 2, "background": "white", "timeoutMs": 60000}]
    with pytest.raises(CartaValidationFailed, match="already exists"):
        export(path)
    export(path, overwrite=True)
    assert "background" not in fake.exports[-1]  # transparent


@pytest.mark.parametrize("format", ["svg", "pdf"])
@pytest.mark.parametrize(
    "answer, error, match",
    [
        ({"data": "bm90IGEgZmlsZQ==", "width": 1, "height": 1}, CartaBadResponse, "vector image"),
        ({"data": SVG}, CartaBadResponse, "vector image"),
        (CartaActionFailed("no image", reason="image_not_open"), CartaValidationFailed, "Open an image"),
        (CartaActionFailed("other", reason="other"), CartaActionFailed, "other"),
    ],
)
def test_export_vector_graphics_fails_without_a_file(session, frontend, tmp_path, format, answer, error, match):
    fake = frontend(make_png(1, 1))
    if isinstance(answer, Exception):
        fake.error = answer
    else:
        fake.view.update(answer)
    path = tmp_path / "out"
    with pytest.raises(error, match=match):
        getattr(session, f"export_{format}")(path)
    assert not path.exists()


def test_export_vector_graphics_refuses_a_size_in_attached_session(session, frontend, tmp_path):
    frontend(make_png(1, 1), headless=False)
    with pytest.raises(CartaValidationFailed, match="not resized"):
        session.export_pdf(tmp_path / "out.pdf", width=500)
