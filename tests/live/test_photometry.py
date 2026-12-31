"""Live tests of photometry: a point source with a known flux density, in images with different beams."""

import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from carta.constants import Polarization as Pol, Statistic
from carta.util import CartaActionFailed, CartaJobFailed, CartaValidationFailed

fits = pytest.importorskip("astropy.io.fits")

pytestmark = pytest.mark.live

MJD = 61353
START = datetime(2026, 11, 9, tzinfo=timezone.utc)
SHAPE = (100, 110)
SOURCE = (52.3, 48.6)
"""The position of the source, in pixels of 1 arcsec."""
NOISE = 5e-5
"""The rms of the noise, in Jy/beam."""


def sky(flux, beam, background=0.0, seed=0):
    """The image of a point source: a Gaussian with the shape of the beam."""
    y, x = np.indices(SHAPE)
    distance = (x - SOURCE[0]) ** 2 + (y - SOURCE[1]) ** 2
    source = flux * np.exp(-4 * math.log(2) * distance / beam**2)
    return source + background + np.random.default_rng(seed).normal(0, NOISE, SHAPE)


@pytest.fixture
def write(live_data, request):
    """Write a FITS image with a beam (in arcsec, or None), and return its name. The first axis of the data is the frequency."""

    def func(name, data, beam, frequency=1.4e9, dec=2.0, axes=(), **cards):
        header = fits.Header()
        shown = [("RA---SIN", 150, -1 / 3600, "deg", 50), ("DEC--SIN", dec, 1 / 3600, "deg", 50)]
        for i, (kind, value, step, unit, pixel) in enumerate((*shown, *axes, ("FREQ", frequency, 1e6, "Hz", 1)), 1):
            header[f"CTYPE{i}"], header[f"CRVAL{i}"], header[f"CDELT{i}"] = kind, value, step
            header[f"CRPIX{i}"], header[f"CUNIT{i}"] = pixel, unit
        header.update({"BUNIT": "Jy/beam", "SPECSYS": "LSRK", "RADESYS": "ICRS", "TIMESYS": "UTC"})
        if beam is not None:
            header.update({"BMAJ": beam / 3600, "BMIN": beam / 3600, "BPA": 0.0})
        header.update(cards)
        path = live_data / name
        request.addfinalizer(lambda: path.unlink(missing_ok=True))
        fits.writeto(path, np.asarray(data, "f4"), header, overwrite=True)
        return name

    return func


@pytest.fixture
def epochs(session, write, request):
    """Two images, and a cube with two times between them."""
    first = session.open_image(write("lc_first.fits", [sky(0.010, 6)], 6, **{"MJD-OBS": MJD}))
    second = session.open_image(
        write("lc_second.fits", [sky(0.012, 9, seed=1)], 9, 1.5e9, **{"MJD-OBS": MJD + 3 / 24}), append=True
    )
    # Two channels with two times each
    fluxes = ((0.004, -0.002), (0.007, 0.008))
    times = [[sky(flux, 7, seed=10 * i + j) for j, flux in enumerate(row)] for i, row in enumerate(fluxes)]
    axis = ("TIME", 3600, 3600, "s", 1)
    cube = session.open_image(write("lc_cube.fits", times, 7, axes=[axis], MJDREFI=MJD), append=True)
    request.addfinalizer(lambda: session.set_time_series([]))
    first.make_active()
    return first, cube, second


@pytest.fixture
def source(epochs):
    return epochs[0].regions.add_ellipse(SOURCE, (12, 12))


def test_a_point_source_in_a_time_series(session, epochs, source):
    first, cube, second = epochs
    session.set_time_series([second, cube, first])
    curve = source.photometry(method="point source")

    assert [(p.image, p.index, p.file_name) for p in curve] == [
        (first, None, "lc_first.fits"),
        (cube, 0, "lc_cube.fits"),
        (cube, 1, "lc_cube.fits"),
        (second, None, "lc_second.fits"),
    ]
    for point, hours in zip(curve, range(4), strict=True):
        assert abs(point.time - START - timedelta(hours=hours)) < timedelta(milliseconds=1)
    assert curve.unit == "Jy"
    np.testing.assert_allclose(curve.values, [0.010, 0.004, -0.002, 0.012], atol=5 * NOISE)
    assert all(0 < error < 2 * NOISE for error in curve.errors)
    assert set(curve.channels) == {0}
    np.testing.assert_allclose(curve.frequencies, [1.4e9, 1.4e9, 1.4e9, 1.5e9])
    assert [p.problem for p in curve] == [None] * 4
    assert any("different frequencies" in note for note in curve.notes)
    # The reference pixel is the one with the index 49. The noise moves the position by about 0.01 arcsec.
    x, y = (value.degrees for value in curve.position)
    assert (x, y) == pytest.approx((150 - 3.3 / 3600, 2 - 0.4 / 3600), abs=1e-5)

    assert curve.num_position_times == 3

    # The region is off by a part of the beam. The position is found, but its center misses the source.
    beside = first.regions.add_ellipse((SOURCE[0] + 3, SOURCE[1] + 2), (12, 12))
    np.testing.assert_allclose(beside.photometry("point source").values, curve.values, atol=NOISE)
    assert beside.photometry("point source", position="region center")[0].value < 0.8 * curve[0].value

    # Nothing moved.
    assert session.active_view == first
    assert cube.axes[2].index == 0

    table = curve.to_astropy()
    assert table["times"][1].isot == "2026-11-09T01:00:00.000"


