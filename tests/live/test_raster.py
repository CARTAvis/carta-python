"""Live tests of the raster settings."""

import pytest

from carta.constants import ClipRule, Colormap, Scaling
from carta.util import CartaActionFailed, CartaValidationFailed

from tests.live.test_channel_map import wait_for

np = pytest.importorskip("numpy")

pytestmark = pytest.mark.live


def test_pixel_grid_visible(session):
    raster = session.raster
    visible = raster.pixel_grid_visible
    try:
        for state in (not visible, visible):
            raster.set_pixel_grid_visible(state)
            assert raster.pixel_grid_visible is state
    finally:
        raster.set_pixel_grid_visible(visible)


@pytest.fixture
def noise(session, live_data):
    """An open cube with noise of 1 around 10, and a bright source in all channels but the first."""
    fits = pytest.importorskip("astropy.io.fits")
    data = np.random.default_rng(1).normal(10, 1, (5, 200, 200)).astype("f4")
    data[1:, 100, 100] = 1000
    data[4] = 0
    data[4, :10] = 7
    fits.writeto(live_data / "noise.fits", data, overwrite=True)
    image = session.open_image("noise.fits")
    yield image
    image.close()


def test_clip_rules(noise):
    raster = noise.raster
    raster.set_clip(rule=ClipRule.AUTO)
    assert (raster.clip_rule, raster.clip_rank) == (ClipRule.AUTO, None)
    assert raster.scaling is Scaling.LINEAR
    assert raster.clip == pytest.approx((7, 14.5), abs=0.7)

    noise.set_channel(1)
    raster.set_clip(rule=ClipRule.AUTO)
    assert raster.scaling is Scaling.ASINH
    assert raster.clip == pytest.approx((7, 1000), abs=0.2)
    assert raster.alpha == pytest.approx(3 / 993, rel=0.05)

    raster.set_clip(rule=ClipRule.ZSCALE)
    assert raster.scaling is Scaling.LINEAR
    assert raster.clip == pytest.approx((7, 16.8), abs=0.2)

    clip = raster.clip
    raster.set_scaling(Scaling.SQRT)
    assert (raster.clip_rule, raster.clip_rank, raster.clip) == (None, None, clip)
    raster.set_clip(rank=99.9)
    assert (raster.clip_rule, raster.clip_rank) == (None, 99.9)


def test_clip_range_from_a_region(noise):
    raster = noise.raster
    noise.set_channel(1)
    region = noise.regions.add_rectangle((40, 40), (40, 40))
    raster.set_clip(rank=100, region=region)
    assert raster.clip == pytest.approx((6.4, 13.6), abs=0.8)
    assert (raster.clip_region.region_id, raster.clip_rank) == (region.region_id, 100)
    assert noise.describe()["raster"]["clip_region_id"] == region.region_id
    # The range follows the region and the channel.
    region.set_center((100, 100))
    raster.set_clip(rank=100, region=region)
    assert raster.clip[1] == pytest.approx(1000)
    raster.set_clip(rule=ClipRule.AUTO, region=region)
    assert raster.scaling is Scaling.ASINH
    region.set_center((40, 40))
    assert wait_for(lambda: raster.clip[1] < 20, True)
    assert raster.scaling is Scaling.LINEAR
    region.set_center((1000, 1000))
    with pytest.raises(CartaValidationFailed, match="no pixels"):
        raster.set_clip(rank=99, region=region)
    raster.set_clip(rank=100)
    assert (raster.clip_region, raster.clip[1]) == (None, pytest.approx(1000))
    region.set_center((40, 40))
    raster.set_clip(rank=95, region=region)
    clip = raster.clip
    region.delete()
    assert wait_for(lambda: raster.clip_region is None, True)
    assert (raster.clip, raster.clip_rank) == (clip, None)


def test_clip_rule_without_noise(noise):
    noise.set_channel(4)
    raster = noise.raster
    raster.set_clip(rule=ClipRule.ZSCALE)
    assert raster.clip_rule is ClipRule.ZSCALE
    assert raster.clip == pytest.approx((0, 7), abs=0.1)


@pytest.mark.parametrize("colormap", [Colormap.TURBO, Colormap.TWILIGHT, Colormap.BERLIN, Colormap.CIVIDIS])
def test_new_colormaps(noise, colormap):
    noise.raster.set_colormap(colormap)
    assert noise.raster.colormap is colormap


def test_colormap_with_steps(noise):
    noise.raster.set_colormap(Colormap.BONE, num_steps=8)
    assert (noise.raster.colormap, noise.raster.num_steps) == (Colormap.BONE, 8)
    noise.raster.set_colormap(Colormap.VIRIDIS)
    assert noise.raster.num_steps is None


def test_matching_in_another_unit(session, live_data):
    fits = pytest.importorskip("astropy.io.fits")
    header = fits.Header()
    axes = (("RA---SIN", 10, -1e-4, "deg"), ("DEC--SIN", 0, 1e-4, "deg"), ("FREQ", 1e11, 1e9, "Hz"))
    for i, (name, value, step, unit) in enumerate(axes, 1):
        header.update({f"CTYPE{i}": name, f"CRVAL{i}": value, f"CDELT{i}": step, f"CRPIX{i}": 1, f"CUNIT{i}": unit})
    header.update(BMAJ=2 / 3600, BMIN=2 / 3600, BPA=0)
    values = np.random.default_rng(1).normal(0, 1, (3, 40, 40)).astype("f4")
    images = {}
    for name, unit, depth in (
        ("jy", "Jy/beam", 3),
        ("k", "K", 3),
        ("k1", "K", 1),
        ("count", "count", 3),
        ("none", "", 3),
    ):
        header["BUNIT"] = unit
        fits.writeto(live_data / f"unit-{name}.fits", values[:depth], header, overwrite=True)
        images[name] = session.open_image(f"unit-{name}.fits", append=bool(images))
    images["jy"].make_raster_scaling_reference()
    images["jy"].raster.set_clip(min=-1, max=2)
    kelvin = 1.222e6 / 100**2 / 2**2
    for name, factor in (("k", kelvin), ("k1", kelvin), ("none", 1)):
        images[name].set_raster_scaling_matching(True)
        assert images[name].raster.clip == pytest.approx((-factor, 2 * factor), rel=1e-3), name
    images["k"].raster.set_clip(min=0, max=kelvin)
    assert images["jy"].raster.clip == pytest.approx((0, 1), rel=1e-3)
    with pytest.raises(CartaActionFailed, match="no conversion from Jy/beam to count") as e:
        images["count"].set_raster_scaling_matching(True)
    assert e.value.reason == "no_unit_conversion"
