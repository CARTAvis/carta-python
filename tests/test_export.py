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
    """Pretends to be the frontend for export calls."""

    def __init__(
        self, png, pixel_ratio=1, image_ratio=1, view=(500, 400), lowered_ratio=None, zooms=None, padding=(0, 0)
    ):
        self.png = png
        # Image ID -> [zoom, ID of the spatial reference or None], and the zoom of each axis for an image with axis zoom
        self.frames = {0: [2.0, None]} if zooms is None else zooms
        # The total width and height of the margins around the drawn image
        self.padding = padding
        self.values = {
            "pixelRatio": pixel_ratio * image_ratio,
            "imageRatio": image_ratio,
            "fullViewWidth": view[0],
            "fullViewHeight": view[1],
        }
        self.device_pixel_ratio = pixel_ratio
        self.lowered_ratio = lowered_ratio
        self.drawn = {"isComplete": True, "pending": []}
        # The type and ID of the active view, as the frontend returns them
        self.active = {"type": 1, "id": 7}
        self.calls = []

    def get_value(self, path, return_path=None):
        if path == "activeImage":
            return self.active
        if path == "frameNames":
            return list(self.frames)
        if path.startswith("frameMap["):
            image_id = int(path[9 : path.index("]")])
            frame = self.frames[image_id]
            if path.endswith(".zoomLevel"):
                return frame[0]
            if path.endswith(".isAxisZoomable"):
                return len(frame) > 2
            if path.endswith(".axisZoomLevel"):
                return {"x": frame[2][0], "y": frame[2][1]}
            if path.endswith(".renderWidth"):
                return max(self.values["fullViewWidth"] - self.padding[0], 1)
            if path.endswith(".renderHeight"):
                return max(self.values["fullViewHeight"] - self.padding[1], 1)
            return [i for i, (_, reference, *_) in self.frames.items() if reference == image_id]
        return self.values[path]

    def call_action(self, path, *args, **kwargs):
        if path.endswith(".setZoom"):
            self.frames[int(path[9 : path.index("]")])][0] = args[0]
        if path.endswith(".setAxisZoom"):
            frame = self.frames[int(path[9 : path.index("]")])]
            frame[0], frame[2] = max(args), tuple(args)
        self.calls.append((path, *args))
        if path == "setImageRatio":
            ratio = args[0]
            if self.lowered_ratio is not None and ratio > self.lowered_ratio:
                ratio = self.lowered_ratio
            self.values["imageRatio"] = ratio
            self.values["pixelRatio"] = self.device_pixel_ratio * ratio
        elif path == "setImageViewDimensions":
            self.values["fullViewWidth"], self.values["fullViewHeight"] = args
        elif path == "getImageDataUrl":
            return data_url(self.png)
        elif path == "scripting.waitForDrawn":
            return self.drawn
        return None


@pytest.fixture
def frontend(mocker, session):
    def func(*args, headless=True, **kwargs):
        fake = FakeFrontend(*args, **kwargs)
        mocker.patch.object(session, "get_value", side_effect=fake.get_value)
        mocker.patch.object(session, "call_action", side_effect=fake.call_action)
        if headless:
            session._browser = mocker.Mock()
        return fake

    return func


def test_export_png_with_scale(session, frontend, tmp_path):
    fake = frontend(make_png(1000, 800))
    path = tmp_path / "out.png"

    result = session.export_png(str(path), scale=2, background="white")

    assert path.read_bytes() == fake.png
    assert result == ExportResult(str(path), 1000, 800, 1, 2, None)
    assert fake.calls == [
        ("setIsExportingImage", True),
        ("setImageRatio", 2),
        ("scripting.waitForDrawn", {"timeoutMs": 60000}),
        ("getImageDataUrl", "white"),
        ("setImageRatio", 1),
        ("setIsExportingImage", False),
    ]


def test_export_png_with_width_and_height(session, frontend, tmp_path):
    fake = frontend(make_png(1004, 600), pixel_ratio=2, view=(500, 400))

    session.export_png(str(tmp_path / "out.png"), width=1004, height=600)

    assert ("setImageViewDimensions", 502, 300) in fake.calls
    assert fake.calls[-1] == ("setImageViewDimensions", 500, 400)


def test_export_png_with_width_keeps_aspect_ratio(session, frontend, tmp_path):
    fake = frontend(make_png(1000, 800), view=(500, 400))
    session.export_png(str(tmp_path / "out.png"), width=1000, scale=2)
    assert ("setImageViewDimensions", 500, 400) in fake.calls[:1]