def test_another_region_of_images_without_a_time_series(session, epochs, source):
    first, cube, second = epochs
    curve = source.photometry("region", images=[second, first])
    assert [p.image for p in curve] == [first, second]
    assert (curve.method, curve.statistic, curve.unit) == ("region", Statistic.MEAN, "Jy/beam")
    # The regions of images which are not matched belong to one image.
    regions = [source, second.regions.add_ellipse(SOURCE, (12, 12))]
    expected = [region.statistics()[Statistic.MEAN] for region in regions]
    np.testing.assert_allclose(curve.values, expected, rtol=1e-6)
    assert np.isnan(curve.errors).all()
    assert session.time_series == []

    curve = source.photometry("region", statistic=Statistic.MAX, images=[cube])
    assert curve.indices == (0, 1)
    assert curve.unit == "Jy/beam"
    assert curve[0].value == pytest.approx(0.004, rel=0.05)


def test_an_aperture(session, epochs, source):
    first, _, second = epochs
    # All images have a beam, so nothing is taken out.
    curve = source.photometry("aperture", images=[first, second])
    assert (curve.method, curve.background, curve.ring, curve.unit) == ("aperture", 0, None, "Jy")
    # An error has the noise of all pixels in the region, and not only that of one beam.
    np.testing.assert_array_less(np.abs(curve.values - [0.010, 0.012]), 5 * curve.errors)
    assert (curve.errors > NOISE).all()


def test_the_background_of_an_aperture(session, write):
    # A star without a beam, in electrons, on a sky
    sigma, sky_level, flux = 2, 100, 20000
    y, x = np.indices(SHAPE)
    star = np.exp(-((x - SOURCE[0]) ** 2 + (y - SOURCE[1]) ** 2) / (2 * sigma**2)) / (2 * np.pi * sigma**2)
    data = sky_level + flux * star + np.random.default_rng(1).normal(0, 3, SHAPE)
    name = write("lc_star.fits", [data], None, **{"MJD-OBS": MJD, "BUNIT": "electron"})
    image = session.open_image(name)
    region = image.regions.add_ellipse((SOURCE[0] + 1, SOURCE[1]), (9, 9))
    curve = region.photometry("aperture", images=[image])
    assert (curve.background, curve.background_statistic, curve.gain, curve.unit) == (
        "ring",
        "median",
        None,
        "electron",
    )
    assert curve[0].value == pytest.approx(flux, abs=5 * curve[0].error)
    assert any("gain" in note for note in curve.notes)

    with_gain = region.photometry("aperture", images=[image], gain=1, ring=(2, 3))
    assert (with_gain.ring, with_gain.gain) == ((2, 3), 1)
    # The noise of the photons is the square root of their number.
    assert with_gain[0].error == pytest.approx(math.hypot(curve[0].error, flux**0.5), rel=0.05)

    empty = image.regions.add_ellipse((80, 80), (10, 10))
    curve = region.photometry("aperture", images=[image], background=empty)
    assert (curve.background, curve.background_region_id) == ("region", empty.region_id)
    assert curve[0].value == pytest.approx(flux, abs=5 * curve[0].error)
    curve = region.photometry("aperture", images=[image], background=0)
    assert curve[0].value == pytest.approx(flux + sky_level * math.pi * 81, rel=0.01)


def test_the_times_of_the_image_of_the_region(epochs):
    first, cube, _ = epochs
    # The image is not the active one.
    curve = cube.regions.add_point(SOURCE).photometry("point source")
    assert curve.images == (cube, cube)
    np.testing.assert_allclose(curve.values, [0.004, -0.002], atol=5 * NOISE)
    result = first.regions.add_point(SOURCE).photometry("point source")
    assert result.images == (first,)
    assert result[0].value == pytest.approx(0.010, abs=5 * NOISE)


def test_another_channel(epochs):
    first, cube, _ = epochs
    region = cube.regions.add_point(SOURCE)
    curve = region.photometry("point source", channel=1, images=[first, cube])
    # The first image is not matched, so it stays at the channel which it shows.
    assert curve.channels == (0, 1, 1)
    np.testing.assert_allclose(curve.values, [0.010, 0.007, 0.008], atol=5 * NOISE)
    np.testing.assert_allclose(curve.frequencies, [1.4e9, 1.401e9, 1.401e9])
    assert cube.channel == 0


def test_times_which_are_the_channels(session, write):
    axis = ("TIME", 0, 3600, "s", 1)
    name = write("lc_waterfall.fits", [[sky(0.004, 7), sky(0.006, 7)]], 7, axes=[axis])
    image = session.open_image(name, axes={"channel": "time"})
    curve = image.regions.add_point(SOURCE).photometry("point source")
    np.testing.assert_allclose(curve.values, [0.004, 0.006], atol=5 * NOISE)
    assert (curve.channels, curve.indices) == ((None, None), (0, 1))
    # The file does not say on which date the times begin.
    assert curve.times == (None, None)
    assert np.isnan(curve.mjd).all()
    assert curve.to_astropy()["times"].mask.all()


