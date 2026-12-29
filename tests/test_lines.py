import math

import pytest

from carta.constants import SpectralType as T, SpectralUnit as U
from carta.jobs import ScriptingJob
from carta.lines import LineList
from carta.spectral import SPEED_OF_LIGHT, SpectralAxis, _frequency_range
from carta.util import CartaActionFailed, CartaBadResponse, CartaJobFailed, CartaValidationFailed


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


RESULT = {
    "columns": [
        {"key": "species", "name": "Species", "unit": "", "type": "string"},
        {"key": "restFrequency", "name": "Rest Frequency", "unit": "MHz", "type": "number"},
        {"key": "intensityCdmsJpl", "name": "CDMS/JPL Intensity", "unit": "log10(nm^2 MHz)", "type": "number"},
        {"key": "energyUpperK", "name": "Upper Energy", "unit": "K", "type": "number"},
    ],
    "rows": [
        {"species": "COv=0", "restFrequency": 230538.0, "intensityCdmsJpl": -4.1, "energyUpperK": 16.6},
        {"species": "CH3OH", "restFrequency": 230540.1, "intensityCdmsJpl": None, "energyUpperK": None},
    ],
    "numRows": 2,
    "truncated": False,
}


def done(result):
    return {"id": 7, "status": "done", "progress": 1, "error": None, "reason": None, "result": result}


def test_session_search_lines(session, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(RESULT), None]
    lines = session.search_lines(("230.5 GHz", 230.6e9), intensity_limit=-5, max_rows=100)
    assert session_call_action.call_args_list[0].args == (
        "scripting.startLineSearch",
        {"frequencyMin": 230500.0, "frequencyMax": 230600.0, "intensityLimit": -5, "maxRows": 100},
    )
    assert session_call_action.call_args_list[-1].args == ("scripting.deleteJob", 7)
    assert isinstance(lines, LineList) and len(lines) == 2 and not lines.truncated
    assert lines[0]["species"] == "COv=0"
    assert [line["species"] for line in lines] == ["COv=0", "CH3OH"]
    assert lines.frequency_range == (230.5e9, 230.6e9)