def test_export_png_with_physical_size_and_dpi(session, frontend, tmp_path):
    fake = frontend(make_png(1004, 803), view=(500, 400))
    path = tmp_path / "out.png"

    result = session.export_png(str(path), width_cm=8.5, dpi=300, scale=2)

    assert ("setImageViewDimensions", 502, 402) in fake.calls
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
    assert fake.calls == []


def test_export_png_refuses_size_in_attached_session(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), headless=False)
    with pytest.raises(CartaValidationFailed, match="use scale"):
        session.export_png(str(tmp_path / "out.png"), width=100)
    assert fake.calls == []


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


def test_export_png_restores_settings_when_export_fails(mocker, session, frontend, tmp_path):
    fake = frontend(make_png(10, 10), view=(500, 400))
    original = fake.call_action

    def failing(path, *args, **kwargs):
        if path == "scripting.waitForDrawn":
            original(path, *args, **kwargs)
            raise CartaValidationFailed("boom")
        return original(path, *args, **kwargs)

    mocker.patch.object(session, "call_action", side_effect=failing)

    with pytest.raises(CartaValidationFailed, match="boom"):
        session.export_png(str(tmp_path / "out.png"), width=100, scale=2)

    assert fake.calls[-4:] == [
        ("setImageRatio", 1),
        ("setIsExportingImage", False),
        ("frameMap[0].setZoom", 2.0, True),
        ("setImageViewDimensions", 500, 400),
    ]


def test_view_size_and_device_pixel_ratio(session, frontend):
    frontend(make_png(1, 1), pixel_ratio=2, image_ratio=3, view=(640, 480))
    assert session.view_size == (640, 480)
    assert session.device_pixel_ratio == 2


def test_set_view_size(session, mocker):
    call_action = mocker.patch.object(session, "call_action")
    session.set_view_size(800, 600)
    call_action.assert_called_once_with("setImageViewDimensions", 800, 600)


def test_save_rendered_view_is_deprecated(session, mocker, tmp_path):
    mocker.patch.object(session, "rendered_view_data", return_value=b"data")
    path = tmp_path / "out.png"
    with pytest.warns(DeprecationWarning, match="use Session.export_png"):
        session.save_rendered_view(str(path))
    assert path.read_bytes() == b"data"


@pytest.fixture
def channel_image(mocker, image, frontend):
    mocker.patch("carta.image.Image.depth", new_callable=mocker.PropertyMock, return_value=5)
    mocker.patch.object(image, "get_value", return_value=2)
    make_active = mocker.patch.object(image, "make_active")
    set_channel = mocker.patch.object(image, "set_channel")
    fake = frontend(make_png(10, 8), view=(500, 400))
    return image, make_active, set_channel, fake


def test_export_channels(mocker, channel_image, tmp_path):
    image, make_active, set_channel, fake = channel_image

    pattern = str(tmp_path / "c{channel:02d}.png")
    results = image.export_channels(pattern, [0, 3], scale=2, dpi=300)

    assert [result.path for result in results] == [pattern.format(channel=0), pattern.format(channel=3)]
    assert all((result.width, result.scale, result.dpi) == (10, 2, 300) for result in results)
    assert png_dpi((tmp_path / "c03.png").read_bytes()) == pytest.approx(300, rel=1e-3)
    make_active.assert_called_once_with()
    assert set_channel.call_args_list == [mocker.call(0), mocker.call(3), mocker.call(2)]
    assert fake.calls == [
        ("setIsExportingImage", True),
        ("setImageRatio", 2),
        ("scripting.waitForDrawn", {"timeoutMs": 60000}),
        ("getImageDataUrl",),
        ("scripting.waitForDrawn", {"timeoutMs": 60000}),
        ("getImageDataUrl",),
        ("setImageRatio", 1),
        ("setIsExportingImage", False),
        ("setActiveImageById", 1, 7),
    ]


