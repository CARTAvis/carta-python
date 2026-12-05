"""Live tests of the raster settings which are shared by all images."""

import pytest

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
