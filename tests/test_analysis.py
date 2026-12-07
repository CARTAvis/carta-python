import math

import pytest

from carta.constants import JobStatus, Polarization as Pol, Statistic as S
from carta.image import Image
from carta.jobs import ScriptingJob
from carta.region import Region
from carta.results import Histogram, PixelValue, RegionStatistics, SpatialProfile, SpectralProfile, _astropy_unit
from carta.session import Session
from carta.util import (
    CartaActionFailed,
    CartaBadResponse,
    CartaConnectionError,
    CartaJobFailed,
    CartaJobTimeout,
    CartaRequestFailed,
    CartaTimeout,
    CartaValidationFailed,
)
from tests.helpers import with_numpy

# FIXTURES


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def region(image):
    return Region(image.regions, 3)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


STATS_RESULT = {
    "fileId": 0,
    "regionId": 3,
    "channel": 5,
    "stokes": "I",
    "values": {"NumPixels": 100, "NanCount": 0, "Mean": 0.5, "RMS": 0.01, "Sigma": None, "NewStat": 2},
    "units": {
        "NumPixels": "pixel(s)",
        "NanCount": "pixel(s)",
        "Mean": "Jy/beam",
        "RMS": "Jy/beam",
        "Sigma": "Jy/beam",
        "NewStat": "",
    },
}

PROFILE_RESULT = {
    "fileId": 0,
    "regionId": 3,
    "statistic": "Mean",
    "stokes": "Ptotal",
    "channels": [0, 1, 2],
    "x": [230.1, 230.2, None],
    "xUnit": "GHz",
    "xType": "FREQ",
    "xSystem": "LSRK",
    "y": [1.0, None, 3.0],
    "yUnit": "Jy/beam",
}


def done(result):
    return {"id": 7, "status": "done", "progress": 1, "error": None, "code": None, "result": result}


# STATISTICS


def test_statistics_of_the_whole_image(image, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done({**STATS_RESULT, "regionId": -1}), None]
    stats = image.statistics()
    assert session_call_action.call_args_list[0].args == ("scripting.startRegionStatistics", 0, -1, {})
    assert session_call_action.call_args_list[1].args == ("scripting.getJob", 7)
    # The job is removed from the frontend once its result is read.
    assert session_call_action.call_args_list[2].args == ("scripting.deleteJob", 7)
    assert isinstance(stats, RegionStatistics)
    assert stats.region_id is None
    assert stats.channel == 5
    assert stats.polarization is Pol.I
    assert stats[S.MEAN] == 0.5 and stats["RMS"] == 0.01
    assert stats[S.SIGMA] is None
    assert stats.units[S.MEAN] == "Jy/beam"
    # A statistic which this version does not know is kept by its name.
    assert stats["NewStat"] == 2


@pytest.mark.parametrize(
    "error",
    [CartaActionFailed("failed"), CartaTimeout("timeout"), CartaConnectionError("down"), CartaRequestFailed("bad")],
)
def test_statistics_when_the_job_cannot_be_removed(image, session_call_action, no_sleep, caplog, error):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(STATS_RESULT), error]
    with caplog.at_level("WARNING", logger="carta_scripting"):
        stats = image.statistics()
    assert stats.channel == 5
    assert "Could not remove" in caplog.text


def test_statistics_of_a_region_and_polarization(image, region, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    job = image.statistics(region, polarization=Pol.PTOTAL, wait=False)
    assert session_call_action.call_args.args == ("scripting.startRegionStatistics", 0, 3, {"stokes": "Ptotal"})
    assert isinstance(job, ScriptingJob)
    assert job.job_id == 7


def test_region_statistics(region, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    region.statistics(polarization=Pol.Q, wait=False)
    assert session_call_action.call_args.args == ("scripting.startRegionStatistics", 0, 3, {"stokes": "Q"})


def test_statistics_needs_region_of_same_session(image, session_call_action):
    other = Region(Image(Session(0, None), 0).regions, 3)
    with pytest.raises(CartaValidationFailed, match="another session"):
        image.statistics(other)
    session_call_action.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"polarization": 99}, {"timeout": 0}, {"wait": "yes"}])
