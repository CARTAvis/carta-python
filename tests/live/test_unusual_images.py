"""Live tests of images whose pixels are not square, or that have a time axis."""

import numpy as np
import pytest

from carta.constants import SpectralType

fits = pytest.importorskip("astropy.io.fits")

pytestmark = pytest.mark.live

ARCSEC = 1 / 3600


@pytest.fixture
def write(live_data, request):
    """Write an image with sky axes, and then the other *axes*, each with its type, first value, step and unit."""

    def func(name, data, pixel_size=(1, 1), axes=()):
        height, width = data.shape[-2:]
        header = fits.Header()
        sky = [
            ("RA---TAN", 150, -pixel_size[0] * ARCSEC, "deg", width / 2),
            ("DEC--TAN", 2, pixel_size[1] * ARCSEC, "deg", height / 2),
        ]
        for i, (ctype, value, step, unit, pixel) in enumerate([*sky, *((*axis, 1) for axis in axes)], start=1):
            header[f"CTYPE{i}"], header[f"CRVAL{i}"], header[f"CDELT{i}"] = ctype, value, step
            header[f"CUNIT{i}"], header[f"CRPIX{i}"] = unit, pixel
        path = live_data / name
        request.addfinalizer(lambda: path.unlink(missing_ok=True))
        fits.writeto(path, data.astype("f4"), header, overwrite=True)
        return name

    return func


def test_ellipse_of_pixels_that_are_not_square(session, write):
    image = session.open_image(write("saved_tall_pixels.fits", np.ones((40, 60)), (1, 2)))
    # The north-south semi-axis comes first. A pixel is 2" high and 1" wide.
    region = image.regions.add_ellipse((30, 20), ('8"', '3"'))
    assert region.semi_axes == pytest.approx((4, 3))
    assert [float(size.rstrip('"')) for size in region.wcs_semi_axes] == pytest.approx([8, 3])
    region.set_semi_axes(('6"', '5"'))
    assert region.semi_axes == pytest.approx((3, 5))


def test_fit_of_pixels_that_are_not_square(session, write):
    # A Gaussian with the FWHM 12" and 6" at 30 degrees on the sky
    y, x = np.mgrid[:60, :100]
    east, north = (50 - x) * 1.0, (y - 30) * 2.0
    angle = np.radians(30)
    along, across = np.sin(angle) * east + np.cos(angle) * north, np.cos(angle) * east - np.sin(angle) * north
    data = np.exp(-4 * np.log(2) * ((along / 12) ** 2 + (across / 6) ** 2))
    [component] = session.open_image(write("saved_tilted.fits", data, (1, 2))).fit_gaussians(1)
    axes = sorted(component.fwhm_arcsec)
    assert axes == pytest.approx([6, 12], rel=1e-3)
    assert component.pa_sky % 90 == pytest.approx(30, abs=0.1)
    assert component.pa % 90 != pytest.approx(30, abs=5)


def test_frequency_after_a_time_axis(session, write):
    axes = [("TIME", 0, 60, "s"), ("FREQ", 1.4e9, 1e6, "Hz")]
    image = session.open_image(write("saved_time.fits", np.ones((5, 1, 20, 30)), axes=axes))
    axis = image.spectral_axis
    assert axis.spectral_type == SpectralType.FREQ
    assert axis.values == pytest.approx([1.4, 1.401, 1.402, 1.403, 1.404])