def test_export_channels_resizes_the_view_once(channel_image, tmp_path):
    image, _, _, fake = channel_image
    results = image.export_channels(str(tmp_path / "c{channel}.png"), [0, 1, 2], width_cm=8.5, dpi=300, strict=True)
    assert [c for c in fake.calls if c[0] == "setImageViewDimensions"] == [
        ("setImageViewDimensions", 1004, 803),
        ("setImageViewDimensions", 500, 400),
    ]
    assert [c for c in fake.calls if c[0].endswith(".setZoom")] == [
        ("frameMap[0].setZoom", 4.015, True),
        ("frameMap[0].setZoom", 2.0, True),
    ]
    assert len(results) == 3
    assert fake.calls[-1] == ("setActiveImageById", 1, 7)


def test_export_channels_keeps_the_export_error_if_the_channel_cannot_be_restored(mocker, channel_image):
    image, _, set_channel, fake = channel_image
    mocker.patch.object(image.session, "_export_view_png", side_effect=RuntimeError("export failed"))
    set_channel.side_effect = lambda channel: (
        (_ for _ in ()).throw(CartaActionFailed("session closed")) if channel == 2 else None
    )
    with pytest.raises(RuntimeError, match="export failed"):
        image.export_channels("c{channel}.png", [1])
    assert fake.calls[-1] == ("setActiveImageById", 1, 7)


def test_export_channels_raises_if_the_view_cannot_be_restored_after_a_successful_export(
    mocker, channel_image, tmp_path
):
    image, _, set_channel, fake = channel_image
    original = fake.call_action

    def failing(path, *args, **kwargs):
        if path == "setActiveImageById":
            raise CartaActionFailed("session closed")
        return original(path, *args, **kwargs)

    mocker.patch.object(image.session, "call_action", side_effect=failing)
    with pytest.raises(CartaActionFailed, match="session closed"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1])
    assert set_channel.call_args_list[-1] == mocker.call(2)


def test_export_png_refuses_a_view_below_one_browser_pixel(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), view=(500, 400))
    with pytest.raises(CartaValidationFailed, match="smaller than one browser pixel"):
        session.export_png(str(tmp_path / "out.png"), width=1, scale=4)
    assert not any(call[0] == "setImageViewDimensions" for call in fake.calls)


def test_export_channels_defaults_to_every_channel(channel_image, tmp_path):
    image, _, _, _ = channel_image
    assert len(image.export_channels(str(tmp_path / "c{channel}.png"))) == 5


def test_export_channels_restores_the_channel_and_the_view_after_a_failure(mocker, channel_image, tmp_path):
    image, _, set_channel, fake = channel_image
    original = fake.call_action
    mocker.patch.object(
        image.session,
        "call_action",
        side_effect=lambda path, *a, **k: None if path == "getImageDataUrl" else original(path, *a, **k),
    )
    with pytest.raises(CartaValidationFailed, match="Open an image"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1, 2], width=100)
    assert set_channel.call_args_list == [mocker.call(1), mocker.call(2)]
    assert fake.calls[-5:] == [
        ("setImageRatio", 1),
        ("setIsExportingImage", False),
        ("frameMap[0].setZoom", 2.0, True),
        ("setImageViewDimensions", 500, 400),
        ("setActiveImageById", 1, 7),
    ]
    assert not (tmp_path / "c1.png").exists()


def test_export_channels_without_an_active_view_restores_only_the_channel(channel_image, tmp_path):
    image, _, _, fake = channel_image
    fake.active = None
    image.export_channels(str(tmp_path / "c{channel}.png"), [1])
    assert not any(c[0] == "setActiveImageById" for c in fake.calls)


def test_export_channels_checks_the_size_parameters_before_changing_anything(channel_image, tmp_path):
    image, make_active, set_channel, fake = channel_image
    with pytest.raises(CartaValidationFailed, match="need dpi"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], width_cm=8.5)
    make_active.assert_not_called()
    set_channel.assert_not_called()
    assert fake.calls == []


def test_export_channels_checks_the_view_size_once_before_the_first_channel(channel_image, tmp_path):
    image, _, set_channel, fake = channel_image
    with pytest.raises(CartaValidationFailed, match="smaller than one browser pixel"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1, 2], width=1, scale=4)
    set_channel.assert_called_once_with(2)
    assert fake.calls == [("setActiveImageById", 1, 7)]


def test_export_channels_refuses_a_size_in_an_attached_session(channel_image, tmp_path):
    image, make_active, set_channel, fake = channel_image
    image.session._browser = None
    with pytest.raises(CartaValidationFailed, match="use scale"):
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], width=100)
    make_active.assert_not_called()
    set_channel.assert_not_called()
    assert fake.calls == []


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
    image, _, set_channel, fake = channel_image
    with pytest.raises(CartaValidationFailed, match=error):
        image.export_channels(pattern, channels)
    assert fake.calls == []
    set_channel.assert_not_called()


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
    assert fake.calls == []


