"""Live tests of masks by value."""

import numpy as np
import pytest

from carta.constants import Statistic

pytestmark = pytest.mark.live


def test_a_mask_counts_in_the_statistics_and_in_a_saved_file(session, live_data, request):
    names = ("saved_masked.fits", "saved_unmasked.fits")
    request.addfinalizer(lambda: [(live_data / name).unlink(missing_ok=True) for name in names])
    fits = pytest.importorskip("astropy.io.fits")
    image = session.open_image("image.fits")
    pixels = fits.getdata(live_data / "image.fits").squeeze()
    limit = float(np.nanmedian(pixels))
    kept = pixels[pixels >= limit]

    image.set_mask(limit)
    assert image.mask[:3] == (limit, None, "outside")
    statistics = image.statistics()
    assert statistics[Statistic.NUM_PIXELS] == kept.size
    assert statistics[Statistic.MIN] == pytest.approx(kept.min())

    image.save(names[0], overwrite=True)
    image.save(names[1], ignore_mask=True, overwrite=True)
    assert np.isfinite(fits.getdata(live_data / names[0])).sum() == kept.size
    assert np.isfinite(fits.getdata(live_data / names[1])).sum() == np.isfinite(pixels).sum()

    image.clear_mask()
    assert image.masks == ()
    assert image.statistics()[Statistic.NUM_PIXELS] == np.isfinite(pixels).sum()
