"""Live tests of opening images, changing the channel and exporting the view."""

import math
import time
import xml.etree.ElementTree
from concurrent.futures import ThreadPoolExecutor

import pytest

from carta.constants import GridMode, PanelMode
from carta.export import png_size
from carta.util import CartaActionFailed, CartaTimeout, CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def test_version(session):
    assert session.carta_version


def test_viewer_grid_is_for_this_session_only(session):
    names = ["imageMultiPanelEnabled", "imagePanelRows", "imagePanelColumns", "imagePanelMode"]
    session.open_image("cube.fits")
    grid = session.viewer_grid
    try:
        session.set_viewer_grid(2, 3, GridMode.FIXED)
        assert session.viewer_grid == (2, 3, GridMode.FIXED)
        assert session.viewer_mode is PanelMode.MULTIPLE
        session.set_viewer_mode(PanelMode.SINGLE)
        assert session.viewer_mode is PanelMode.SINGLE
    finally:
        session.preferences.reset(names, session_only=True)
    assert session.viewer_grid == grid


def test_open_cube(session):
    image = session.open_image("cube.fits")
    assert image.file_name == "cube.fits"
    assert image.depth == data.CHANNELS
    assert (image.width, image.height) == (data.WIDTH, data.HEIGHT)
    assert image.shape == (data.CHANNELS, data.HEIGHT, data.WIDTH)
    assert math.isclose(image.rest_frequency, data.REST_FREQUENCY)
    beam = image.restoring_beam
    assert math.isclose(beam.major, 0.5, rel_tol=1e-6) and math.isclose(beam.minor, 0.4, rel_tol=1e-6)


def test_set_channel(session):
    image = session.open_image("cube.fits")
    image.set_channel(5)
    assert image.channel == 5
    with pytest.raises(CartaValidationFailed):
        image.set_channel(data.CHANNELS)
    assert image.channel == 5


def test_describe_two_images(session):
    cube = session.open_image("cube.fits")
    image = session.open_image("image.fits", append=True)
    state = session.describe()
    assert [i["file_name"] for i in state["images"]] == ["cube.fits", "image.fits"]
    assert state["active_view"] == {"image_id": image.image_id}
    assert cube.describe()["channel"] == 0


def test_export_png(session, tmp_path):
    image = session.open_image("cube.fits")
    result = session.export_png(tmp_path / "first.png")
    first = (tmp_path / "first.png").read_bytes()
    assert png_size(first) == (result.width, result.height)

    # The source moves from channel to channel, so the export of another channel differs if the image is drawn.
    image.set_channel(data.CHANNELS // 2)
    session.export_png(tmp_path / "middle.png")
    assert (tmp_path / "middle.png").read_bytes() != first

    result = session.export_png(tmp_path / "sized.png", width=400, height=300)
    assert png_size((tmp_path / "sized.png").read_bytes()) == (400, 300) == (result.width, result.height)


def test_export_vector_graphics(session, tmp_path):
    image = session.open_image("cube.fits")
    image.contours.plot(levels=[0.5, 1])
    image.regions.add_text((10, 40), text="S1")
    ratio = session.get_value("imageRatio")
    result = session.export_svg(tmp_path / "figure.svg", background="white", scale=2)
    text = (tmp_path / "figure.svg").read_text(encoding="utf-8")
    root = xml.etree.ElementTree.fromstring(text)
    assert (float(root.get("width")), float(root.get("height"))) == (result.width, result.height)
    assert result.scale == 2 and "S1" in text and "Declination" in text

    pdf = session.export_pdf(tmp_path / "figure.pdf", width=400, height=300)
    assert (pdf.width, pdf.height) == (400, 300)
    data = (tmp_path / "figure.pdf").read_bytes()
    assert data.startswith(b"%PDF-") and b"%%EOF" in data[-20:]
    assert session.get_value("imageRatio") == ratio

    image.close()
    with pytest.raises(CartaValidationFailed, match="Open an image"):
        session.export_pdf(tmp_path / "none.pdf")
    assert not (tmp_path / "none.pdf").exists()


def test_a_directory_which_does_not_exist_does_not_become_the_current_one(session):
    start = session.pwd()
    for path in ("/no-such-directory", "C:\\no-such-directory", "no-such-directory"):
        with pytest.raises(CartaActionFailed):
            session.cd(path)
        assert session.pwd() == start
    session.cd(".")
    assert session.pwd() == start


def _view_state(session):
    return (
        session.get_value("isExportingImage"),
        session.get_value("imageRatio"),
        session.view_size,
        [(image.image_id, image.channel, image.get_value("zoomLevel")) for image in session.images()],
        session.active_view,
    )


def test_an_export_gives_the_view_back_when_its_script_ends(session, tmp_path):
    """The script ends while the view is drawn in another size. This program then does nothing more, as if it was killed."""
    first = session.open_image("cube.fits")
    second = session.open_image("iquv.fits", append=True)
    first.make_active()
    session.export_png()
    before = _view_state(session)
    settings = {"fileId": second.image_id, "channel": 2, "width": 900, "height": 700, "scale": 2, "timeoutMs": 60000}
    with pytest.raises(CartaTimeout):
        session.call_action("scripting.exportView", settings, response_expected=True, timeout=0.3)
    assert _view_state(session)[0] is True
    deadline = time.monotonic() + 30
    while session.get_value("isExportingImage") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert _view_state(session) == before


def test_two_exports_at_the_same_time_wait_for_each_other(session):
    session.open_image("cube.fits")
    before = _view_state(session)
    sizes = [(400, 300), (500, 400)]
    with ThreadPoolExecutor(2) as pool:
        pictures = list(pool.map(lambda size: session.export_png(width=size[0], height=size[1]), sizes))
    assert [png_size(picture) for picture in pictures] == sizes
    assert _view_state(session) == before


def test_export_channels_shows_the_view_from_before(session, tmp_path):
    first = session.open_image("cube.fits")
    second = session.open_image("iquv.fits", append=True)
    first.make_active()
    before = _view_state(session)
    results = second.export_channels(tmp_path / "{channel}.png", width=400, height=300)
    assert len(results) == second.depth
    assert len({(tmp_path / f"{channel}.png").read_bytes() for channel in range(second.depth)}) == second.depth
    assert _view_state(session) == before