def test_statistics_invalid(image, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        image.statistics(**kwargs)
    session_call_action.assert_not_called()


def test_statistics_job_failure_has_the_code(image, session_call_action, no_sleep):
    failed = {
        "id": 7,
        "status": "failed",
        "progress": 0,
        "error": "the channel of the image changed",
        "code": "channel_changed",
        "result": None,
    }
    session_call_action.side_effect = [{"id": 7, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed) as e:
        image.statistics()
    assert e.value.code == "channel_changed"
    assert e.value.frontend_message == "the channel of the image changed"
    # The failed job is removed from the frontend, once.
    assert session_call_action.call_args_list[-1].args == ("scripting.deleteJob", 7)
    assert e.value.job.status == JobStatus.FAILED and e.value.job.error == "the channel of the image changed"
    assert session_call_action.call_count == 3


def test_statistics_result_that_cannot_be_read(image, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done({"fileId": 0})]
    with pytest.raises(CartaBadResponse, match="statistics result which cannot be read"):
        image.statistics()
    # A result which cannot be read is not removed, so that it can be read again.
    assert all(c.args[0] != "scripting.deleteJob" for c in session_call_action.call_args_list)


def test_statistics_unknown_polarization():
    with pytest.raises(CartaBadResponse, match="unknown polarization"):
        RegionStatistics._from_frontend({**STATS_RESULT, "stokes": "W"})


def test_statistics_to_dict():
    stats = RegionStatistics._from_frontend(STATS_RESULT)
    plain = stats.to_dict()
    assert plain["polarization"] == "I"
    assert plain["values"]["Mean"] == 0.5


def test_statistics_to_astropy():
    pytest.importorskip("astropy")
    quantities = RegionStatistics._from_frontend(STATS_RESULT).to_astropy()
    assert quantities[S.MEAN].unit.to_string() == "Jy / beam"
    assert quantities[S.NUM_PIXELS].unit.to_string() == "pix"
    assert math.isnan(quantities[S.SIGMA].value)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("", ""),
        ("pixel(s)", "pix"),
        ("%", "%"),
        ("(Jy/beam)^2", "Jy2 / beam2"),
        ("degree", "deg"),
        ("km/s", "km / s"),
        ("Jy/beam.km/s", "Jy km / (beam s)"),
        ("Jy/beam km/s", "Jy km / (beam s)"),
        ("Jy/beam . km/s", "Jy km / (beam s)"),
        ("(Jy/beam.km/s)^2", "Jy2 km2 / (beam2 s2)"),
        ("(Jy/beam)^2.(km/s)^2", "Jy2 km2 / (beam2 s2)"),
        ("(Jy/beam)^2.km/s", "Jy2 km / (s beam2)"),
        ("(K)^2.(km/s)^2", "K2 km2 / s2"),
        ("Jy.km/s", "Jy km / s"),
        ("K*arcsec^2", "arcsec2 K"),
        ("JY/BEAM", "Jy / beam"),
        ("MJy/sr", "MJy / sr"),
    ],
)
def test_astropy_unit(text, expected):
    pytest.importorskip("astropy")
    assert _astropy_unit(text).to_string() == expected


@pytest.mark.parametrize(
    "text", ["counts", "(counts)^2", "Jy/beam.counts", "mJY", "K (Tb)", 5, "(Jy/beam)^2.(counts)^2"]
)
def test_astropy_unit_unknown(text):
    pytest.importorskip("astropy")
    assert _astropy_unit(text) is None


def test_statistics_to_astropy_with_an_unknown_unit():
    pytest.importorskip("astropy")
    stats = RegionStatistics._from_frontend(
        {
            **STATS_RESULT,
            "values": {"Mean": 0.5, "SumSq": 2.0, "NumPixels": 4},
            "units": {"Mean": "counts", "SumSq": "(counts)^2", "NumPixels": "pixel(s)"},
        }
    )
    quantities = stats.to_astropy()
    assert quantities[S.MEAN] == 0.5 and quantities[S.SUM_SQ] == 2.0
    assert quantities[S.NUM_PIXELS].unit.to_string() == "pix"


# SPECTRAL PROFILES


def test_spectral_profile(image, region, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 8, "status": "running"}, done(PROFILE_RESULT), None]
    profile = image.spectral_profile(region, S.MEAN, polarization=Pol.PTOTAL)
    assert session_call_action.call_args_list[0].args == (
        "scripting.startSpectralProfile",
        0,
        3,
        {"statistic": "Mean", "stokes": "Ptotal"},
    )
    assert session_call_action.call_args_list[2].args == ("scripting.deleteJob", 8)
    assert isinstance(profile, SpectralProfile)
    assert len(profile) == 3
    assert profile.statistic is S.MEAN
    assert profile.polarization is Pol.PTOTAL
    assert list(profile.channels) == [0, 1, 2]
    assert (profile.x_unit, profile.x_type, profile.x_system, profile.y_unit) == ("GHz", "FREQ", "LSRK", "Jy/beam")


