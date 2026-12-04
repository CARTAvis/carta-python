"""Live tests of selecting channels by velocity or frequency, and of the spectral axis of the test images."""

import math

import pytest

from carta.constants import SpectralType, SpectralUnit
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def test_spectral_axis_of_a_cube(session):
    image = session.open_image("cube.fits")
    axis = image.spectral_axis
    assert axis.spectral_type == SpectralType.FREQ
    assert axis.unit == SpectralUnit.GHZ
    assert math.isclose(axis.rest_frequency, data.REST_FREQUENCY)
    assert len(axis.values) == data.CHANNELS
    for channel, value in enumerate(axis.values):
        assert math.isclose(value * 1e9, data.frequency(channel), rel_tol=1e-12)


def test_set_channel_by_frequency_and_velocity(session):
    image = session.open_image("cube.fits")
    assert image.set_channel(frequency=data.frequency(9)) == 9
    assert image.channel == 9
    assert image.set_channel(velocity=f"{data.velocity(4)} km/s") == 4
    assert image.channel == 4
    # A value a third of a channel away selects the nearest channel.
    assert image.find_channel(frequency=data.frequency(12) + data.CHANNEL_WIDTH / 3) == 12
    assert image.channel == 4


def test_channel_by_velocity_in_the_velocity_coordinate(session):
    image = session.open_image("cube.fits")
    image.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)
    axis = image.spectral_axis
    assert (axis.spectral_type, axis.unit) == (SpectralType.VRAD, SpectralUnit.KMS)
    for channel, value in enumerate(axis.values):
        assert math.isclose(value, data.velocity(channel), rel_tol=1e-9, abs_tol=1e-9)
    assert image.set_channel(velocity=data.velocity(7)) == 7
    assert image.set_channel(frequency=data.frequency(2)) == 2


def test_values_outside_the_spectral_axis_are_refused(session):
    image = session.open_image("cube.fits")
    image.set_channel(3)
    with pytest.raises(CartaValidationFailed, match="outside the spectral axis"):
        image.set_channel(frequency=data.frequency(-1))
    with pytest.raises(CartaValidationFailed, match="outside the spectral axis"):
        image.set_channel(frequency=data.frequency(data.CHANNELS))
    assert image.channel == 3


def test_velocity_without_a_rest_frequency(session):
    image = session.open_image("no-rest.fits")
    with pytest.raises(CartaValidationFailed, match="no rest frequency"):
        image.find_channel(velocity=0)
    assert image.find_channel(frequency=data.frequency(6)) == 6


def test_cube_without_a_spectral_axis(session):
    image = session.open_image("no-spectral.fits")
    assert image.spectral_axis.values == tuple(range(data.CHANNELS))
    with pytest.raises(CartaValidationFailed, match="no spectral axis which CARTA can convert"):
        image.find_channel(frequency=data.REST_FREQUENCY)


@pytest.mark.parametrize(
    "file_name,reason",
    [("swapped.fits", "not along its spectral axis"), ("single-channel.fits", "only one channel")],
)
def test_images_whose_channels_have_no_spectral_values(session, file_name, reason):
    image = session.open_image(file_name)
    assert image.spectral_axis is None
    with pytest.raises(CartaValidationFailed, match=reason):
        image.find_channel(frequency=data.REST_FREQUENCY)


def test_spectral_matching_by_frequency(session):
    # Channel c of cube.fits has the frequency of channel c + MATCHING_SHIFT of matching-cube.fits.
    assert data.frequency(6) == data.frequency(6 + data.MATCHING_SHIFT, shift=data.MATCHING_SHIFT)
    cube = session.open_image("cube.fits")
    matching = session.open_image("matching-cube.fits", append=True)
    matching.set_spectral_matching(True)
    cube.set_channel(frequency=data.frequency(6))
    assert matching.channel == 6 + data.MATCHING_SHIFT
    assert matching.find_channel(frequency=data.frequency(6)) == 6 + data.MATCHING_SHIFT
