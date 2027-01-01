import json
from datetime import datetime, timedelta, timezone

import pytest

from carta.axes import ImageAxis
from carta.constants import Polarization, RegionType
from carta.fitting import ImageFit
from carta.generation import MomentSettings
from carta.results import Mask, RegionShape, RegionStatistics
from carta.util import CartaBadResponse, CartaValidationFailed
from tests.helpers import with_numpy

UTC = timezone.utc

AXES = [
    {"name": "ra", "fileName": "RA---TAN", "length": 64, "unit": "deg", "role": "x", "index": None},
    {"name": "dec", "fileName": "DEC--TAN", "length": 48, "unit": "deg", "role": "y", "index": None},
    {"name": "frequency", "fileName": "FREQ", "length": 16, "unit": "Hz", "role": "channel", "index": 2},
    {"name": "time", "fileName": "TIME", "length": 4, "unit": "s", "role": None, "index": 0},
]


@pytest.fixture
def action(session, mocker):
    return mocker.patch.object(session, "call_action")


@pytest.fixture
def values(action):
    """Let the frontend return the values of an axis, and the index which is set."""

    def func(values, unit="s", zero_mjd=None):
        state = {"unit": unit, "values": values, "zeroMjd": zero_mjd}
        action.side_effect = lambda path, *args, **kwargs: state if path == "scripting.getAxisValues" else args[-1]

    return func


# OPENING


def test_open_image_with_axes(session, action, mocker):
    mocker.patch.object(session, "resolve_file_path", lambda path: f"/data/{path}")
    action.side_effect = [{"id": 7}, {"status": "done", "result": {"fileId": 5}}, None]
    axes = {"x": "frequency", "y": "time", "channel": None}
    image = session.open_image("sub/cube.fits", append=True, axes=axes, axis_indices={"ra": 3})
    assert image.image_id == 5
    settings = {
        "directory": "/data/sub",
        "file": "cube.fits",
        "hdu": "",
        "isExpression": False,
        "append": True,
        "makeActive": True,
        "updateDirectory": False,
        "axes": axes,
        "axisIndices": {"ra": 3},
    }
    assert action.call_args_list[0].args == ("scripting.startOpenImage", settings)


@pytest.mark.parametrize("kwargs", [{}, {"axes": {}}, {"axis_indices": {}}, {"axes": None, "axis_indices": None}])
def test_open_image_without_axes_is_as_before(session, action, mocker, kwargs):
    mocker.patch.object(session, "resolve_file_path", lambda path: path)
    action.side_effect = [{"id": 7}, {"status": "done", "result": {"fileId": 5}}, None]
    session.open_image("cube.fits", append=False, **kwargs)
    assert not {"axes", "axisIndices"} & set(action.call_args_list[0].args[1])


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"axes": {"z": "time"}}, "but not as 'z'"),
        ({"axes": {"x": None}}, "needs an axis for 'x'"),
        ({"axes": {"x": 3}}, "must be the name of an axis, not 3"),
        ({"axes": ["time"]}, "Mapping"),
        ({"axis_indices": {"time": -1}}, "'time': -1"),
        ({"axis_indices": {"time": 1.5}}, "'time': 1.5"),
        ({"axis_indices": {"time": True}}, "'time': True"),
        ({"axis_indices": {3: 1}}, "3: 1"),
        ({"axis_indices": {"time": float("nan")}}, "nan"),
    ],
)
def test_open_image_with_wrong_axes(session, action, mocker, kwargs, message):
    mocker.patch.object(session, "resolve_file_path", lambda path: path)
    with pytest.raises(CartaValidationFailed, match=message):
        session.open_image("cube.fits", append=False, **kwargs)
    action.assert_not_called()


# LISTING


def test_axes(session, image, action, mocker):
    action.return_value = AXES
    assert image.axes[3] == ImageAxis("time", "TIME", 4, "s", None, 0)
    assert [axis.role for axis in image.axes] == ["x", "y", "channel", None]
    action.assert_called_with("scripting.getImageAxes", 0, response_expected=True)

    mocker.patch.object(session, "resolve_file_path", lambda path: f"/data/{path}")
    assert session.file_axes("sub/cube.fits", hdu="1") == image.axes
    action.assert_any_call("scripting.getFileAxes", "/data/sub", "cube.fits", "1", response_expected=True)


@pytest.mark.parametrize("answer", [None, [{"name": "ra"}], 3])
def test_axes_which_cannot_be_read(image, action, answer):
    action.return_value = answer
    with pytest.raises(CartaBadResponse, match="axes"):
        image.axes


# INDEX


