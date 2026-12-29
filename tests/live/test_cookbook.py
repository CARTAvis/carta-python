"""Live tests which run the cookbook scripts of the documentation, so that they stay correct."""

import csv
import importlib.util
import pathlib

import pytest

from tests.live import data
from tests.live.test_wcs_overlay import custom_color_components

pytestmark = pytest.mark.live

COOKBOOK = pathlib.Path(__file__).resolve().parents[2] / "docs" / "source" / "cookbook"


def recipe(name):
    spec = importlib.util.spec_from_file_location(f"cookbook_{name}", COOKBOOK / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def restored(session):
    """The shared session, with the viewer, the channel map, the WCS overlay colors and the color blendings restored after the test."""
    mode, grid = session.viewer_mode, session.viewer_grid
    channel_map = session.channel_map
    channel_map_state = (channel_map.enabled, channel_map.columns, channel_map.rows)
    labels = channel_map.labels
    overlay = session.wcs
    global_color = overlay.global_.color
    custom = [(c, c.color, c.custom_color) for c in custom_color_components(overlay)]
    yield session
    for blending in session.color_blendings():
        blending.close()
    enabled, columns, rows = channel_map_state
    channel_map.set_enabled(enabled)
    channel_map.set_grid(columns=columns, rows=rows)
    channel_map.set_labels(*labels)
    session.set_viewer_grid(*grid)
    session.set_viewer_mode(mode)
    overlay.global_.set_color(global_color)
    for component, color, custom_color in custom:
        component.set_color(color)
        component.set_custom_color(custom_color)


def check_png(result, path):
    assert pathlib.Path(result.path) == path
    assert path.read_bytes().startswith(b"\x89PNG")
    assert result.width > 100 and result.height > 100


def test_moment0_contours(restored, tmp_path):
    output = tmp_path / "mom0.png"
    check_png(recipe("moment0_contours").figure(restored, "cube.fits", output, channels=(2, 12)), output)
    [mom0] = [image for image in restored.images() if image.file_name != "cube.fits"]
    assert len(mom0.contours.levels) == 4


@pytest.mark.skip(reason="the recipe sets the channel step, see CARTAvis/carta-frontend#2877")
def test_channel_map(restored, tmp_path):
    output = tmp_path / "channels.png"
    check_png(recipe("channel_map").figure(restored, "cube.fits", output, start_channel=2, columns=3, rows=2), output)
    assert not restored.channel_map.enabled
    # The start channel is kept when the channel map is enabled.
    assert restored.channel_map.start_channel == 2


def test_pv_diagram(restored, tmp_path):
    output = tmp_path / "pv.png"
    result = recipe("pv_diagram").figure(restored, "cube.fits", output, (4, 24), (28, 24))
    check_png(result, output)
    assert any(image.is_pv for image in restored.images())


def test_rgb_blending(restored, tmp_path):
    output = tmp_path / "rgb.png"
    check_png(
        recipe("rgb_blending").figure(restored, ["cube.fits", "image.fits", "matching-cube.fits"], output), output
    )
    [blending] = restored.color_blendings()
    assert len(blending.layers()) == 3


def test_spectrum(restored, tmp_path):
    output = tmp_path / "spectrum.csv"
    spectrum = recipe("spectrum").figure(restored, "cube.fits", output, (16, 24), (10, 10))
    rows = list(csv.reader(output.open()))
    assert rows[0][1] == "velocity (km/s)"
    assert len(rows) == data.CHANNELS + 1
    assert len(spectrum) == data.CHANNELS


def test_matched_images(restored, tmp_path):
    output = tmp_path / "pair.png"
    check_png(recipe("matched_images").figure(restored, ["cube.fits", "matching-cube.fits"], output), output)
    images = restored.images()
    assert images[0].is_spatial_reference and images[1].spatial_matching