def test_export_png_without_an_image(session, frontend, mocker, tmp_path):
    fake = frontend(make_png(1, 1))
    original = fake.call_action
    mocker.patch.object(
        session,
        "call_action",
        side_effect=lambda path, *a, **k: None if path == "getImageDataUrl" else original(path, *a, **k),
    )
    path = tmp_path / "out.png"
    with pytest.raises(CartaValidationFailed, match="Open an image"):
        session.export_png(str(path))
    assert not path.exists()
    assert fake.calls[-2:] == [("setImageRatio", 1), ("setIsExportingImage", False)]


def test_export_png_accepts_a_path_object(session, frontend, tmp_path):
    frontend(make_png(4, 3))
    path = tmp_path / "out.png"
    result = session.export_png(path)
    assert path.exists()
    assert result.path == str(path)


def test_export_channels_accepts_a_path_object(channel_image, tmp_path):
    image, _, _, _ = channel_image
    results = image.export_channels(tmp_path / "c{channel}.png", [1])
    assert results[0].path == str(tmp_path / "c1.png")


def test_export_png_with_width_keeps_the_field_of_view(session, frontend, tmp_path):
    fake = frontend(make_png(250, 200), view=(500, 400), zooms={0: [2.0, None], 1: [3.0, 0]})
    session.export_png(str(tmp_path / "out.png"), width=250)
    zoom_calls = [c for c in fake.calls if c[0].endswith(".setZoom")]
    # Image 1 is matched to image 0 and follows it, so only image 0 is changed.
    assert zoom_calls == [("frameMap[0].setZoom", 1.0, True), ("frameMap[0].setZoom", 2.0, True)]
    assert fake.frames[0][0] == 2.0


def test_export_png_with_only_height(session, frontend, tmp_path):
    fake = frontend(make_png(250, 200), view=(500, 400))
    session.export_png(str(tmp_path / "out.png"), height=200)
    assert ("setImageViewDimensions", 250, 200) in fake.calls


def test_export_png_view_size_uses_the_device_pixel_ratio(session, frontend, tmp_path):
    fake = frontend(make_png(1000, 800), pixel_ratio=2, image_ratio=3, view=(500, 400))
    session.export_png(str(tmp_path / "out.png"), width=1000, scale=1)
    assert ("setImageViewDimensions", 500, 400) in fake.calls


def test_export_png_keeps_the_original_error_when_restoring_fails(mocker, session, frontend, tmp_path):
    fake = frontend(make_png(10, 10))
    original = fake.call_action

    def failing(path, *args, **kwargs):
        if path == "scripting.waitForDrawn":
            raise CartaValidationFailed("boom")
        if path == "setIsExportingImage" and args == (False,):
            raise CartaActionFailed("restore failed")
        return original(path, *args, **kwargs)

    mocker.patch.object(session, "call_action", side_effect=failing)
    with pytest.raises(CartaValidationFailed, match="boom"):
        session.export_png(str(tmp_path / "out.png"), scale=2)
    assert ("setImageRatio", 1) in fake.calls


def test_export_png_refuses_a_view_larger_than_webgl_can_draw(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), view=(500, 400))
    session._browser.driver.execute_script.return_value = 4096
    with pytest.raises(CartaValidationFailed, match="at most 4096"):
        session.export_png(str(tmp_path / "out.png"), width=5000)
    assert not any(c[0] == "setImageViewDimensions" for c in fake.calls)