@pytest.mark.parametrize("index", [3, 3.0, with_numpy(lambda np: np.int64(3))])
def test_set_axis_index(image, action, index):
    action.return_value = 3
    assert image.set_axis_index("time", index) == 3
    action.assert_called_once_with("scripting.setAxisIndex", 0, "time", 3, response_expected=True)


@pytest.mark.parametrize("kwargs", [{}, {"index": 1, "value": 2}, {"time": "2026-11-09", "value": 2}])
def test_set_axis_index_needs_one_place(image, action, kwargs):
    with pytest.raises(CartaValidationFailed, match="Give one of index, time and value"):
        image.set_axis_index("time", **kwargs)
    action.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"index": -1}, {"index": 1.5}, {"index": True}, {"time": 3}, {"value": [1]}])
def test_set_axis_index_of_a_wrong_type(image, action, kwargs):
    with pytest.raises(CartaValidationFailed):
        image.set_axis_index("time", **kwargs)
    action.assert_not_called()


@pytest.mark.parametrize(
    "value, index",
    [
        (0, 0),
        (29, 0),
        (31, 1),
        (200, 3),
        ("2 min", 2),
        ("1min", 1),
        ("0.05 h", 3),
        ("60 s", 1),
        ("6e1 s", 1),
    ],
)
def test_set_axis_index_by_value(image, values, value, index):
    values([0, 60, 120, 180])
    assert image.set_axis_index("time", value=value) == index


def test_set_axis_index_by_value_skips_missing_values(image, values):
    # The values go down, and are not even.
    values([10, None, 5, 1], unit="keV")
    assert image.set_axis_index("energy", value=4) == 2
    assert image.set_axis_index("energy", value="1100 eV") == 3


def test_set_axis_index_by_quantity(image, values):
    u = pytest.importorskip("astropy.units")
    values([1, 2, 3], unit="keV")
    assert image.set_axis_index("energy", value=2100 * u.eV) == 1
    with pytest.raises(CartaValidationFailed, match="cannot be converted"):
        image.set_axis_index("energy", value=2 * u.m)


@pytest.mark.parametrize(
    "value, message",
    [
        (211, "211 s is outside of the axis 'time', which goes from 0 to 180"),
        (-31, "outside"),
        ("5 parsecs", "cannot be converted"),
        ("5 GHz", "cannot be converted"),
        ("5", "not a number with a unit"),
        (float("inf"), "must be finite"),
    ],
)
def test_set_axis_index_outside_or_without_meaning(image, values, value, message):
    values([0, 60, 120, 180])
    with pytest.raises(CartaValidationFailed, match=message):
        image.set_axis_index("time", value=value)


def test_set_axis_index_of_an_axis_without_values(image, values):
    values([None, None], unit=None)
    with pytest.raises(CartaValidationFailed, match="no values for the axis 'beam'"):
        image.set_axis_index("beam", value=1)


# TIMES

# 2026-11-09 00:00 UTC
MJD = 61353


@pytest.mark.parametrize(
    "time, index",
    [
        ("2026-11-09T02:00", 2),
        ("2026-11-09T01:20", 1),
        ("2026-11-09T09:58+08:00", 2),
        ("2026-11-09T01:00:00Z", 1),
        (datetime(2026, 11, 9, 2, 10), 2),
        (datetime(2026, 11, 9, 9, tzinfo=timezone(timedelta(hours=8))), 1),
    ],
)
def test_set_axis_index_by_time(image, values, time, index):
    values([0, 1, 2], unit="h", zero_mjd=MJD)
    assert image.set_axis_index("time", time=time) == index


def test_set_axis_index_by_a_wrong_time(image, values):
    values([0, 1, 2], unit="h", zero_mjd=MJD)
    with pytest.raises(CartaValidationFailed, match="goes from 2026-11-09T00:00:00.00:00 to 2026-11-09T02:00:00"):
        image.set_axis_index("time", time="2026-11-10")
    with pytest.raises(CartaValidationFailed, match="'noon' is not a time"):
        image.set_axis_index("time", time="noon")


def test_times(image, values):
    values([0, 0.5, None], unit="d", zero_mjd=MJD)
    assert image.times() == (datetime(2026, 11, 9, tzinfo=UTC), datetime(2026, 11, 9, 12, tzinfo=UTC), None)
    assert image.axis_values("time") == (0, 0.5, None)


def test_times_are_right_to_the_microsecond(image, values):
    values([0.000001, 86399.999999], zero_mjd=MJD)
    assert [time.microsecond for time in image.times()] == [1, 999999]


