"""Live tests of regions."""

import pytest

from carta.units import AngularSize
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


def test_ellipse_wcs_size_has_the_format_of_the_other_regions(session):
    image = session.open_image("image.fits")
    ellipse = image.regions.add_ellipse((5, 5), (2, 3))
    rectangle = image.regions.add_rectangle((5, 5), ellipse.size)

    assert ellipse.wcs_size == rectangle.wcs_size
    for value in ellipse.wcs_size:
        assert isinstance(value, str) and value.endswith('"')
        AngularSize.from_string(value)


def test_region_ids_are_unique_in_a_session(session):
    first = session.open_image("image.fits")
    second = session.open_image("image.fits", append=True)
    a = first.regions.add_rectangle((5, 5), (2, 2))
    b = second.regions.add_rectangle((5, 5), (2, 2))

    # The images are not matched, so each has its own regions, but the IDs do not repeat.
    assert a.region_id != b.region_id
    assert a != b
    assert first.regions.get(a.region_id) == a
    assert {r for r in second.regions.list() if r.region_id != 0} == {b}


def test_handles_are_equal_and_repr_sends_no_request(session, mocker):
    image = session.open_image("image.fits")
    assert image in session.images()
    assert session.active_view == image

    call_action = mocker.spy(session, "call_action")
    assert repr(image).startswith(f"Image(image_id={image.image_id}")
    call_action.assert_not_called()


def test_a_rotation_which_carta_cannot_keep_is_refused(session):
    # The axes of this image are RA and frequency, so its pixels are not square.
    image = session.open_image("swapped.fits")
    with pytest.raises(CartaValidationFailed, match="not square") as e:
        image.regions.add_ellipse((20, 8), (4, 2), rotation=30)
    assert (e.value.reason, e.value.parameter) == ("rotation_unsupported", "rotation")
    ellipse = image.regions.add_ellipse((20, 8), (4, 2))
    with pytest.raises(CartaValidationFailed, match="not square"):
        ellipse.set_rotation(30)
    with pytest.raises(CartaValidationFailed, match="not square"):
        ellipse.rotate(10)
    ellipse.set_rotation(0)
    assert ellipse.rotation == 0

    plain = session.open_image("no-wcs.fits").regions.add_ellipse((20, 20), (4, 2), rotation=30)
    assert plain.rotation == 30
