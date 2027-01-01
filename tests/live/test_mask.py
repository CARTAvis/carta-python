"""Live tests of masks by value."""

import pytest

from carta.constants import Polarization, Statistic, VectorOverlaySource

np = pytest.importorskip("numpy")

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


@pytest.mark.parametrize("dtype", ["f4", "f8"])
def test_pixels_of_exactly_a_limit_belong_to_the_range(session, live_data, request, dtype):
    # 32 bits store 0.3 as a number which is larger, and 0.7 as one which is smaller.
    fits = pytest.importorskip("astropy.io.fits")
    values = np.array([0.1, 0.3, 0.5, 0.7, 0.9], dtype)
    path = live_data / f"saved_limits_{dtype}.fits"
    request.addfinalizer(lambda: path.unlink(missing_ok=True))
    fits.writeto(path, np.tile(values, (5, 1)), overwrite=True)
    image = session.open_image(path.name)

    def kept():
        statistics = image.statistics()
        return (
            statistics[Statistic.NUM_PIXELS] / 5,
            pytest.approx(statistics[Statistic.MIN]),
            pytest.approx(statistics[Statistic.MAX]),
        )

    image.set_mask(0.3, 0.7)
    assert kept() == (3, 0.3, 0.7)
    image.set_mask(max=0.3)
    assert kept() == (2, 0.1, 0.3)
    image.set_mask(0.7)
    assert kept() == (2, 0.7, 0.9)
    image.set_mask(0.3, 0.7, hide="inside")
    assert kept() == (2, 0.1, 0.9)


def test_masks_of_computed_vectors(session):
    image = session.open_image("iquv.fits")

    def count():
        image.vectors.plot(angular_source=VectorOverlaySource.COMPUTED, pixel_averaging=2, timeout=10)
        # The image has one tile.
        return session.get_value("activeFrame.vectorOverlayStore.tiles[0].numVertices")

    everything = count()
    image.set_mask(0.1, polarization=Polarization.PLINEAR)
    assert 0 < count() < everything
    image.clear_mask(Polarization.PLINEAR)
    assert count() == everything
