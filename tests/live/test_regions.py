"""Live tests of regions."""

import pytest

from carta.constants import RegionType
from carta.region import AnnulusRegion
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


def _arcsec(values):
    return [AngularSize.from_string(value).arcsec for value in values]


def test_annulus_axes_match_the_frontend(session):
    image = session.open_image("image.fits")
    annulus = image.regions.add_annulus((32, 24), (10, 6), (5, 3), rotation=30)
    ellipse = image.regions.add_ellipse((32, 24), (10, 6), rotation=30)

    assert isinstance(annulus, AnnulusRegion)
    assert annulus.region_type == RegionType.ANNULUS
    assert annulus.region_type.label == "Annulus"
    assert annulus.center == pytest.approx((32, 24))
    assert annulus.rotation == pytest.approx(30)
    assert annulus.semi_axes == pytest.approx((10, 6))
    assert annulus.inner_semi_axes == pytest.approx((5, 3))
    assert annulus.size == pytest.approx(ellipse.size)
    # The image has square pixels of 0.1 arcseconds.
    assert _arcsec(annulus.wcs_semi_axes) == pytest.approx([1.0, 0.6])
    assert _arcsec(annulus.wcs_inner_semi_axes) == pytest.approx([0.5, 0.3])
    assert _arcsec(annulus.wcs_size) == pytest.approx(_arcsec(ellipse.wcs_size))

    [listed] = [region for region in image.regions.list() if region.region_id == annulus.region_id]
    assert isinstance(listed, AnnulusRegion)


def test_annulus_inner_ellipse_follows_the_outer_one(session):
    image = session.open_image("image.fits")
    annulus = image.regions.add_annulus((32, 24), (10, 6), (5, 3))

    annulus.set_semi_axes((20, 12))
    assert annulus.semi_axes == pytest.approx((20, 12))
    assert annulus.inner_semi_axes == pytest.approx((10, 6))

    annulus.set_inner_semi_axes((4, 2.4))
    assert annulus.inner_semi_axes == pytest.approx((4, 2.4))
    assert annulus.semi_axes == pytest.approx((20, 12))


def test_annulus_annotation_from_angular_sizes(session):
    image = session.open_image("image.fits")
    annotation = image.regions.add_annulus((32, 24), ('1"', '0.6"'), ('0.5"', '0.3"'), annotation=True)

    assert annotation.region_type == RegionType.ANNANNULUS
    assert annotation.region_type.label == "Annulus - Ann"
    assert annotation.semi_axes == pytest.approx((10, 6))
    assert annotation.inner_semi_axes == pytest.approx((5, 3))


@pytest.mark.parametrize("rotation", [0, 30, 90])
def test_annulus_angular_sizes_on_rectangular_pixels(session, rotation):
    image = session.open_image("rectangular-pixels.fits")
    annulus = image.regions.add_annulus((32, 24), ('2"', '1.2"'), ('1"', '0.6"'), rotation=rotation)

    # The frontend gives the angular sizes along the axes of the annulus, so they match the values given.
    assert _arcsec(annulus.wcs_semi_axes) == pytest.approx([2.0, 1.2])
    assert _arcsec(annulus.wcs_inner_semi_axes) == pytest.approx([1.0, 0.6])
    assert _arcsec(annulus.wcs_size) == pytest.approx([2.4, 4.0])

    annulus.set_semi_axes(('4"', '2.4"'))
    assert _arcsec(annulus.wcs_semi_axes) == pytest.approx([4.0, 2.4])
    assert _arcsec(annulus.wcs_inner_semi_axes) == pytest.approx([2.0, 1.2])

    annulus.set_inner_semi_axes(('1"', '0.6"'))
    assert _arcsec(annulus.wcs_inner_semi_axes) == pytest.approx([1.0, 0.6])

    annulus.set_size(('1.2"', '2"'))
    assert _arcsec(annulus.wcs_size) == pytest.approx([1.2, 2.0])
