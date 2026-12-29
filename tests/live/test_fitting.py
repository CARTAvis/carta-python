"""Live tests of image fitting, compared with the Gaussian source of the test images."""

import math

import pytest

from carta.constants import Polarization, RegionType, Statistic
from carta.fitting import Gaussian
from carta.util import CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live

SIGMA = data.HEIGHT / 8
"""The standard deviation of the source, in pixels."""

FWHM = SIGMA * 2 * math.sqrt(2 * math.log(2))

BEAM_PIXELS = math.pi / (4 * math.log(2)) * 5 * 4
"""The area of the beam in pixels: the beam is 0.5 by 0.4 arcsec, and a pixel is 0.1 arcsec."""


def source_center(channel=0, channels=1):
    return data.WIDTH / 4 + channel * data.WIDTH / (2 * max(channels, 2)), data.HEIGHT / 2


def test_fit_the_source_of_an_image(session):
    image = session.open_image("image.fits")
    fit = image.fit_gaussians()
    assert len(fit) == 1 and fit.region_id is None and fit.channel == 0
    [source] = fit
    assert source.center == pytest.approx(source_center(), abs=1e-3)
    assert source.amplitude == pytest.approx(1, rel=1e-3)
    assert source.fwhm == pytest.approx((FWHM, FWHM), rel=1e-3)
    assert source.fwhm_arcsec == pytest.approx((FWHM / 10, FWHM / 10), rel=1e-3)
    assert source.center_world is not None
    assert source.integrated_flux == pytest.approx(2 * math.pi * SIGMA**2 / BEAM_PIXELS, rel=1e-2)
    assert source.errors.center[0] is not None and source.errors.center[0] < 1e-2
    assert fit.unit == "Jy/beam" and fit.offset == 0 and fit.offset_error == 0
    assert fit.flux_unit == "Jy" and len(fit.initial_values) == 1
    assert fit.initial_values[0].center == pytest.approx(source_center(), abs=3)
    assert fit.model_image is None and fit.residual_image is None
    assert fit.log


def test_draw_the_fitted_components(session):
    image = session.open_image("image.fits")
    fit = image.fit_gaussians(1)
    [ellipse] = fit.show()
    assert ellipse.region_type == RegionType.ANNELLIPSE and ellipse.name == "Fit 1"
    assert ellipse.center == pytest.approx(fit[0].center)
    assert ellipse.semi_axes == pytest.approx((fit[0].fwhm[0] / 2, fit[0].fwhm[1] / 2))
    assert ellipse.rotation % 360 == pytest.approx(fit[0].angle % 360, abs=1e-3)
    assert ellipse.region_id in {a.id for a in session.added()}


def test_fit_makes_model_and_residual_images(session):
    image = session.open_image("image.fits")
    fit = image.fit_gaussians(model_image=True, residual_image=True)
    assert fit.model_image is not None and fit.residual_image is not None
    assert {i.image_id for i in session.images()} == {
        image.image_id,
        fit.model_image.image_id,
        fit.residual_image.image_id,
    }
    assert session.active_view.image_id == image.image_id
    model = fit.model_image.statistics()
    assert model[Statistic.MAX] == pytest.approx(1, rel=1e-3)
    residual = fit.residual_image.statistics()
    assert abs(residual[Statistic.MAX]) < 1e-3 and abs(residual[Statistic.MIN]) < 1e-3


def test_fit_a_channel_in_a_region_with_initial_values(session):
    cube = session.open_image("cube.fits")
    cube.set_channel(5)
    x, y = source_center(5, data.CHANNELS)
    box = cube.regions.add_rectangle((x, y), (40, 40))
    fit = box.fit_gaussians([Gaussian((x + 2, y - 1), 1, (FWHM, FWHM), "10deg", fixed={"fwhm"})], solver="QR")
    [source] = fit
    assert fit.region_id == box.region_id and fit.channel == 5
    assert source.center == pytest.approx((x, y), abs=1e-3)
    assert source.fwhm == pytest.approx((FWHM, FWHM))
    assert source.errors.fwhm == (0, 0)


def test_fit_another_channel_and_polarization(session):
    image = session.open_image("iquv.fits")
    fit = image.fit_gaussians(channel=2, polarization=Polarization.U)
    assert (fit.channel, fit.polarization, image.channel) == (2, Polarization.U, 0)
    expected = data._source(data.WIDTH, data.HEIGHT, 4, 4)[2, 2].max()
    assert fit[0].center == pytest.approx(source_center(2, 4), abs=1e-2)
    assert fit[0].amplitude == pytest.approx(expected, rel=1e-3)


def test_fit_with_the_offset(session):
    image = session.open_image("image.fits")
    fit = image.fit_gaussians(offset=0.1, fit_offset=True)
    assert fit.offset == pytest.approx(0, abs=1e-3)
    assert fit.offset_error is not None


def test_fit_of_a_line_region_is_refused(session):
    image = session.open_image("image.fits")
    line = image.regions.add_line((10, 10), (30, 30))
    with pytest.raises(CartaValidationFailed, match="no closed region"):
        image.fit_gaussians(region=line)
