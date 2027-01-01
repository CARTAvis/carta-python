"""Live tests of the WCS overlay colors and the publication style."""

import pytest

from carta.constants import CoordinateSystem, NumberFormat, PaletteColor
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def custom_color_components(overlay):
    return [
        overlay.title,
        overlay.grid,
        overlay.border,
        overlay.ticks,
        overlay.axes,
        overlay.numbers,
        overlay.labels,
        overlay.colorbar,
        overlay.colorbar.border,
        overlay.colorbar.ticks,
        overlay.colorbar.numbers,
        overlay.colorbar.label,
    ]


@pytest.fixture
def overlay(session):
    """The WCS overlay of the shared session, with its colors restored after the test."""
    overlay = session.wcs
    components = custom_color_components(overlay)
    global_color = overlay.global_.color
    custom = [(component, component.color, component.custom_color) for component in components]
    yield overlay
    overlay.global_.set_color(global_color)
    for component, color, custom_color in custom:
        component.set_color(color)
        component.set_custom_color(custom_color)


def test_publication_style(session, overlay):
    session.open_image("cube.fits")
    components = custom_color_components(overlay)
    # Every component starts with a custom color, so that each of them must be turned off.
    for component in components:
        component.set_color(PaletteColor.RED)
    assert all(component.custom_color for component in components)
    overlay.set_publication_style()
    assert overlay.global_.color is PaletteColor.BLACK
    assert not any(component.custom_color for component in components)
    # The custom colors are kept, only turned off.
    assert all(component.color is PaletteColor.RED for component in components)


def test_publication_style_is_kept_when_an_image_opens(session, overlay):
    session.open_image("cube.fits")
    overlay.set_publication_style()
    session.open_image("image.fits", append=True)
    assert overlay.global_.color is PaletteColor.BLACK
    assert not any(component.custom_color for component in custom_color_components(overlay))


def test_publication_style_with_a_hex_color(session, overlay, tmp_path):
    session.open_image("cube.fits")
    session.export_png(tmp_path / "before.png", background="white", width=400, height=300)
    overlay.set_publication_style("#000000")
    assert overlay.global_.color == "#000000"
    session.export_png(tmp_path / "figure.png", background="white", width=400, height=300)
    # The overlay is drawn in another color than before.
    assert (tmp_path / "figure.png").read_bytes() != (tmp_path / "before.png").read_bytes()


def test_beam_color_which_is_not_in_the_palette(session):
    image = session.open_image("cube.fits")
    image.wcs.beam.set_color("#123456")
    assert image.wcs.beam.color == "#123456"


def test_settings_at_the_ends_of_their_ranges(session, overlay):
    session.open_image("cube.fits")
    before = overlay.grid.width, overlay.colorbar.border.width, overlay.colorbar.ticks.density, overlay.title.font_size
    try:
        for grid, border, density, font_size in ((0.001, 0.5, 0.2, 7), (45, 30, 20, 96)):
            overlay.grid.set_width(grid)
            overlay.colorbar.border.set_width(border)
            overlay.colorbar.ticks.set_density(density)
            overlay.title.set_font_size(font_size)
            assert (overlay.grid.width, overlay.colorbar.border.width) == (grid, border)
            assert (overlay.colorbar.ticks.density, overlay.title.font_size) == (density, font_size)
        for setter, value, parameter in (
            (overlay.grid.set_width, 0, "width"),
            (overlay.colorbar.border.set_width, 0.4, "width"),
            (overlay.colorbar.ticks.set_density, 21, "density"),
            (overlay.title.set_font_size, 6, "font_size"),
            (overlay.colorbar.label.set_rotation, 0, "rotation"),
        ):
            with pytest.raises(CartaValidationFailed) as e:
                setter(value)
            assert e.value.parameter == parameter
        assert (overlay.grid.width, overlay.title.font_size) == (45, 96)
    finally:
        overlay.grid.set_width(before[0])
        overlay.colorbar.border.set_width(before[1])
        overlay.colorbar.ticks.set_density(before[2])
        overlay.title.set_font_size(before[3])


@pytest.mark.parametrize("files", [("galactic.fits", "image.fits"), ("image.fits", "galactic.fits")])
def test_each_image_has_the_coordinate_system_of_its_file(session, files):
    from astropy.coordinates import SkyCoord

    images = {file: session.open_image(file, append=i > 0) for i, file in enumerate(files)}
    middles = {
        "galactic.fits": SkyCoord(30, 5, unit="deg", frame="galactic"),
        "image.fits": SkyCoord(270, -22, unit="deg", frame="icrs"),
    }
    systems = {"galactic.fits": CoordinateSystem.GALACTIC, "image.fits": CoordinateSystem.ICRS}
    middle = ((data.WIDTH - 1) / 2, (data.HEIGHT - 1) / 2)
    for file, image in images.items():
        [(x, y)] = image.to_world_coordinate_points([middle])
        assert (x.system, y.system) == (systems[file], systems[file])
        [position] = image.to_world_coordinate_points([middle], output="skycoord")
        assert position.separation(middles[file]).arcsec < 0.001
        # The position is given in the system of the other image.
        other = middles[file].icrs if file == "galactic.fits" else middles[file].galactic
        assert image.from_world_coordinate_points([other]) == [pytest.approx(middle, abs=0.3)]
        region = image.regions.add_point(middle)
        assert region.wcs_center == (x, y)

        image.make_active()
        assert session.wcs.global_.effective_coordinate_system is systems[file]
        expected = NumberFormat.DEGREES if file == "galactic.fits" else NumberFormat.HMS
        assert session.wcs.numbers.format[0] is expected


@pytest.mark.parametrize("is_last", [True, False])
@pytest.mark.parametrize("system", [CoordinateSystem.FK5, CoordinateSystem.FK4])
def test_a_chosen_system_has_its_standard_equinox(session, system, is_last):
    from astropy.coordinates import FK4, FK5, SkyCoord
    from astropy.time import Time

    files = [f"{system.value.lower()}-1975.fits", "image.fits"]
    opened = {file: session.open_image(file, append=i > 0) for i, file in enumerate(files[::-1] if is_last else files)}
    image = opened[files[0]]
    if system is CoordinateSystem.FK5:
        own, standard = FK5(equinox="J1975"), FK5(equinox="J2000")
    else:
        own, standard = FK4(equinox="B1975", obstime=Time(42413, format="mjd")), FK4(equinox="B1950", obstime="B1950")
    middle = ((data.WIDTH - 1) / 2, (data.HEIGHT - 1) / 2)
    expected = SkyCoord(270, -22, unit="deg", frame=own)
    try:
        for chosen, frame in ((CoordinateSystem.AUTO, own), (system, standard)):
            session.wcs.global_.set_coordinate_system(chosen)
            [(x, y)] = image.to_world_coordinate_points([middle])
            position = expected.transform_to(frame).spherical
            # CARTA and astropy convert between the systems with small differences, up to about 0.02 arcsec.
            assert (x.degrees, y.degrees) == pytest.approx((position.lon.deg, position.lat.deg), abs=1e-5)
            [sky] = image.to_world_coordinate_points([middle], output="skycoord")
            assert abs((sky.equinox - frame.equinox).jd) < 0.01
            assert sky.separation(expected).arcsec < 0.05
            assert image.from_world_coordinate_points([expected]) == [pytest.approx(middle, abs=0.5)]
    finally:
        session.wcs.global_.set_coordinate_system(CoordinateSystem.AUTO)
