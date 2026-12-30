"""Live tests of old reports about several images: matched channels, the center of an image which is not active, and the place of the beams."""

import struct
import time
import zlib

import pytest

from carta.constants import CoordinateSystem, GridMode, PanelMode
from tests.live import data

pytestmark = pytest.mark.live


def read_png(path):
    """The pixels of a PNG file with 8 bits per channel, as an array (y, x, channel)."""
    import numpy as np

    content = path.read_bytes()
    position, compressed = 8, b""
    while position < len(content):
        length, kind = struct.unpack(">I4s", content[position : position + 8])
        chunk = content[position + 8 : position + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", chunk[:10])
            assert depth == 8
            size = {2: 3, 6: 4}[color]
        elif kind == b"IDAT":
            compressed += chunk
        position += length + 12
    raw = np.frombuffer(zlib.decompress(compressed), np.uint8).reshape(height, 1 + width * size)
    image = np.zeros((height, width * size), np.uint8)
    previous = np.zeros(width * size, np.uint8)
    for y in range(height):
        kind, line = raw[y, 0], raw[y, 1:].copy()
        if kind == 2:
            line += previous
        elif kind:
            values, above = line.tolist(), previous.tolist()
            for x in range(width * size):
                a = values[x - size] if x >= size else 0
                b, c = above[x], above[x - size] if x >= size else 0
                if kind == 1:
                    predicted = a
                elif kind == 3:
                    predicted = (a + b) // 2
                else:
                    p = a + b - c
                    predicted = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
                values[x] = (values[x] + predicted) & 255
            line = np.array(values, np.uint8)
        image[y] = previous = line
    return image.reshape(height, width, size)


@pytest.fixture
def side_by_side(session):
    """Show all the images next to each other, and restore the view after the test."""

    def show(columns):
        session.set_viewer_grid(rows=1, columns=columns, grid_mode=GridMode.FIXED)
        session.set_viewer_mode(PanelMode.MULTIPLE)

    mode, (rows, columns, grid_mode) = session.viewer_mode, session.viewer_grid
    system = session.wcs.global_.coordinate_system
    yield show
    if grid_mode in (GridMode.FIXED, GridMode.DYNAMIC):
        session.set_viewer_grid(rows=rows, columns=columns, grid_mode=grid_mode)
    session.set_viewer_mode(mode)
    session.wcs.global_.set_coordinate_system(system)


@pytest.mark.parametrize("active", [0, 1])
def test_the_channel_of_either_matched_image_changes_both(session, side_by_side, tmp_path, active):
    """carta-python issue 148"""
    first = session.open_image("cube.fits")
    second = session.open_image("matching-cube.fits", append=True)
    second.set_cube_matching(True)
    side_by_side(2)
    session.set_view_size(700, 350)
    [first, second][active].make_active()

    def figure(name, image, channel):
        # From another channel each time, so that a panel which is not drawn again is noticed.
        first.set_channel(0)
        session.export_png(tmp_path / f"before-{name}", background="white")
        image.set_channel(channel)
        session.export_png(tmp_path / name, background="white")
        assert (first.channel, second.channel) == (5, 5 + data.MATCHING_SHIFT)
        return (tmp_path / f"before-{name}").read_bytes(), (tmp_path / name).read_bytes()

    before, after = figure("first.png", first, 5)
    assert before != after
    assert figure("second.png", second, 5 + data.MATCHING_SHIFT) == (before, after)


@pytest.fixture
def other_field(live_data):
    """An image of another part of the sky than the other images."""
    from astropy.io import fits

    path = live_data / "other-field.fits"
    if not path.exists():
        with fits.open(live_data / "image.fits") as hdus:
            hdus[0].header["CRVAL1"], hdus[0].header["CRVAL2"] = 107.0, -11.0
            hdus.writeto(path)
    return path.name


@pytest.mark.parametrize("is_active", [True, False])
def test_the_center_of_an_image_in_another_coordinate_system(session, side_by_side, other_field, is_active):
    """carta-python issue 125"""
    from astropy.coordinates import SkyCoord

    first = session.open_image(other_field)
    second = session.open_image("image.fits", append=True)
    (first if is_active else second).make_active()
    before = second.center
    place = (20, 30)
    [(ra, dec)] = first.to_world_coordinate_points([place])
    position = SkyCoord(str(ra), str(dec))
    for system in (CoordinateSystem.GALACTIC, CoordinateSystem.FK5, CoordinateSystem.ICRS):
        session.wcs.global_.set_coordinate_system(system)
        first.set_center(0, 0)
        first.set_center(position)
        # CARTA and astropy convert between the systems with small differences, up to about 0.02 arcsec.
        assert first.center == pytest.approx(place, abs=0.3), system
    galactic = position.galactic
    session.wcs.global_.set_coordinate_system(CoordinateSystem.GALACTIC)
    first.set_center(0, 0)
    first.set_center(f"{galactic.l.deg}deg", f"{galactic.b.deg}deg")
    assert first.center == pytest.approx(place, abs=0.3)
    assert second.center == before


def test_the_labels_after_a_change_of_an_image_which_is_not_active(session, side_by_side, other_field, tmp_path):
    """carta-python issue 125: the labels were wrong when the image became active only after the change."""
    figures = []
    for is_active in (True, False):
        first = session.open_image(other_field, append=False)
        second = session.open_image("image.fits", append=True)
        session.wcs.global_.set_coordinate_system(CoordinateSystem.AUTO)
        session.set_viewer_mode(PanelMode.SINGLE)
        session.set_view_size(500, 400)
        (first if is_active else second).make_active()
        session.wcs.global_.set_coordinate_system(CoordinateSystem.GALACTIC)
        first.set_center("224.5972deg", "-1.3710deg")
        first.set_zoom_level(4)
        first.make_active()
        session.export_png(tmp_path / f"{is_active}.png", background="white")
        figures.append((tmp_path / f"{is_active}.png").read_bytes())
    assert figures[0] == figures[1]


@pytest.mark.parametrize("count", [2, 3])
def test_the_beam_of_each_panel_is_at_the_same_place(session, side_by_side, tmp_path, count):
    """carta-python issue 43"""
    import numpy as np

    images = [session.open_image("image.fits")]
    side_by_side(count)
    session.set_view_size(300 * count, 300)
    for _ in range(count - 1):
        images.append(session.open_image("image.fits", append=True))
    for image in images:
        image.zoom_to_fit()
        image.wcs.beam.set_color("#ff00ff")
    session.export_png(tmp_path / "beams.png", background="white")
    pixels = read_png(tmp_path / "beams.png").astype(int)
    is_beam = (pixels[..., 0] > 180) & (pixels[..., 1] < 90) & (pixels[..., 2] > 180)
    panel = pixels.shape[1] // count
    places = []
    for i in range(count):
        y, x = np.nonzero(is_beam[:, i * panel : (i + 1) * panel])
        assert len(x), f"panel {i} has no beam"
        places.append((x.min(), x.max(), y.min(), y.max()))
    assert np.ptp(places, axis=0).max() <= 2


@pytest.mark.parametrize("active", [0, 1])
def test_the_value_at_the_cursor_follows_the_channel_while_a_region_is_selected(session, active):
    """Without a move of the mouse, the value stayed that of the old channel."""
    images = [session.open_image("cube.fits"), session.open_image("matching-cube.fits", append=True)]
    images[1].set_spatial_matching(True)
    images[1].set_spectral_matching(True)
    images[active].make_active()
    driver = session._browser.driver

    def value_after(channel):
        images[active].set_channel(channel)
        for _ in range(30):
            shown = driver.execute_script(
                "const f = app.activeFrame; return [f.isCursorValueCurrent, f.cursorValue?.channel, f.cursorValue?.value]"
            )
            if shown[:2] == [True, channel]:
                break
            time.sleep(0.1)
        assert shown[:2] == [True, channel]
        return shown[2]

    before = value_after(5)
    driver.execute_script("""
        const {regionSet} = app.activeFrame.spatialReference ?? app.activeFrame;
        const region = regionSet.addEllipticalRegion({x: 30, y: 20}, 8, 8);
        regionSet.selectRegionFromList(region, regionSet.regions);
    """)
    assert value_after(4) != before
    assert value_after(5) == before
