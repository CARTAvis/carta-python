"""Live tests of images with the cases which scripts often meet, made by tests/live/data.py."""

import math

import pytest

from carta.constants import Polarization
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def test_the_test_images_exist(live_data):
    # Other tests save files in the same folder.
    assert set(data.FILES) <= {path.name for path in live_data.iterdir()}


def test_cube_without_a_rest_frequency(session):
    image = session.open_image("no-rest.fits")
    assert image.depth == data.CHANNELS
    assert image.rest_frequency is None


def test_cube_without_a_spectral_axis(session):
    image = session.open_image("no-spectral.fits")
    assert image.shape == (data.CHANNELS, data.HEIGHT, data.WIDTH)
    assert "CTYPE3" not in image.header
    image.set_channel(data.CHANNELS - 1)
    assert image.channel == data.CHANNELS - 1


def test_single_channel(session):
    image = session.open_image("single-channel.fits")
    assert image.depth == 1
    assert math.isclose(image.rest_frequency, data.REST_FREQUENCY)
    with pytest.raises(CartaValidationFailed):
        image.set_channel(1)


def test_polarizations(session):
    image = session.open_image("iquv.fits")
    assert image.num_polarizations == len(data.POLARIZATIONS)
    assert image.polarizations[:4] == (Polarization.I, Polarization.Q, Polarization.U, Polarization.V)
    image.set_polarization(Polarization.Q)
    assert image.polarization == Polarization.Q


def test_spectral_axis_which_is_not_the_third_axis(session):
    # The axes are RA, frequency and Dec, so the image shows RA against frequency, and the channels are along Dec.
    image = session.open_image("swapped.fits")
    assert (image.width, image.height, image.depth) == (data.WIDTH, data.CHANNELS, data.HEIGHT)


def test_spectral_matching(session):
    cube = session.open_image("cube.fits")
    matching = session.open_image("matching-cube.fits", append=True)
    assert session.spectral_reference.image_id == cube.image_id
    matching.set_spectral_matching(True)
    cube.set_channel(5)
    assert matching.channel == 5 + data.MATCHING_SHIFT


def test_image_without_wcs_refuses_angular_sizes(session):
    image = session.open_image("no-wcs.fits")
    assert not image.valid_wcs
    with pytest.raises(CartaValidationFailed, match="angular sizes cannot be used"):
        image.from_angular_size("1arcsec", "x")
    with pytest.raises(CartaValidationFailed, match="angular sizes cannot be used"):
        image.to_angular_size_points([(1, 2)])
    with pytest.raises(CartaValidationFailed, match="angular sizes cannot be used"):
        image.regions.add_rectangle((10, 10), ("2arcsec", "3arcsec"))
    rectangle = image.regions.add_rectangle((10, 10), (4, 6))
    ellipse = image.regions.add_ellipse((10, 10), (2, 3))
    try:
        for region in (rectangle, ellipse):
            with pytest.raises(CartaValidationFailed, match="angular sizes cannot be used"):
                region.wcs_size
    finally:
        rectangle.delete()
        ellipse.delete()
