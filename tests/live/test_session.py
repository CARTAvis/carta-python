"""Live tests of opening images, changing the channel and exporting the view."""

import math

import pytest

from carta.export import png_size
from carta.util import CartaValidationFailed
from tests.live import data


def test_version(session):
    assert session.carta_version


def test_open_cube(session, live_data):
    image = session.open_image(str(live_data / "cube.fits"))
    assert image.file_name == "cube.fits"
    assert image.depth == 16
    assert tuple(image.shape[-2:]) == (64, 64)
    assert math.isclose(image.rest_frequency, data.REST_FREQUENCY)
    beam = image.restoring_beam
    assert math.isclose(beam.major, 0.5, rel_tol=1e-6) and math.isclose(beam.minor, 0.4, rel_tol=1e-6)


def test_set_channel(session, live_data):
    image = session.open_image(str(live_data / "cube.fits"))
    image.set_channel(5)
    assert image.channel == 5
    with pytest.raises(CartaValidationFailed):
        image.set_channel(16)
    assert image.channel == 5


def test_describe_two_images(session, live_data):
    cube = session.open_image(str(live_data / "cube.fits"))
    image = session.open_image(str(live_data / "image.fits"), append=True)
    state = session.describe()
    assert [i["file_name"] for i in state["images"]] == ["cube.fits", "image.fits"]
    assert state["active_view"] == {"image_id": image.image_id}
    assert cube.describe()["channel"] == 0


def test_export_png(session, live_data, tmp_path):
    session.open_image(str(live_data / "cube.fits"))
    result = session.export_png(tmp_path / "view.png")
    written = (tmp_path / "view.png").read_bytes()
    assert png_size(written) == (result.width, result.height)
    # An image of the source, not an empty view.
    assert len(written) > 10_000

    result = session.export_png(tmp_path / "sized.png", width=400, height=300)
    assert png_size((tmp_path / "sized.png").read_bytes()) == (400, 300) == (result.width, result.height)
