"""Live tests of region statistics and spectral profiles, compared with the data of the test images."""

import pytest

from carta.constants import FileType, Polarization, Statistic
from carta.util import CartaActionFailed, CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


def cube_data(polarizations=1, channels=data.CHANNELS):
    """The data of a test cube, with axes (polarization, channel, y, x)."""
    return data._source(data.WIDTH, data.HEIGHT, channels, polarizations)


def whole_image(image):
    """A rectangle which covers every pixel of the image."""
    return image.regions.add_rectangle(((data.WIDTH - 1) / 2, (data.HEIGHT - 1) / 2), (data.WIDTH, data.HEIGHT))


def test_statistics_of_the_whole_image(session):
    cube = session.open_image("cube.fits")
    cube.set_channel(5)
    stats = cube.statistics(timeout=60)
    plane = cube_data()[0, 5]
    assert stats.region_id is None
    assert stats.channel == 5
    assert stats[Statistic.NUM_PIXELS] == data.WIDTH * data.HEIGHT
    assert stats[Statistic.MEAN] == pytest.approx(plane.mean(), rel=1e-5)
    assert stats[Statistic.MAX] == pytest.approx(plane.max(), rel=1e-5)
    assert stats[Statistic.SIGMA] == pytest.approx(plane.std(), rel=1e-3)
    assert stats.units[Statistic.MEAN] == "Jy/beam"
    assert stats.units[Statistic.NUM_PIXELS] == "pixel(s)"


def test_statistics_follow_the_channel(session):
    cube = session.open_image("cube.fits")
    first = cube.statistics(timeout=60)
    cube.set_channel(8)
    later = cube.statistics(timeout=60)
    assert (first.channel, later.channel) == (0, 8)
    assert later[Statistic.MAX] == pytest.approx(cube_data()[0, 8].max(), rel=1e-5)


def test_statistics_of_a_region(session):
    cube = session.open_image("cube.fits")
    region = cube.regions.add_rectangle((16, 24), (9, 9))
    stats = region.statistics(timeout=60)
    assert stats.region_id == region.region_id
    assert stats[Statistic.NUM_PIXELS] == 81
    assert stats[Statistic.MAX] == pytest.approx(cube_data()[0, 0, 20:29, 12:21].max(), rel=1e-5)


def test_statistics_of_a_polarization(session):
    image = session.open_image("iquv.fits")
    stats = image.statistics(polarization=Polarization.Q, timeout=60)
    assert stats.polarization is Polarization.Q
    assert stats[Statistic.MAX] == pytest.approx(cube_data(4, 4)[1, 0].max(), rel=1e-5)


def test_spectral_profile_of_a_region(session):
    cube = session.open_image("cube.fits")
    region = whole_image(cube)
    profile = cube.spectral_profile(region, Statistic.MAX, timeout=60)
    assert profile.statistic is Statistic.MAX
    assert list(profile.channels) == list(range(data.CHANNELS))
    assert list(profile.y) == pytest.approx(list(cube_data()[0].max(axis=(1, 2))), rel=1e-5)
    # The x values are in the spectral coordinate which the image shows, by default the frequency of the file.
    assert profile.x_type == "FREQ"
    expected_x = [data.frequency(c) for c in range(data.CHANNELS)]
    scale = {"Hz": 1, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9}[profile.x_unit]
    assert [x * scale for x in profile.x] == pytest.approx(expected_x, rel=1e-9)
    assert profile.y_unit == "Jy/beam"


def test_spectral_profile_default_statistic(session):
    cube = session.open_image("cube.fits")
    region = cube.regions.add_rectangle((16, 24), (9, 9))
    profile = region.spectral_profile(timeout=60)
    assert profile.statistic is Statistic.MEAN
    assert list(profile.y) == pytest.approx(list(cube_data()[0, :, 20:29, 12:21].mean(axis=(1, 2))), rel=1e-5)