def test_export_png_reports_an_empty_data_url(mocker, session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    original = fake.call_action
    mocker.patch.object(
        session,
        "call_action",
        side_effect=lambda path, *a, **k: "data:," if path == "getImageDataUrl" else original(path, *a, **k),
    )
    with pytest.raises(CartaValidationFailed, match="too large"):
        session.export_png(str(tmp_path / "out.png"))


def test_export_png_checks_the_directory_first(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="does not exist"):
        session.export_png(str(tmp_path / "missing" / "out.png"))
    assert fake.calls == []


def test_lowered_scale_warning_points_at_the_caller(session, frontend, tmp_path):
    frontend(make_png(500, 400), lowered_ratio=1)
    with pytest.warns(UserWarning) as record:
        session.export_png(str(tmp_path / "out.png"), scale=2)
    assert record[0].filename == __file__


def test_export_png_keeps_the_field_inside_the_margins(session, frontend, tmp_path):
    # The image is drawn in 400 x 300 browser pixels of a 500 x 400 view; in a 250 x 200 view it has 150 x 100.
    fake = frontend(make_png(250, 200), view=(500, 400), padding=(100, 100))
    session.export_png(str(tmp_path / "out.png"), width=250)
    zoom_calls = [c for c in fake.calls if c[0].endswith(".setZoom")]
    assert zoom_calls[0][1] == pytest.approx(2.0 * 100 / 300)
    assert zoom_calls[-1] == ("frameMap[0].setZoom", 2.0, True)


def test_export_png_keeps_the_whole_field_visible_for_a_new_aspect_ratio(session, frontend, tmp_path):
    fake = frontend(make_png(250, 400), view=(500, 400))
    session.export_png(str(tmp_path / "out.png"), width=250, height=400)
    zoom_calls = [c for c in fake.calls if c[0].endswith(".setZoom")]
    assert zoom_calls[0] == ("frameMap[0].setZoom", 1.0, True)


def test_export_png_scales_both_axis_zooms(session, frontend, tmp_path):
    fake = frontend(make_png(250, 200), view=(500, 400), zooms={0: [3.0, None, (3.0, 1.5)]})
    session.export_png(str(tmp_path / "out.png"), width=250)
    axis_calls = [c for c in fake.calls if c[0].endswith(".setAxisZoom")]
    assert axis_calls == [("frameMap[0].setAxisZoom", 1.5, 0.75), ("frameMap[0].setAxisZoom", 3.0, 1.5)]
    assert not any(c[0].endswith(".setZoom") for c in fake.calls)


def test_export_png_canvas_limit_uses_the_device_pixel_ratio(session, frontend, tmp_path):
    # 10000 pixels at scale 2 is a view of 2500 browser pixels, which is 5000 device pixels.
    frontend(make_png(1, 1), pixel_ratio=2, view=(500, 400))
    session._browser.driver.execute_script.return_value = 4096
    with pytest.raises(CartaValidationFailed, match="5000 device pixels"):
        session.export_png(str(tmp_path / "out.png"), width=10000, scale=2)


def test_export_png_refuses_a_directory(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="is a directory"):
        session.export_png(tmp_path)
    assert fake.calls == []


def test_export_png_refuses_a_path_in_bytes(session, frontend, tmp_path):
    class BytesPath:
        def __fspath__(self):
            return bytes(tmp_path / "out.png")

    frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="path in bytes"):
        session.export_png(BytesPath())


def test_export_channels_checks_the_directory_of_every_channel(channel_image, tmp_path):
    image, _, set_channel, fake = channel_image
    (tmp_path / "c0").mkdir()
    with pytest.raises(CartaValidationFailed, match="c1.*does not exist"):
        image.export_channels(str(tmp_path / "c{channel}" / "out.png"), [0, 1])
    assert fake.calls == []
    set_channel.assert_not_called()


def test_export_channels_formats_whole_channel_numbers(channel_image, tmp_path):
    image, _, _, _ = channel_image
    results = image.export_channels(str(tmp_path / "c{channel:02d}.png"), [1.0])
    assert results[0].path == str(tmp_path / "c01.png")


def test_export_png_refuses_a_path_ending_with_a_separator(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1))
    with pytest.raises(CartaValidationFailed, match="is a directory"):
        session.export_png(str(tmp_path / "missing") + os.sep)
    assert fake.calls == []


def test_export_png_reads_the_render_size_once_before_and_once_after(session, frontend, tmp_path, mocker):
    fake = frontend(make_png(250, 200), view=(500, 400), zooms={0: [2.0, None], 1: [3.0, None], 2: [4.0, None]})
    requests = []
    original = fake.get_value
    mocker.patch.object(
        session, "get_value", side_effect=lambda path, **kw: requests.append(path) or original(path, **kw)
    )
    session.export_png(str(tmp_path / "out.png"), width=250)
    assert sum(path.endswith(".renderWidth") for path in requests) == 2
    assert [c for c in fake.calls if c[0].endswith(".setZoom")][:3] == [
        ("frameMap[0].setZoom", 1.0, True),
        ("frameMap[1].setZoom", 1.5, True),
        ("frameMap[2].setZoom", 2.0, True),
    ]