def test_spectral_profile_values_are_numpy_arrays():
    np = pytest.importorskip("numpy")
    profile = SpectralProfile._from_frontend(PROFILE_RESULT)
    assert isinstance(profile.y, np.ndarray)
    assert np.isnan(profile.y[1]) and np.isnan(profile.x[2])


def test_spectral_profile_defaults(region, session_call_action):
    session_call_action.return_value = {"id": 8, "status": "running"}
    job = region.spectral_profile(wait=False)
    assert session_call_action.call_args.args == ("scripting.startSpectralProfile", 0, 3, {})
    assert isinstance(job, ScriptingJob)


def test_spectral_profile_needs_a_region(image, session_call_action):
    with pytest.raises(CartaValidationFailed):
        image.spectral_profile(None)
    session_call_action.assert_not_called()


def test_spectral_profile_refuses_nan_count(image, region, session_call_action):
    with pytest.raises(CartaValidationFailed):
        image.spectral_profile(region, S.NAN_COUNT)
    session_call_action.assert_not_called()


def test_spectral_profile_without_numpy(mocker):
    import builtins

    real_import = builtins.__import__

    def no_numpy(name, *args, **kwargs):
        if name == "numpy":
            raise ImportError
        return real_import(name, *args, **kwargs)

    mocker.patch("builtins.__import__", side_effect=no_numpy)
    profile = SpectralProfile._from_frontend(PROFILE_RESULT)
    assert profile.y == [1.0, None, 3.0]
    assert profile.channels == [0, 1, 2]


def test_spectral_profile_to_dict():
    profile = SpectralProfile._from_frontend(PROFILE_RESULT)
    plain = profile.to_dict()
    assert plain["y"] == [1.0, None, 3.0]
    assert plain["x"] == [230.1, 230.2, None]
    assert plain["statistic"] == "Mean" and plain["polarization"] == "PTOTAL"


def test_spectral_profile_to_astropy():
    pytest.importorskip("astropy")
    table = SpectralProfile._from_frontend(PROFILE_RESULT).to_astropy()
    assert table.colnames == ["channel", "x", "y"]
    assert table["x"].unit.to_string() == "GHz"
    assert table["y"].unit.to_string() == "Jy / beam"


def test_spectral_profile_to_astropy_with_an_unknown_unit():
    pytest.importorskip("astropy")
    profile = SpectralProfile._from_frontend({**PROFILE_RESULT, "yUnit": "counts"})
    table = profile.to_astropy()
    assert table["x"].unit.to_string() == "GHz"
    assert table["y"].unit is None
    assert table["y"].description == "counts"
    assert table["y"][0] == 1.0 and math.isnan(table["y"][1])


@pytest.mark.parametrize(
    "result",
    [
        {k: v for k, v in PROFILE_RESULT.items() if k != "y"},
        {**PROFILE_RESULT, "y": [1.0]},
        ["not", "a", "dict"],
    ],
)
def test_spectral_profile_that_cannot_be_read(result):
    with pytest.raises(CartaBadResponse, match="spectral profile which cannot be read"):
        SpectralProfile._from_frontend(result)


# SPATIAL PROFILES

SPATIAL_RESULT = {
    "fileId": 0,
    "regionId": 3,
    "channel": 2,
    "stokes": "I",
    "x": [-1.0, 0.0, 1.0],
    "xUnit": "arcsec",
    "xType": "Offset",
    "y": [0.1, None, 0.3],
    "yUnit": "Jy/beam",
    "width": 3,
}


def test_spatial_profile(image, region, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 8, "status": "running"}, done(SPATIAL_RESULT), None]
    profile = image.spatial_profile(region, polarization=Pol.I)
    assert session_call_action.call_args_list[0].args == ("scripting.startSpatialProfile", 0, 3, {"stokes": "I"})
    assert session_call_action.call_args_list[2].args == ("scripting.deleteJob", 8)
    assert len(profile) == 3
    assert (profile.channel, profile.x_unit, profile.x_type, profile.y_unit, profile.width) == (
        2,
        "arcsec",
        "Offset",
        "Jy/beam",
        3,
    )
    plain = profile.to_dict()
    assert plain["y"] == [0.1, None, 0.3] and plain["polarization"] == "I"