def test_spectral_profile_of_a_point(session):
    cube = session.open_image("cube.fits")
    point = cube.regions.add_point((16, 24))
    profile = point.spectral_profile(timeout=60)
    assert profile.statistic is Statistic.SUM
    assert list(profile.y) == pytest.approx(list(cube_data()[0, :, 24, 16]), rel=1e-5)


def test_spectral_profile_in_velocity(session):
    cube = session.open_image("cube.fits")
    cube.set_spectral_coordinate("VRAD", "km/s")
    profile = cube.spectral_profile(whole_image(cube), Statistic.SUM, timeout=60)
    assert (profile.x_type, profile.x_unit) == ("VRAD", "km/s")
    assert list(profile.x) == pytest.approx([data.velocity(c) for c in range(data.CHANNELS)], abs=1e-6)


def test_spectral_profile_of_a_2d_image_is_refused(session):
    image = session.open_image("image.fits")
    region = whole_image(image)
    with pytest.raises(CartaActionFailed, match="one channel"):
        image.spectral_profile(region)


def test_histogram_of_the_whole_image(session):
    import numpy as np

    cube = session.open_image("cube.fits")
    cube.set_channel(3)
    plane = cube_data()[0, 3]
    bounds = (float(plane.min()), float(plane.max()))
    histogram = cube.histogram(bins=10, bounds=bounds, timeout=60)
    assert histogram.region_id is None and histogram.channel == 3
    assert len(histogram) == 10
    assert sum(histogram.counts) == data.WIDTH * data.HEIGHT
    expected, edges = np.histogram(plane, bins=10, range=bounds)
    assert list(histogram.counts) == list(expected)
    assert list(histogram.bin_edges) == pytest.approx(list(edges), rel=1e-5, abs=1e-9)
    assert histogram.mean == pytest.approx(plane.mean(), rel=1e-5)
    assert histogram.unit == "Jy/beam"


def test_histogram_of_a_region(session):
    cube = session.open_image("cube.fits")
    region = cube.regions.add_rectangle((16, 24), (9, 9))
    histogram = region.histogram(timeout=60)
    assert histogram.region_id == region.region_id
    assert sum(histogram.counts) == 81


