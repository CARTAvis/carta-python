"""Live tests of the WCS overlay colors and the publication style."""

import pytest

from carta.constants import PaletteColor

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