def test_spatial_profile_values_are_numpy_arrays():
    np = pytest.importorskip("numpy")
    assert np.isnan(SpatialProfile._from_frontend(SPATIAL_RESULT).y[1])


def test_spatial_profile_to_astropy():
    pytest.importorskip("astropy")
    table = SpatialProfile._from_frontend(SPATIAL_RESULT).to_astropy()
    assert table.colnames == ["x", "y"] and table["x"].unit.to_string() == "arcsec"


def test_region_spatial_profile(region, session_call_action):
    session_call_action.return_value = {"id": 8, "status": "running"}
    assert isinstance(region.spatial_profile(wait=False), ScriptingJob)
    assert session_call_action.call_args.args == ("scripting.startSpatialProfile", 0, 3, {})


def test_spatial_profile_needs_a_region(image, session_call_action):
    with pytest.raises(CartaValidationFailed):
        image.spatial_profile(None)
    session_call_action.assert_not_called()


def test_spatial_profile_that_cannot_be_read():
    with pytest.raises(CartaBadResponse, match="spatial profile which cannot be read"):
        SpatialProfile._from_frontend({**SPATIAL_RESULT, "y": [1.0]})


# HISTOGRAMS

HISTOGRAM_RESULT = {
    "fileId": 0,
    "regionId": -1,
    "channel": 0,
    "stokes": None,
    "binWidth": 0.5,
    "firstBinCenter": 0.25,
    "bins": [4, 10, 2],
    "mean": 0.6,
    "stdDev": None,
    "unit": "Jy/beam",
}


def test_histogram_of_the_whole_image(image, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 9, "status": "running"}, done(HISTOGRAM_RESULT), None]
    histogram = image.histogram(bins=3, bounds=(0, 1.5))
    assert session_call_action.call_args_list[0].args == (
        "scripting.startHistogram",
        0,
        -1,
        {"bins": 3, "bounds": [0, 1.5]},
    )
    assert isinstance(histogram, Histogram)
    assert histogram.region_id is None and histogram.polarization is None
    assert list(histogram.counts) == [4, 10, 2] and len(histogram) == 3
    assert list(histogram.bin_centers) == [0.25, 0.75, 1.25]
    assert list(histogram.bin_edges) == [0.0, 0.5, 1.0, 1.5]
    assert histogram.std_dev is None
    assert histogram.to_dict()["counts"] == [4, 10, 2]


def test_region_histogram(region, session_call_action):
    session_call_action.return_value = {"id": 9, "status": "running"}
    assert isinstance(region.histogram(polarization=Pol.Q, wait=False), ScriptingJob)
    assert session_call_action.call_args.args == ("scripting.startHistogram", 0, 3, {"stokes": "Q"})