def test_a_background(session, write):
    data = sky(0.010, 6, background=0.003)
    image = session.open_image(write("lc_background.fits", [data], 6, **{"MJD-OBS": MJD}))
    region = image.regions.add_point(SOURCE)
    curve = region.photometry("point source", background="fit", images=[image])
    assert curve.background == "fit"
    assert curve[0].value == pytest.approx(0.010, abs=5 * NOISE)
    curve = region.photometry("point source", images=[image])
    assert curve[0].value > 0.012


def test_a_time_which_cannot_be_measured(session, epochs, source, write):
    first = epochs[0]
    elsewhere = session.open_image(
        write("lc_elsewhere.fits", [sky(0.010, 6)], 6, dec=3.0, **{"MJD-OBS": MJD + 1}), append=True
    )
    undated = session.open_image(write("lc_undated.fits", [sky(0.010, 6)], 6), append=True)
    curve = source.photometry("point source", images=[first, elsewhere])
    assert (curve[0].problem, curve[1].value) == (None, None)
    assert curve[1].problem
    assert np.isnan(curve.values[1])
    with pytest.raises(CartaValidationFailed) as error:
        source.photometry("point source", images=[first, undated])
    assert error.value.parameter == "images"


def test_polarizations(session, write):
    data = [sky(flux, 6, seed=i) for i, flux in enumerate((0.010, 0.003, -0.004, 0.0))]
    axis = ("STOKES", 1, 1, "", 1)
    image = session.open_image(write("lc_iquv.fits", [data], 6, axes=[axis], **{"MJD-OBS": MJD}))
    region = image.regions.add_ellipse(SOURCE, (12, 12))
    curve = region.photometry("point source", images=[image])
    assert (curve.polarization, curve[0].value) == (Pol.I, pytest.approx(0.010, abs=5 * NOISE))
    curve = region.photometry("point source", images=[image], polarization=Pol.U)
    assert (curve.polarization, curve[0].value) == (Pol.U, pytest.approx(-0.004, abs=5 * NOISE))
    # The noise of a computed polarization is never below 0.
    with pytest.raises(CartaJobFailed) as error:
        region.photometry("point source", images=[image], polarization=Pol.PLINEAR)
    assert error.value.frontend_message
    with pytest.raises(CartaJobFailed, match="Measure Q and U"):
        region.photometry("aperture", images=[image], polarization=Pol.PLINEAR)
    curve = region.photometry("region", statistic=Statistic.MAX, images=[image], polarization=Pol.PLINEAR)
    assert curve[0].value == pytest.approx(0.005, rel=0.05)


def test_a_mask_makes_a_note(epochs, source):
    first = epochs[0]
    first.set_mask(3 * NOISE)
    curve = source.photometry("region", images=[first])
    assert any("mask" in note for note in curve.notes)


def test_a_job(epochs, source):
    job = source.photometry("point source", images=epochs, wait=False)
    assert len(job.wait(timeout=30)) == 4


def test_one_image_without_a_time(session, write, request):
    image = session.open_image(write("lc_single.fits", [sky(0.010, 6)], 6))
    region = image.regions.add_ellipse(SOURCE, (12, 12))
    for images in (None, [image]):
        result = region.photometry("point source", images=images)
        assert (len(result), result[0].time, result[0].index, result.unit) == (1, None, None, "Jy")
        assert result[0].value == pytest.approx(0.010, abs=5 * NOISE)
        assert result[0].error > 0
    widget = result.show()
    request.addfinalizer(widget.close)
    assert widget.type == "photometry"
    assert result.show() == widget
    with pytest.raises(CartaValidationFailed, match="time"):
        result.show_light_curve()


def test_show(session, epochs, source, request):
    first, cube, second = epochs
    result = source.photometry("point source", images=[first, second])
    with pytest.raises(CartaValidationFailed, match="time series") as error:
        result.show()
    assert error.value.parameter == "images"
    session.set_time_series([first, second])
    cube.make_active()
    widget = result.show()
    request.addfinalizer(widget.close)
    assert widget.type == "photometry"
    assert session.active_view in (first, second)


def test_show_light_curve(session, epochs, source, request):
    first, cube, second = epochs
    curve = source.photometry("point source", images=[first, second])
    with pytest.raises(CartaValidationFailed, match="time series") as error:
        curve.show_light_curve()
    assert error.value.parameter == "images"
    session.set_time_series([first, second])
    cube.make_active()
    before = {widget.widget_id for widget in session.widgets()}
    widget = curve.show_light_curve()
    request.addfinalizer(widget.close)
    assert widget.type == "light-curve"
    assert {w.widget_id for w in session.widgets()} - before == {widget.widget_id}
    assert session.active_view in (first, second)


def test_a_closed_region(epochs, source):
    source.delete()
    with pytest.raises((CartaActionFailed, CartaValidationFailed)):
        source.photometry("region", images=[epochs[0]])
