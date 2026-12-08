"""Live tests of opening images, changing the channel and exporting the view."""

import math

import pytest

from carta.constants import GridMode, PanelMode
from carta.export import png_size
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def test_version(session):
    assert session.carta_version


def test_viewer_grid(session):
    # The grid and the mode are the user's preferences, so they are restored after the test.
    grid, mode = session.viewer_grid, session.viewer_mode
    try:
        session.set_viewer_grid(2, 3, GridMode.FIXED)
        assert session.viewer_grid == (2, 3, GridMode.FIXED)
        assert session.viewer_mode is PanelMode.MULTIPLE
        session.set_viewer_mode(PanelMode.SINGLE)
        assert session.viewer_mode is PanelMode.SINGLE
    finally:
        session.set_viewer_grid(*grid)
        session.set_viewer_mode(mode)


def test_open_cube(session):
    image = session.open_image("cube.fits")
    assert image.file_name == "cube.fits"
    assert image.depth == data.CHANNELS
    assert (image.width, image.height) == (data.WIDTH, data.HEIGHT)
    assert image.shape == [data.CHANNELS, data.HEIGHT, data.WIDTH]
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


def test_export_png(own_session, tmp_path):
    session = own_session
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