@pytest.mark.parametrize(
    "kwargs", [{"bins": 0}, {"bins": 2.5}, {"bounds": (1,)}, {"bounds": (2, 1)}, {"bounds": (1, 1)}]
)
def test_histogram_invalid(image, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        image.histogram(**kwargs)
    session_call_action.assert_not_called()


def test_histogram_that_cannot_be_read():
    with pytest.raises(CartaBadResponse, match="histogram which cannot be read"):
        Histogram._from_frontend({**HISTOGRAM_RESULT, "bins": None})


# PIXEL VALUES


@pytest.fixture
def pixel_image(image, mocker, mock_property, mock_get_value):
    mock_property("carta.image.Image")("width", 64)
    mock_property("carta.image.Image")("height", 48)
    mock_get_value(image).side_effect = CartaActionFailed(
        "failed", frontend_message="Cannot read response path from a non-object response: frameInfo.fileId"
    )
    region = mocker.Mock()
    add = mocker.patch("carta.region.RegionSet.add_rectangle", return_value=region)
    stats = RegionStatistics._from_frontend(
        {
            **STATS_RESULT,
            "values": {"NumPixels": 1, "Mean": 0.25},
            "units": {"NumPixels": "pixel(s)", "Mean": "Jy/beam"},
        }
    )
    statistics = mocker.patch.object(Image, "statistics", return_value=stats)
    return image, add, region, statistics


def test_pixel_value(pixel_image):
    image, add, region, statistics = pixel_image
    value = image.pixel_value(10, 20, polarization=Pol.I, timeout=5)
    add.assert_called_once_with((10, 20), (1, 1))
    statistics.assert_called_once_with(region, polarization=Pol.I, timeout=5)
    region.delete.assert_called_once_with()
    assert isinstance(value, PixelValue)
    assert (value.x, value.y, value.channel, value.value, value.unit) == (10, 20, 5, 0.25, "Jy/beam")
    assert value.to_dict()["polarization"] == "I"


def test_pixel_value_deletes_the_region_when_it_fails(pixel_image):
    image, _, region, statistics = pixel_image
    statistics.side_effect = CartaJobFailed("failed")
    with pytest.raises(CartaJobFailed):
        image.pixel_value(1, 1)
    region.delete.assert_called_once_with()


def test_pixel_value_cancels_the_job_and_deletes_the_region_on_a_timeout(pixel_image, mocker):
    image, _, region, statistics = pixel_image
    job = mocker.Mock()
    status = mocker.PropertyMock(return_value=JobStatus.CANCELLED)
    type(job).status = status
    statistics.side_effect = CartaJobTimeout("still running", job=job)
    with pytest.raises(CartaTimeout) as e:
        image.pixel_value(1, 2, timeout=3)
    assert not isinstance(e.value, CartaJobTimeout)
    assert "(1, 2)" in str(e.value) and "3 seconds" in str(e.value)
    job.cancel.assert_called_once_with()
    # The state is read once, so that a job which has stopped is removed from the frontend.
    status.assert_called_once_with()
    region.delete.assert_called_once_with()


def test_pixel_value_deletes_the_region_when_the_job_cannot_be_cancelled(pixel_image, mocker):
    image, _, region, statistics = pixel_image
    job = mocker.Mock()
    job.cancel.side_effect = CartaActionFailed("not cancelled")
    statistics.side_effect = CartaJobTimeout("still running", job=job)
    with pytest.raises(CartaTimeout):
        image.pixel_value(1, 2, timeout=3)
    region.delete.assert_called_once_with()


def test_pixel_value_keeps_the_error_when_the_region_cannot_be_deleted(pixel_image):
    image, _, region, statistics = pixel_image
    statistics.side_effect = CartaJobFailed("failed")
    region.delete.side_effect = CartaActionFailed("not deleted")
    with pytest.raises(CartaJobFailed):
        image.pixel_value(1, 1)


def test_pixel_value_raises_when_the_region_cannot_be_deleted(pixel_image):
    image, _, region, _ = pixel_image
    region.delete.side_effect = CartaActionFailed("not deleted")
    with pytest.raises(CartaActionFailed, match="not deleted"):
        image.pixel_value(1, 1)


@pytest.mark.parametrize("x,y", [(3.0, 4.0), (with_numpy(lambda np: np.int64(3)), with_numpy(lambda np: np.int64(4)))])
def test_pixel_value_converts_the_coordinates_to_int(pixel_image, x, y):
    image, add, _, _ = pixel_image
    value = image.pixel_value(x, y)
    add.assert_called_once_with((3, 4), (1, 1))
    assert all(type(c) is int for c in add.call_args.args[0])
    assert (type(value.x), type(value.y)) == (int, int)


def test_pixel_value_needs_one_pixel(pixel_image):
    image, _, _, statistics = pixel_image
    statistics.return_value = RegionStatistics._from_frontend({**STATS_RESULT, "values": {"NumPixels": 4, "Mean": 1}})
    with pytest.raises(CartaBadResponse, match="covers 4 pixels"):
        image.pixel_value(1, 1)


def test_pixel_value_of_a_nan_pixel(pixel_image):
    image, _, _, statistics = pixel_image
    statistics.return_value = RegionStatistics._from_frontend(
        {**STATS_RESULT, "values": {"NumPixels": 0, "Mean": None}, "units": {"Mean": "Jy/beam"}}
    )
    value = image.pixel_value(1, 1)
    assert value.value is None
    assert value.unit == "Jy/beam"


def test_pixel_value_refuses_a_spatially_matched_image(pixel_image):
    image, add, _, _ = pixel_image
    image.get_value.side_effect = None
    image.get_value.return_value = 1
    with pytest.raises(CartaValidationFailed, match="spatially matched"):
        image.pixel_value(1, 1)
    image.get_value.assert_called_once_with("spatialReference", return_path="frameInfo.fileId")
    add.assert_not_called()


@pytest.mark.parametrize("x,y", [(64, 0), (0, 48), (-1, 0), (1.5, 0)])
def test_pixel_value_outside_the_image(pixel_image, x, y):
    image, add, _, _ = pixel_image
    with pytest.raises(CartaValidationFailed):
        image.pixel_value(x, y)
    add.assert_not_called()