def test_search_lines_without_waiting(session, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    assert isinstance(session.search_lines((1e9, 2e9), wait=False), ScriptingJob)
    assert session_call_action.call_args.args == (
        "scripting.startLineSearch",
        {"frequencyMin": 1000.0, "frequencyMax": 2000.0},
    )


@pytest.mark.parametrize(
    "frequency_range, kwargs",
    [
        ((2e9, 1e9), {}),
        ((1e9, 1e9), {}),
        ((-1, 1e9), {}),
        ((1e9, 22e9), {}),
        ((1e9,), {}),
        (("1 km/s", "2 km/s"), {}),
        ((1e9, 2e9), {"max_rows": 0}),
        ((1e9, 2e9), {"max_rows": True}),
        ((1e9, 2e9), {"intensity_limit": "high"}),
        ((1e9, 2e9), {"intensity_limit": float("nan")}),
        ((1e9, 2e9), {"intensity_limit": float("inf")}),
        ((1e9, 2e9), {"intensity_limit": -float("inf")}),
    ],
)
def test_search_lines_invalid(session, session_call_action, frequency_range, kwargs):
    with pytest.raises(CartaValidationFailed):
        session.search_lines(frequency_range, **kwargs)
    session_call_action.assert_not_called()


def test_search_lines_offline(session, session_call_action, no_sleep):
    failed = {"id": 7, "status": "failed", "progress": 0, "error": "the browser is offline", "reason": "offline"}
    session_call_action.side_effect = [{"id": 7, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed) as e:
        session.search_lines((1e9, 2e9))
    assert e.value.reason == "offline"
    assert "line search job" in str(e.value)


def test_search_lines_offline_at_the_start(session, session_call_action):
    session_call_action.side_effect = CartaActionFailed(
        "[offline] The browser is offline, so it cannot reach Splatalogue"
    )
    with pytest.raises(CartaActionFailed, match=r"\[offline\]"):
        session.search_lines((1e9, 2e9))
    assert session_call_action.call_count == 1


def test_image_search_lines_refuses_values_which_are_not_finite(image, session_call_action):
    with pytest.raises(CartaValidationFailed, match="nan is not a finite number"):
        image.search_lines((1e9, 2e9), intensity_limit=float("nan"))
    session_call_action.assert_not_called()


def test_image_search_lines_in_its_frequency_range(image, session_call_action, mocker):
    axis = SpectralAxis((230.0, 230.1, 230.2), T.FREQ, U.GHZ, None, None)
    mocker.patch.object(type(image), "_spectral_axis", return_value=(axis, None))
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.search_lines(wait=False)
    settings = session_call_action.call_args.args[1]
    assert settings == pytest.approx({"frequencyMin": 229950.0, "frequencyMax": 230250.0})


def test_image_search_lines_in_a_given_range(image, session_call_action, mocker):
    spectral_axis = mocker.patch.object(type(image), "_spectral_axis")
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.search_lines(("100 GHz", "101 GHz"), wait=False)
    spectral_axis.assert_not_called()
    assert session_call_action.call_args.args[1] == {"frequencyMin": 100000.0, "frequencyMax": 101000.0}


def test_image_without_a_spectral_axis(image, session_call_action, mocker):
    mocker.patch.object(type(image), "_spectral_axis", return_value=(None, "this image has only one channel"))
    with pytest.raises(CartaValidationFailed, match="only one channel. Give the frequency_range"):
        image.search_lines()
    session_call_action.assert_not_called()


def test_frequency_range_of_velocities_and_wavelengths():
    rest = 230.538e9
    radio = SpectralAxis((10, 5, 0), T.VRAD, U.KMS, None, rest)
    low, high = _frequency_range(radio)
    assert low == pytest.approx(rest * (1 - 12.5e3 / SPEED_OF_LIGHT))
    assert high == pytest.approx(rest * (1 + 2.5e3 / SPEED_OF_LIGHT))
    optical = SpectralAxis((0, 10), T.VOPT, U.KMS, None, rest)
    assert _frequency_range(optical)[0] == pytest.approx(rest / (1 + 15e3 / SPEED_OF_LIGHT))
    wave = SpectralAxis((1.3, 1.31), T.WAVE, U.MM, None, None)
    assert _frequency_range(wave) == pytest.approx((SPEED_OF_LIGHT / 1.315e-3, SPEED_OF_LIGHT / 1.295e-3))
    squared = SpectralAxis((1.69, 1.7161), T.WAVE, U.MM_SQUARE, None, None)
    assert _frequency_range(squared)[1] == pytest.approx(SPEED_OF_LIGHT / math.sqrt(1.67695) / 1e-3)
    gaps = SpectralAxis((None, 1.0, None, 3.0, None), T.FREQ, U.GHZ, None, None)
    assert _frequency_range(gaps) == pytest.approx((0.5e9, 3.5e9))


@pytest.mark.parametrize(
    "axis, message",
    [
        (SpectralAxis((0, 1), T.CHANNEL, None, None, None), "spectral coordinate"),
        (SpectralAxis((0, 1), None, None, None, None), "coordinate of its file"),
        (SpectralAxis((0, 1), T.VRAD, U.KMS, None, None), "no rest frequency"),
        (SpectralAxis((1.0, None), T.FREQ, U.GHZ, None, None), "fewer than two channels"),
        (SpectralAxis((1.0, 4.0), T.WAVE, U.MM_SQUARE, None, None), "squared wavelength -0.5 mm"),
        (SpectralAxis((1.0, 3.0), T.WAVE, U.MM, None, None), "wavelength 0 m is not positive"),
        (SpectralAxis((-1.0, 1.0), T.WAVE, U.MM, None, None), "is not positive"),
        (SpectralAxis((1.0, 2.0), T.FREQ, None, None, None), "spectral unit of this image is not known"),
        (SpectralAxis((-299000.0, -299700.0), T.VOPT, U.KMS, None, 1e9), "is not above -c"),
    ],
)
def test_frequency_range_refused(axis, message):
    with pytest.raises(CartaValidationFailed, match=message):
        _frequency_range(axis)


def test_line_list_columns_and_dict():
    lines = LineList._from_frontend(RESULT, (230.5e9, 230.6e9))
    assert [c.key for c in lines.columns] == ["species", "restFrequency", "intensityCdmsJpl", "energyUpperK"]
    assert lines.columns[1].numeric and not lines.columns[0].numeric
    assert lines.column("species") == ["COv=0", "CH3OH"]
    assert list(lines.column("restFrequency")) == pytest.approx([230538.0e6, 230540.1e6])
    with pytest.raises(KeyError, match="restFrequency"):
        lines.column("frequency")
    plain = lines.to_dict()
    assert plain["rows"][1]["energyUpperK"] is None and plain["frequency_range"] == [230.5e9, 230.6e9]
    assert plain["columns"][2]["unit"] == "log10(nm^2 MHz)"
    # The frequencies are converted to Hz; the logarithmic intensity is not.
    assert plain["columns"][1] == {"key": "restFrequency", "name": "Rest Frequency", "unit": "Hz", "numeric": True}
    assert plain["rows"][0]["restFrequency"] == pytest.approx(230538.0e6)
    assert plain["rows"][0]["intensityCdmsJpl"] == -4.1 and plain["rows"][1]["restFrequency"] == pytest.approx(
        230540.1e6
    )


def test_line_list_numeric_columns_are_numpy_arrays():
    np = pytest.importorskip("numpy")
    values = LineList._from_frontend(RESULT, (230.5e9, 230.6e9)).column("intensityCdmsJpl")
    assert isinstance(values, np.ndarray) and math.isnan(values[1])


def test_line_list_to_astropy():
    pytest.importorskip("astropy")
    table = LineList._from_frontend(RESULT, (230.5e9, 230.6e9)).to_astropy()
    assert str(table["restFrequency"].unit) == "Hz" and str(table["energyUpperK"].unit) == "K"
    assert table["intensityCdmsJpl"].description == "log10(nm^2 MHz)"
    assert list(table["species"]) == ["COv=0", "CH3OH"]


@pytest.mark.parametrize("result", [{}, dict(RESULT, columns=None), dict(RESULT, rows=[1])])
def test_line_list_that_cannot_be_read(result):
    with pytest.raises(CartaBadResponse):
        LineList._from_frontend(result, (1.0, 2.0))


def test_line_list_converts_mhz_to_the_nearest_hz():
    result = dict(
        RESULT, rows=[{"species": "X", "restFrequency": 132607.00994, "intensityCdmsJpl": None, "energyUpperK": None}]
    )
    lines = LineList._from_frontend(result, (1e9, 2e9))
    assert lines[0]["restFrequency"] == 132607009940.0


def test_line_list_renames_a_column_with_mhz_in_its_name():
    columns = [{"key": "restFrequency", "name": "Rest Frequency (MHz)", "unit": "MHz", "type": "number"}]
    lines = LineList._from_frontend(dict(RESULT, columns=columns, rows=[]), (1e9, 2e9))
    assert (lines.columns[0].name, lines.columns[0].unit) == ("Rest Frequency (Hz)", "Hz")
