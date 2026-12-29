"""Live tests of offset coordinates, and of what CARTA refuses."""

import pytest

from carta.util import CartaActionFailed, CartaValidationFailed

pytestmark = pytest.mark.live


def test_show_and_hide(session):
    image = session.open_image("image.fits")
    image.set_offset_coordinates()
    assert image.offset_coordinates and image.offset_center is not None
    image.set_offset_coordinates(True, 10, 12.5)
    assert image.offset_center == pytest.approx((10, 12.5))
    # Without a center, the last one is kept.
    image.set_offset_coordinates(False)
    assert not image.offset_coordinates and image.offset_center is None
    image.set_offset_coordinates()
    assert image.offset_center == pytest.approx((10, 12.5))


def test_an_image_without_wcs(session):
    image = session.open_image("no-wcs.fits")
    with pytest.raises(CartaValidationFailed, match="valid WCS") as e:
        image.set_offset_coordinates()
    assert e.value.parameter == "enabled" and not image.offset_coordinates
    image.set_offset_coordinates(False)


def test_a_center_which_is_not_on_the_sky(session):
    image = session.open_image("image.fits")
    with pytest.raises(CartaValidationFailed, match="not on the sky"):
        image.set_offset_coordinates(True, 1e9, 1e9)
    assert not image.offset_coordinates


def test_a_view_which_is_not_on_the_sky(session):
    image = session.open_image("image.fits")
    image.set_center(1e9, 1e9)
    session.alerts()
    with pytest.raises(CartaActionFailed, match="give a center") as e:
        image.set_offset_coordinates()
    assert e.value.reason == "center_not_on_sky" and not image.offset_coordinates
    # The toast is for the button of the GUI.
    assert session.alerts() == []
    image.set_offset_coordinates(True, 10, 10)
    assert image.offset_coordinates
    image.set_offset_coordinates(False)
    assert not image.offset_coordinates
