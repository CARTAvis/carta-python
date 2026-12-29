"""Live tests of the raster scaling parameters, which must match the ranges of the frontend."""

import pytest

from carta.constants import Scaling
from carta.raster import ALPHA_RANGES
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


def test_alpha_at_the_ends_of_each_range(session):
    raster = session.open_image("image.fits").raster
    for scaling, (low, high) in ALPHA_RANGES.items():
        for alpha in (low, high):
            raster.set_scaling(scaling, alpha=alpha)
            assert raster.scaling is scaling
            assert raster.alpha == pytest.approx(alpha)
        for alpha in (low * 0.9, high * 1.1):
            with pytest.raises(CartaValidationFailed) as e:
                raster.set_scaling(scaling, alpha=alpha, gamma=2)
            assert e.value.parameter == "alpha" and raster.gamma != 2


def test_gamma_is_kept_with_another_scaling(session):
    raster = session.open_image("image.fits").raster
    raster.set_scaling(Scaling.GAMMA, gamma=0.05)
    raster.set_scaling(Scaling.LOG, alpha=500)
    assert raster.gamma == pytest.approx(0.05)
    assert raster.alpha == pytest.approx(500)
    with pytest.raises(CartaValidationFailed, match="does not use an alpha value"):
        raster.set_scaling(Scaling.GAMMA, alpha=1)
    assert raster.gamma == pytest.approx(0.05)