def test_export_png_refuses_a_view_without_room_inside_the_margins(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), view=(500, 400), padding=(150, 150))
    with pytest.raises(CartaValidationFailed, match="no room for the image"):
        session.export_png(str(tmp_path / "out.png"), width=100)
    assert fake.values["fullViewWidth"] == 500
    assert fake.frames[0][0] == 2.0
    assert ("setImageViewDimensions", 500, 400) in fake.calls


def test_export_png_refuses_when_the_current_view_has_no_room_inside_the_margins(session, frontend, tmp_path):
    fake = frontend(make_png(1, 1), view=(500, 400), padding=(600, 100))
    with pytest.raises(CartaValidationFailed, match="Make the view larger"):
        session.export_png(str(tmp_path / "out.png"), width=1000)
    assert fake.calls == []


def test_export_channels_checks_the_channels_before_the_directories(channel_image, tmp_path):
    image, _, _, _ = channel_image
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
    fake.drawn = {"isComplete": False, "pending": ["tiles", "contours"]}
    with pytest.warns(UserWarning, match="still waiting for: tiles, contours"):
        session.export_png(tmp_path / "out.png")
    assert (tmp_path / "out.png").exists()


def test_export_png_strict_raises_when_not_everything_is_drawn(session, frontend, tmp_path):
    fake = frontend(make_png(10, 10))
    fake.drawn = {"isComplete": False, "pending": ["tiles"]}
    with pytest.raises(CartaTimeout, match="may be incomplete"):
        session.export_png(tmp_path / "out.png", strict=True)
    assert not (tmp_path / "out.png").exists()
    # The export settings are restored.
    assert fake.calls[-1] == ("setIsExportingImage", False)


def test_export_png_waits_longer_than_a_request(session, frontend, tmp_path, mocker):
    fake = frontend(make_png(10, 10))
    calls = []
    original = fake.call_action

    def record(path, *args, **kwargs):
        calls.append((path, kwargs))
        return original(path, *args, **kwargs)

    mocker.patch.object(session, "call_action", side_effect=record)
    session.export_png(tmp_path / "out.png")
    [(_, kwargs)] = [c for c in calls if c[0] == "scripting.waitForDrawn"]
    assert kwargs["timeout"] == session.DRAW_TIMEOUT + session.default_timeout


@pytest.mark.parametrize("drawn", [None, "done", [], {}, {"isComplete": None}, {"pending": []}])
def test_export_png_refuses_a_drawing_state_which_cannot_be_read(session, frontend, tmp_path, drawn):
    fake = frontend(make_png(10, 10))
    fake.drawn = drawn
    with pytest.raises(CartaBadResponse, match="drawing state"):
        session.export_png(tmp_path / "out.png")
    assert not (tmp_path / "out.png").exists()


def test_export_warnings_point_to_the_script(mocker, session, image, frontend, tmp_path):
    fake = frontend(make_png(10, 10), lowered_ratio=1)
    fake.drawn = {"isComplete": False, "pending": ["tiles"]}
    mocker.patch("carta.image.Image.depth", new_callable=mocker.PropertyMock, return_value=5)
    mocker.patch.object(image, "get_value", return_value=2)
    mocker.patch.object(image, "make_active")
    mocker.patch.object(image, "set_channel")
    with pytest.warns(UserWarning) as direct:
        session.export_png(tmp_path / "out.png", scale=2)
    with pytest.warns(UserWarning) as through_image:
        image.export_channels(str(tmp_path / "c{channel}.png"), [1], scale=2)
    for record in [*direct, *through_image]:
        assert record.filename == __file__
    assert len(direct) == len(through_image) == 2


def _with_data_url(mocker, session, fake, uri):
    original = fake.call_action
    mocker.patch.object(
        session,
        "call_action",
        side_effect=lambda path, *a, **k: uri if path == "getImageDataUrl" else original(path, *a, **k),
    )


@pytest.mark.parametrize(
    "uri,error",
    [
        ("data:image/png;base64,not base64!", "not a PNG image"),
        ("data:image/png;base64," + base64.b64encode(b"not a png").decode(), "not a PNG image"),
        (data_url(make_png(2, 2)[:30]), "truncated"),
    ],
)
def test_export_png_reports_image_data_which_is_not_a_png(mocker, session, frontend, tmp_path, uri, error):
    fake = frontend(make_png(1, 1))
    _with_data_url(mocker, session, fake, uri)
    path = tmp_path / "out.png"
    with pytest.raises(CartaBadResponse, match=error):
        session.export_png(path, dpi=300)
    assert not path.exists()
    assert fake.calls[-2:] == [("setImageRatio", 1), ("setIsExportingImage", False)]


