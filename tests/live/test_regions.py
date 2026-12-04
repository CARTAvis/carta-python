"""Live tests of regions."""

import pytest

from carta.units import AngularSize

pytestmark = pytest.mark.live


def test_ellipse_wcs_size_has_the_format_of_the_other_regions(session):
    image = session.open_image("image.fits")
    ellipse = image.regions.add_ellipse((5, 5), (2, 3))
    rectangle = image.regions.add_rectangle((5, 5), ellipse.size)

    assert ellipse.wcs_size == rectangle.wcs_size
    for value in ellipse.wcs_size:
        assert isinstance(value, str) and value.endswith('"')
        AngularSize.from_string(value)
