"""Live tests of the channel map view."""

import time

import pytest

from carta.constants import FontFamily, FontStyle, PaletteColor
from carta.export import png_size
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = [
    pytest.mark.live,
    # The backend's flow control for channel maps can wait for the frontend while it holds the lock of the images, so
    # that closing the image afterwards and stopping the backend never finish. CARTAvis/carta-backend#1613 removes it,
    # with CARTAvis/carta-frontend#2863.
    pytest.mark.skip(
        reason="the backend can hang after a channel map; wait for carta-backend#1613 and carta-frontend#2863"
    ),
]


@pytest.fixture
def channel_map(session):
    """The channel map of the shared session, set back to the frontend's defaults after the test."""
    channel_map = session.channel_map
    yield channel_map
    failures = []
    # Each setting is restored even if restoring another one fails.
    for restore in (
        channel_map.disable,
        lambda: channel_map.set_grid(columns=2, rows=2),
        lambda: channel_map.set_labels(
            channel=False, frequency=False, velocity=False, frequency_unit=True, velocity_unit=True
        ),
        lambda: channel_map.set_label_font(FontFamily.SANS_SERIF, FontStyle.NORMAL),
        lambda: channel_map.set_label_font_size(12),
        # Setting a colour also turns the custom colour on, so the default colour is set first.
        lambda: channel_map.set_label_color(PaletteColor.LIGHT_GRAY),
        lambda: channel_map.set_custom_label_color(False),
    ):
        try:
            restore()
        except Exception as error:
            failures.append(error)
    if failures:
        raise failures[0]


def wait_for(get, expected, timeout=3):
    """Wait until ``get()`` returns *expected*, because the image and the channel map follow each other with a delay."""
    deadline = time.monotonic() + timeout
    while (value := get()) != expected and time.monotonic() < deadline:
        time.sleep(0.05)
    return value


def test_grid_and_start_channel(session, channel_map):
    cube = session.open_image("cube.fits")
    channel_map.enable()
    assert channel_map.enabled
    assert channel_map.image.image_id == cube.image_id
    channel_map.set_grid(columns=3, rows=2)
    assert (channel_map.columns, channel_map.rows) == (3, 2)
    assert channel_map.set_start_channel(4) == 4
    assert channel_map.channels == tuple(range(4, 10))
    # The last channels fill fewer panels than the grid has.
    channel_map.set_start_channel(data.CHANNELS - 2)
    assert channel_map.channels == (data.CHANNELS - 2, data.CHANNELS - 1)
    with pytest.raises(CartaValidationFailed, match="not a channel of the image"):
        channel_map.set_start_channel(data.CHANNELS)


def test_start_channel_by_frequency_and_velocity(session, channel_map):
    session.open_image("cube.fits")
    channel_map.enable()
    assert channel_map.set_start_channel(frequency=data.frequency(10)) == 10
    assert channel_map.start_channel == 10
    assert channel_map.set_start_channel(velocity=f"{data.velocity(3)} km/s") == 3
    assert channel_map.start_channel == 3


def test_image_and_channel_map_follow_each_other(session, channel_map):
    cube = session.open_image("cube.fits")
    channel_map.enable()
    channel_map.set_start_channel(0)
    # Moving the image to a channel which is not shown moves the channel map.
    cube.set_channel(12)
    assert wait_for(lambda: channel_map.start_channel, 12) == 12
    # Moving the channel map away from the image's channel moves the image to the first channel shown.
    channel_map.set_start_channel(5)
    assert wait_for(lambda: cube.channel, 5) == 5


def test_labels(session, channel_map):
    session.open_image("cube.fits")
    channel_map.enable()
    channel_map.set_labels(channel=True, velocity=True, velocity_unit=False)
    labels = channel_map.labels
    assert labels.channel and labels.velocity and not labels.frequency
    assert not labels.velocity_unit and labels.frequency_unit
    channel_map.set_label_font(FontFamily.ARIAL, FontStyle.BOLD)
    assert channel_map.label_font == (FontFamily.ARIAL, FontStyle.BOLD)
    channel_map.set_label_font_size(20)
    assert channel_map.label_font_size == 20
    channel_map.set_label_color(PaletteColor.CERULEAN)
    assert channel_map.custom_label_color
    assert channel_map.label_color == PaletteColor.CERULEAN


def test_export_png_of_the_grid(own_session, tmp_path):
    # A session of its own, as for the other export test (see own_session in conftest.py). It is closed afterwards,
    # so the channel map settings need not be restored.
    session = own_session
    channel_map = session.channel_map
    cube = session.open_image("cube.fits")
    # The image shows the first channel of the grid, so the exports differ only by the grid.
    cube.set_channel(2)
    session.export_png(tmp_path / "single.png", width=400, height=300)
    channel_map.enable()
    channel_map.set_start_channel(2)
    result = session.export_png(tmp_path / "grid.png", width=400, height=300)
    grid = (tmp_path / "grid.png").read_bytes()
    assert png_size(grid) == (400, 300) == (result.width, result.height)
    assert grid != (tmp_path / "single.png").read_bytes()

    # Another start channel shows other channels, so the export differs if the grid is drawn.
    channel_map.set_start_channel(8)
    session.export_png(tmp_path / "later.png", width=400, height=300)
    assert (tmp_path / "later.png").read_bytes() != grid