def test_rendered_view_data(session, frontend):
    fake = frontend(make_png(3, 2))
    assert session.rendered_view_data("white") == fake.png
    # The frontend leaves out what is not in a picture.
    assert fake.calls[0] == ("setIsExportingImage", True)
    assert fake.calls[-2:] == [("getImageDataUrl", "white"), ("setIsExportingImage", False)]


@pytest.mark.parametrize(
    "uri,error,match",
    [
        (None, CartaValidationFailed, "Open an image"),
        ("data:,", CartaValidationFailed, "too large"),
        ("data:image/png;base64,@@@@", CartaBadResponse, "not a PNG image"),
        ("data:image/png;base64," + base64.b64encode(b"GIF89a").decode(), CartaBadResponse, "not a PNG image"),
    ],
)
def test_rendered_view_data_reports_missing_or_damaged_image_data(mocker, session, frontend, uri, error, match):
    fake = frontend(make_png(1, 1))
    _with_data_url(mocker, session, fake, uri)
    with pytest.raises(error, match=match):
        session.rendered_view_data()


SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="800"><text>\u03b1</text></svg>'
PDF = b"%PDF-1.7 a page"


@pytest.fixture
def vector_frontend(frontend, session, mocker):
    """A frontend which returns *answer* for a vector image, or raises it."""

    def func(answer, **kwargs):
        fake = frontend(make_png(1, 1), **kwargs)
        original = fake.call_action

        def call_action(path, *args, **options):
            result = original(path, *args, **options)
            if path != "scripting.getVectorImage":
                return result
            if isinstance(answer, Exception):
                raise answer
            return answer

        mocker.patch.object(session, "call_action", side_effect=call_action)
        return fake

    return func


@pytest.mark.parametrize(
    "format, data, written",
    [("svg", SVG, SVG.encode("utf-8")), ("pdf", base64.b64encode(PDF).decode(), PDF)],
)
def test_export_vector_graphics(session, vector_frontend, tmp_path, format, data, written):
    fake = vector_frontend({"data": data, "width": 1000, "height": 800})
    path = tmp_path / f"out.{format}"
    export = getattr(session, f"export_{format}")

    assert export(path, scale=2, background="white") == ExportResult(str(path), 1000, 800, 1, 2, None)
    assert path.read_bytes() == written
    assert fake.calls == [
        ("setIsExportingImage", True),
        ("setImageRatio", 2),
        ("scripting.waitForDrawn", {"timeoutMs": 60000}),
        ("scripting.getVectorImage", format, "white"),
        ("setImageRatio", 1),
        ("setIsExportingImage", False),
    ]
    with pytest.raises(CartaValidationFailed, match="already exists"):
        export(path)
    export(path, overwrite=True)
    assert ("scripting.getVectorImage", format) in fake.calls  # transparent


@pytest.mark.parametrize("format", ["svg", "pdf"])
@pytest.mark.parametrize(
    "answer, error, match",
    [
        ({"data": "bm90IGEgZmlsZQ==", "width": 1, "height": 1}, CartaBadResponse, "vector image"),
        ({"width": 1, "height": 1}, CartaBadResponse, "vector image"),
        (None, CartaBadResponse, "vector image"),
        (CartaActionFailed("no image", reason="image_not_open"), CartaValidationFailed, "no active image"),
        (CartaActionFailed("other", reason="other"), CartaActionFailed, "other"),
    ],
)
def test_export_vector_graphics_fails_without_a_file(session, vector_frontend, tmp_path, format, answer, error, match):
    fake = vector_frontend(answer)
    path = tmp_path / "out"
    with pytest.raises(error, match=match):
        getattr(session, f"export_{format}")(path)
    assert not path.exists()
    assert fake.calls[-2:] == [("setImageRatio", 1), ("setIsExportingImage", False)]


def test_export_vector_graphics_refuses_a_size_in_attached_session(session, vector_frontend, tmp_path):
    vector_frontend(None, headless=False)
    with pytest.raises(CartaValidationFailed, match="not resized"):
        session.export_pdf(tmp_path / "out.pdf", width=500)