@pytest.mark.parametrize("unit, zero_mjd", [("s", None), (None, MJD), ("furlong", MJD)])
def test_times_without_a_beginning(image, values, unit, zero_mjd):
    values([0, 1], unit=unit, zero_mjd=zero_mjd)
    for call in (image.times, lambda: image.set_axis_index("time", time="2026-11-09")):
        with pytest.raises(CartaValidationFailed, match="does not say when the times of the axis 'time' begin"):
            call()


def test_values_which_cannot_be_read(image, action):
    action.return_value = {"values": [1]}
    with pytest.raises(CartaBadResponse, match="values of an axis"):
        image.axis_values("time")


# SAVING


@pytest.fixture
def saved(session, action, mocker):
    mocker.patch.object(session, "resolve_file_path", lambda path: f"/data/{path}")
    action.return_value = {"id": 1, "status": "running"}
    return lambda: action.call_args.args[2]


@pytest.mark.parametrize(
    "value, expected",
    [
        ((0, 4), [0, 4, 1]),
        ([2, 2], [2, 2, 1]),
        (range(0, 5), [0, 4, 1]),
        (range(1, 8, 3), [1, 7, 3]),
        (3, [3, 3, 1]),
        ("current", "current"),
        (with_numpy(lambda np: np.int32(3)), [3, 3, 1]),
    ],
)
def test_save_a_range(image, saved, value, expected):
    image.save("new.fits", axis_ranges={"time": value}, wait=False)
    assert saved()["axisRanges"] == {"time": expected}


def test_save_without_a_range(image, saved):
    image.save("new.fits", wait=False)
    assert "axisRanges" not in saved()


@pytest.mark.parametrize(
    "value", [(4, 0), (0,), (0, 1, 2), range(0), range(5, 0, -1), range(-2, 3), -1, "all", None, (0, 1.5), True]
)
def test_save_a_wrong_range(image, saved, action, value):
    with pytest.raises(CartaValidationFailed, match="The range of the axis 'time'"):
        image.save("new.fits", axis_ranges={"time": value}, wait=False)
    action.assert_not_called()


# RESULTS

STATISTICS = {"fileId": 0, "regionId": -1, "channel": 0, "stokes": None, "values": {}, "units": {}}


def test_axis_indices_of_a_result():
    stats = RegionStatistics._from_frontend({**STATISTICS, "axisIndices": {"time": 3}})
    assert stats.axis_indices == {"time": 3} and stats.to_dict()["axis_indices"] == {"time": 3}
    # An older frontend does not send them.
    assert RegionStatistics._from_frontend(STATISTICS).axis_indices == {}


def test_axis_indices_of_a_moment_and_a_fit():
    request = {"regionId": -1, "moments": [0], "channelRange": {"min": 0, "max": 3}, "mask": 0, "keep": True}
    settings = MomentSettings._from_frontend({**request, "stokes": None, "restFreq": None, "axisIndices": {"time": 1}})
    assert settings.axis_indices == {"time": 1} and settings.masks == ()
    hash(settings)
    mask = {"min": 1, "max": None, "hides": "outside", "polarization": None}
    assert MomentSettings._from_frontend({**request, "stokes": None, "restFreq": None, "masks": [mask]}).masks == (
        Mask(1, None, "outside", None),
    )
    result = {**STATISTICS, "components": [], "initialValues": [], "integratedFlux": [], "log": "", "message": None}
    result.update(offset={"value": 0, "error": 0}, units={"amplitude": "K"}, modelImage=None, residualImage=None)
    fit = ImageFit._from_frontend({**result, "axisIndices": {"time": 2}}, lambda file_id: None)
    assert fit.axis_indices == {"time": 2} and fit.to_dict()["axis_indices"] == {"time": 2}


def test_a_result_says_which_masks_and_which_region_were_used():
    masks = [{"min": 1, "max": None, "hides": "outside", "polarization": 2}]
    shape = {"regionType": 3, "controlPoints": [{"x": 1, "y": 2}, {"x": 3, "y": 4}], "rotation": 10, "fileId": 7}
    stats = RegionStatistics._from_frontend({**STATISTICS, "regionId": 4, "masks": masks, "shape": shape})
    assert stats.masks == (Mask(1, None, "outside", Polarization.Q),)
    assert stats.region_shape == RegionShape(RegionType.RECTANGLE, ((1, 2), (3, 4)), 10, 7)
    values = json.loads(json.dumps(stats.to_dict()))
    assert values["masks"] == [{"min": 1, "max": None, "hide": "outside", "polarization": "Q"}]
    assert values["region_shape"] == {
        "region_type": "rectangle",
        "control_points": [[1, 2], [3, 4]],
        "rotation": 10,
        "image_id": 7,
    }
    assert RegionStatistics._from_frontend(STATISTICS).region_shape is None
