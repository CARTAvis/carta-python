"""Live tests of the raster scaling parameters, which must match the ranges of the frontend."""

import pytest

from carta.constants import Scaling
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live

RANGES = {
    Scaling.LOG: (0.1, 1000000),
    Scaling.POWER: (0.000001, 1000000),
    Scaling.SINH: (0.05, 3),
    Scaling.ASINH: (0.000001, 3),
}


def test_alpha_at_the_ends_of_each_range(session):
    raster = session.open_image("image.fits").raster
    for scaling, (low, high) in RANGES.items():
        for alpha in (low, high):
            raster.set_scaling(scaling, alpha=alpha)
            assert raster.scaling is scaling
            # The frontend would clamp a value outside its range.
            assert raster.alpha == pytest.approx(alpha)


def test_gamma_is_kept_with_another_scaling(session):
    raster = session.open_image("image.fits").raster
    raster.set_scaling(Scaling.GAMMA, gamma=0.05)
    raster.set_scaling(Scaling.LOG, alpha=500)
    assert raster.gamma == pytest.approx(0.05)
    assert raster.alpha == pytest.approx(500)
    with pytest.raises(CartaValidationFailed, match="does not use an alpha value"):
        raster.set_scaling(Scaling.GAMMA, alpha=1)
    assert raster.gamma == pytest.approx(0.05)
