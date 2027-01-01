"""Live tests of regions."""

import pytest

from carta.constants import Moment, RegionType, Statistic
from carta.region import AnnularRegion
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


def test_annulus(session):
    image = session.open_image("image.fits")
    ring = image.regions.add_annulus((20, 20), (12, 6), (8, 4), name="ring")
    assert (ring.region_type, ring.name) == (RegionType.ANNULUS, "ring")
    assert (ring.semi_axes, ring.inner_semi_axes) == ((12, 6), (8, 4))
    [found] = [r for r in image.regions.list() if r == ring]
    assert isinstance(found, AnnularRegion)

    outer = image.regions.add_ellipse((20, 20), (12, 6)).statistics()
    inner = image.regions.add_ellipse((20, 20), (8, 4)).statistics()
    between = ring.statistics()
    assert between[Statistic.NUM_PIXELS] == pytest.approx(
        outer[Statistic.NUM_PIXELS] - inner[Statistic.NUM_PIXELS], abs=8
    )
    assert between[Statistic.SUM] == pytest.approx(outer[Statistic.SUM] - inner[Statistic.SUM], rel=0.1)

    ring.set_semi_axes((6, 3))
    assert ring.inner_semi_axes == pytest.approx((4, 2))
    ring.set_inner_semi_axes((2, 1))
    assert (ring.semi_axes, ring.inner_semi_axes) == ((6, 3), (2, 1))
    ring.set_axes(("3arcsec", "3arcsec"), ("1arcsec", "1arcsec"))
    assert float(ring.wcs_inner_semi_axes[0].strip('"')) == pytest.approx(1, rel=1e-3)
    axes = ring.semi_axes
    for wrong, parameter in (
        ((axes[0] * 2, axes[1] * 2), "inner_semi_axes"),
        ((axes[0] / 2, axes[1] / 4), "inner_semi_axes"),
    ):
        with pytest.raises(CartaValidationFailed) as e:
            ring.set_inner_semi_axes(wrong)
        assert e.value.parameter == parameter
    assert ring.semi_axes == axes
    with pytest.raises(CartaValidationFailed, match="smaller"):
        image.regions.add_annulus((20, 20), (4, 4), (5, 5))
    ring.set_rotation(30)
    assert ring.rotation == 30

    [state] = [r for r in session.describe(details=True)["images"][0]["regions"] if r["region_id"] == ring.region_id]
    assert state["inner_size"] == pytest.approx(ring.inner_semi_axes)
    assert image.regions.add_annulus((20, 20), (5, 5), (2, 2), annotation=True).region_type is RegionType.ANNANNULUS


def test_spectrum_and_moment_of_an_annulus(session):
    cube = session.open_image("cube.fits")
    x, y = (size // 2 for size in (cube.width, cube.height))
    ring = cube.regions.add_annulus((x, y), (6, 6), (3, 3))
    profile = ring.spectral_profile()
    assert len(profile.y) == cube.depth
    assert ring.histogram().counts.sum() == ring.statistics()[Statistic.NUM_PIXELS]
    [moment] = cube.moments.generate([Moment.INTEGRATED], region=ring).values()
    moment.close()


@pytest.fixture
def matched_images(session):
    """Two images of the same sky. The second one has pixels of twice the size, is turned by 90 degrees, and follows the first one."""
    first = session.open_image("image.fits")
    second = session.open_image("rotated.fits", append=True)
    first.make_spatial_reference()
    second.set_spatial_matching(True)
    yield first, second
    second.set_spatial_matching(False)


def test_a_region_of_a_matched_image_has_the_place_and_size_on_the_sky_which_were_given(matched_images):
    first, second = matched_images
    pixel = (40, 15)
    [world] = first.to_world_coordinate_points([pixel])
    # The same place has other pixels on the second image.
    assert second.from_world_coordinate_points([world])[0] != pytest.approx(pixel, abs=5)

    region = second.regions.add_rectangle(world, ("2arcsec", "1arcsec"))
    assert second.regions.owner == first
    assert region.center == pytest.approx(pixel, abs=1e-3)
    assert region.size == pytest.approx((20, 10), rel=1e-3)
    assert [value.degrees for value in region.wcs_center] == pytest.approx([value.degrees for value in world], abs=1e-7)
    assert [AngularSize.from_string(value).arcsec for value in region.wcs_size] == pytest.approx((2, 1), rel=1e-3)

    region.set_center(world)
    region.set_size(("1arcsec", "2arcsec"))
    assert region.center == pytest.approx(pixel, abs=1e-3) and region.size == pytest.approx((10, 20), rel=1e-3)


def test_the_ellipse_of_a_fit_is_on_the_source_of_a_matched_image(matched_images, session):
    first, second = matched_images
    fit = second.fit_gaussians()
    [ellipse] = fit.show()
    [expected] = first.fit_gaussians().show()
    assert ellipse.center == pytest.approx(expected.center, abs=0.05)
    assert sorted(ellipse.semi_axes) == pytest.approx(sorted(expected.semi_axes), rel=0.02)
    # The pixels of the fit are those of the second image.
    assert fit[0].center != pytest.approx(ellipse.center, abs=2)