def test_spatial_profile_of_a_line(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((4, 24), (28, 24))
    profile = line.spatial_profile(timeout=60)
    assert profile.region_id == line.region_id
    assert (profile.x_type, profile.x_unit, profile.width) == ("Offset", "arcsec", 3)
    # The line is 24 pixels long, centred on 0, with one value for each pixel.
    assert len(profile) == 25
    assert profile.x[0] == pytest.approx(-profile.x[-1])
    # The source is a round Gaussian centred on the line, so the profile is symmetric, and at the centre the mean of
    # the 3 pixels across the line equals the mean of the 3 pixels along it. The backend averages over boxes along
    # the line; test_direction_of_profiles_and_pv_images checks their direction.
    assert list(profile.y) == pytest.approx(list(reversed(profile.y)), rel=1e-6)
    assert profile.y[12] == pytest.approx(cube_data()[0, 0, 23:26, 16].mean(), rel=1e-5)


def test_direction_of_profiles_and_pv_images(session, live_data, request):
    """Users trip over this: a line and a polyline go in opposite directions, but a PV image goes as the profile."""
    import numpy as np

    fits = pytest.importorskip("astropy.io.fits")
    names = ("saved_ramp.fits", "saved_ramp_pv.fits")
    request.addfinalizer(lambda: [(live_data / name).unlink(missing_ok=True) for name in names])
    # Each pixel has its x coordinate, in all channels.
    ramp = np.tile(np.arange(64, dtype="f4"), (3, 48, 1))
    header = fits.getheader(live_data / "cube.fits")
    fits.writeto(live_data / names[0], ramp, header, overwrite=True)
    image = session.open_image(names[0])
    line = image.regions.add_line((10, 20), (40, 20))
    polyline = image.regions.add_polyline([(10, 20), (25, 20), (40, 20)])
    for region, is_upward, middle in ((line, False, 25), (polyline, True, 10)):
        profile = image.spatial_profile(region)
        assert list(np.diff(profile.x) > 0) == [True] * (len(profile) - 1)
        assert (profile.y[-1] > profile.y[0]) == is_upward
        # Where the position is 0
        assert np.interp(0, profile.x, profile.y) == pytest.approx(middle, abs=0.51)
        pv = image.pv.generate(region, width=1, reverse=False)
        pv.save(names[1], file_type=FileType.FITS, overwrite=True)
        positions = np.squeeze(fits.getdata(live_data / names[1]))[0]
        assert list(positions) == pytest.approx(list(profile.y), abs=1e-3)
        image.make_active()


def test_spatial_profile_of_a_polyline(session):
    cube = session.open_image("cube.fits")
    polyline = cube.regions.add_polyline([(4, 4), (20, 4), (20, 20)])
    profile = polyline.spatial_profile(timeout=60)
    assert profile.x_type == "Distance"
    assert profile.x[0] == pytest.approx(0, abs=1e-9)


def test_spatial_profile_of_a_rectangle_is_refused(session):
    cube = session.open_image("cube.fits")
    with pytest.raises(CartaValidationFailed, match="no line or polyline region"):
        cube.regions.add_rectangle((16, 24), (9, 9)).spatial_profile()


def test_pixel_value(session):
    cube = session.open_image("cube.fits")
    cube.set_channel(6)
    for x, y in ((16, 24), (3, 40), (0, 0), (data.WIDTH - 1, data.HEIGHT - 1)):
        pixel = cube.pixel_value(x, y, timeout=60)
        assert (pixel.x, pixel.y, pixel.channel) == (x, y, 6)
        assert pixel.value == pytest.approx(cube_data()[0, 6, y, x], rel=1e-5)
        assert pixel.unit == "Jy/beam"
    assert cube.pixel_value(16, 24, channel=2).value == pytest.approx(cube_data()[0, 2, 24, 16], rel=1e-5)
    assert cube.channel == 6 and cube.regions.list() == []


def test_analysis_of_another_channel_and_polarization(session):
    import numpy as np

    image = session.open_image("iquv.fits")
    plane = cube_data(4, 4)[1, 3]
    kwargs = {"channel": 3, "polarization": Polarization.Q, "timeout": 60}
    stats = image.statistics(quantiles=True, **kwargs)
    assert (stats.channel, stats.polarization) == (3, Polarization.Q)
    assert stats[Statistic.MAX] == pytest.approx(plane.max(), rel=1e-5) and stats[Statistic.NAN_COUNT] == 0
    assert stats[Statistic.MEDIAN] == pytest.approx(np.median(plane), rel=1e-2)
    assert stats[Statistic.QUARTILE] == pytest.approx(stats[Statistic.Q3] - stats[Statistic.Q1])
    assert image.histogram(**kwargs).mean == pytest.approx(plane.mean(), rel=1e-5)
    line = image.regions.add_line((4, 24), (28, 24))
    profile = line.spatial_profile(width=1, **kwargs)
    assert profile.width == 1 and profile.y[12] == pytest.approx(plane[24, 16], rel=1e-5)
    # The image itself does not move.
    assert (image.channel, image.polarization) == (0, Polarization.I)


def test_mean_of_components(session):
    image = session.open_image("iquv.fits")
    stats = image.statistics(polarization=Polarization.PLINEAR, timeout=60)
    _, q, u, _ = cube_data(4, 4)[:, 0]
    assert stats[Statistic.MEAN] == pytest.approx(((q**2 + u**2) ** 0.5).mean(), rel=1e-5)
    assert stats[Statistic.MEAN_OF_COMPONENTS] == pytest.approx((q.mean() ** 2 + u.mean() ** 2) ** 0.5, rel=1e-5)


def test_spectral_profile_of_the_whole_image(session):
    cube = session.open_image("cube.fits")
    profile = cube.spectral_profile(channels=range(4, 9), timeout=60)
    assert profile.region_id is None and list(profile.channels) == [4, 5, 6, 7, 8]
    assert list(profile.y) == pytest.approx(list(cube_data()[0, 4:9].mean(axis=(1, 2))), rel=1e-5)
