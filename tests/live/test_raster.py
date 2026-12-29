"""Live tests of the raster settings."""

import numpy as np
import pytest

from carta.constants import ClipRule, Colormap, Scaling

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
