import json
import math
from fractions import Fraction

import pytest

from carta.profiles import FittedLine, Line, ProfileFit
from carta.results import SpectralProfile
from carta.util import CartaBadResponse, CartaValidationFailed
from tests.helpers import with_numpy


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


PROFILE = {
    "fileId": 0,
    "regionId": 3,
    "statistic": "Mean",
    "stokes": None,
    "channels": [0, 1, 2, 3],
    "x": [1.0, 2.0, None, 4.0],
    "xUnit": "km/s",
    "xType": "VRAD",
    "xSystem": "LSRK",
    "y": [0.1, 0.5, 0.7, None],
    "yUnit": "Jy/beam",
}

FIT = {
    "function": "gaussian",
    "components": [
        {
            "center": 2.0,
            "centerError": 0.01,
            "amplitude": 0.7,
            "amplitudeError": None,
            "fwhm": 1.5,
            "fwhmError": 0,
            "integral": 1.1,
            "integralError": 0.02,
        }
    ],
    "continuum": {"order": "none", "yIntercept": 0, "yInterceptError": 0, "slope": 0, "slopeError": 0},
    "units": {
        "center": "km/s",
        "amplitude": "Jy/beam",
        "fwhm": "km/s",
        "integral": "Jy/beam * km/s",
        "yIntercept": "Jy/beam",
        "slope": "Jy/beam / km/s",
    },
    "detectedComponents": 1,
    "initialComponents": [
        {"center": 2.1, "amplitude": 0.6, "fwhm": 1, "fixedCenter": False, "fixedAmplitude": True, "fixedFwhm": False}
    ],
    "x": [1.0, 2.0, 4.0],
    "model": [0.2, 0.7, None],
    "residual": [-0.1, -0.2, None],
    "log": "Fitting log",
}


# SMOOTHING


@pytest.mark.parametrize(
    "method, kwargs, settings",
    [
        ("boxcar", {}, {"method": "boxcar"}),
        ("boxcar", {"width": 4}, {"method": "boxcar", "boxcarSize": 4}),
        ("gaussian", {"sigma": 2.5}, {"method": "gaussian", "gaussianSigma": 2.5}),
        ("hanning", {"width": 5}, {"method": "hanning", "hanningSize": 5}),
        ("decimation", {"width": 3}, {"method": "decimation", "decimationWidth": 3}),
        ("binning", {"width": 2}, {"method": "binning", "binWidth": 2}),
        (
            "savitzky_golay",
            {"width": 7, "order": 2},
            {"method": "savitzkyGolay", "savitzkyGolaySize": 7, "savitzkyGolayOrder": 2},
        ),
    ],
)
def test_smooth_profile(session, session_call_action, method, kwargs, settings):
    session_call_action.return_value = {"x": [1, 2], "y": [0.5, None], "settings": settings}
    x, y = session.smooth_profile([0, 1, 2], [0.1, float("nan"), 0.3], method, **kwargs)
    assert session_call_action.call_args.args == (
        "scripting.smoothProfile",
        {"x": [0, 1, 2], "y": [0.1, None, 0.3]},
        settings,
    )
    assert list(x) == [1, 2] and y[0] == 0.5


def test_smooth_profile_with_numpy_arrays(session, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = {"x": [1, 2], "y": [0.5, None], "settings": {"method": "boxcar"}}
    x, y = session.smooth_profile(np.arange(3), np.array([0.1, np.nan, 0.3]), "boxcar")
    assert session_call_action.call_args.args[1] == {"x": [0, 1, 2], "y": [0.1, None, 0.3]}
    assert isinstance(y, np.ndarray) and list(x) == [1, 2] and y[0] == 0.5 and math.isnan(y[1])


@pytest.mark.parametrize(
    "x, y, method, kwargs, message",
    [
        ([1, 2], [1], "boxcar", {}, "same length"),
        ([1, None], [1, 2], "boxcar", {}, "Every x value"),
        ([1, 2], [1, "a"], "boxcar", {}, "Every y value"),
        ([1, 2], [1, 2], "boxcar", {"sigma": 2}, "Only the gaussian"),
        ([1, 2], [1, 2], "gaussian", {"width": 3}, "has no width"),
        ([1, 2], [1, 2], "hanning", {"order": 1}, "Only the savitzky_golay"),
        ([1, 2], [1, 2], "median", {}, "median"),
        ([1, 2], [1, 2], "boxcar", {"width": 1}, "1"),
        ([1, 2], [1, 2], "savitzky_golay", {"order": 5}, "5"),
        ([1, 2], [1, 2], "savitzky_golay", {"order": True}, "number was expected"),
        ([1, 2], [1, 2], "boxcar", {"width": True}, "number was expected"),
        ([1, 2], [1, 2], "gaussian", {"sigma": float("nan")}, "finite"),
        ([1, 2], [1, 2], "gaussian", {"sigma": float("inf")}, "finite"),
        ([1, 2], [1, 2], "gaussian", {"sigma": 10**400}, "finite"),
        ([1, 10**400], [1, 2], "boxcar", {}, "Every x value"),
        ([1, 2], [1, 10**400], "boxcar", {}, "Every y value"),
        (with_numpy(lambda np: np.zeros((2, 2))), [1, 2], "boxcar", {}, "one-dimensional"),
    ],
)
def test_smooth_profile_invalid(session, session_call_action, x, y, method, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        session.smooth_profile(x, y, method, **kwargs)
    session_call_action.assert_not_called()


def test_smooth_profile_with_numpy_scalars(session, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = {"x": [1, 2], "y": [0.5, 0.6]}
    session.smooth_profile([1, 2], [1, 2], "savitzky_golay", width=np.int64(7), order=np.int32(2))
    session.smooth_profile([1, 2], [1, 2], "gaussian", sigma=np.float32(2.5))
    first, second = (c.args[2] for c in session_call_action.call_args_list)
    assert first == {"method": "savitzkyGolay", "savitzkyGolaySize": 7, "savitzkyGolayOrder": 2}
    assert type(first["savitzkyGolaySize"]) is int and type(second["gaussianSigma"]) is float


def test_smooth_a_spectral_profile_without_some_spectral_values(session, session_call_action):
    profile = SpectralProfile._from_frontend(PROFILE, session)
    session_call_action.return_value = {"x": [1.0, 2.0, 4.0], "y": [0.2, 0.4, None]}
    smoothed = profile.smooth("boxcar")
    assert session_call_action.call_args.args[1] == {"x": [1.0, 2.0, 4.0], "y": [0.1, 0.5, None]}
    assert list(smoothed.channels) == [0, 1, 3] and list(smoothed.x) == [1.0, 2.0, 4.0]


def test_smooth_a_spectral_profile(session, session_call_action):
    profile = SpectralProfile._from_frontend(dict(PROFILE, x=[1.0, 2.0, 3.0, 4.0]), session)
    session_call_action.return_value = {"x": [1, 2, 3, 4], "y": [0.2, 0.4, 0.6, None]}
    smoothed = profile.smooth("hanning")
    assert list(smoothed.channels) == [0, 1, 2, 3] and smoothed.y[2] == 0.6
    assert smoothed.x_unit == "km/s" and smoothed.region_id == 3
    session_call_action.return_value = {"x": [1.5, 3.5], "y": [0.3, None]}
    binned = profile.smooth("binning", width=2)
    assert binned.channels is None and len(binned) == 2
    assert binned.to_dict()["channels"] is None


def test_binned_profile_to_astropy_has_no_channel_column(session, session_call_action):
    pytest.importorskip("astropy")
    profile = SpectralProfile._from_frontend(dict(PROFILE, x=[1.0, 2.0, 3.0, 4.0]), session)
    session_call_action.return_value = {"x": [1.5, 3.5], "y": [0.3, None]}
    assert "channel" not in profile.smooth("binning", width=2).to_astropy().colnames


def test_profile_without_a_session():
    profile = SpectralProfile._from_frontend(PROFILE)
    with pytest.raises(CartaValidationFailed, match="no session"):
        profile.smooth("boxcar")


# FITTING


def test_fit_profile_with_automatic_detection(session, session_call_action):
    session_call_action.return_value = FIT
    fit = session.fit_profile([1, 2, 4], [0.1, 0.5, None], x_unit="km/s", y_unit="Jy/beam")
    assert session_call_action.call_args.args == (
        "scripting.fitProfile",
        {"x": [1, 2, 4], "y": [0.1, 0.5, None]},
        {"function": "gaussian", "autoDetect": True, "xUnit": "km/s", "yUnit": "Jy/beam"},
    )
    assert isinstance(fit, ProfileFit) and len(fit) == 1 and isinstance(fit[0], FittedLine)
    line = fit[0]
    assert (line.center, line.center_error, line.amplitude_error, line.integral) == (2.0, 0.01, None, 1.1)
    assert fit.continuum is None and fit.detected_components == 1
    assert (fit.y_intercept, fit.y_intercept_error, fit.slope, fit.slope_error) == (None, None, None, None)
    assert fit.units["integral"] == "Jy/beam * km/s" and fit.units["y_intercept"] == "Jy/beam"
    assert fit.initial_components == [Line(2.1, 0.6, 1, fixed=("amplitude",))]
    assert list(fit.x) == [1.0, 2.0, 4.0]
    plain = fit.to_dict()
    assert plain["residual"] == [-0.1, -0.2, None]
    assert plain["initial_components"][0]["fixed"] == ["amplitude"]
    assert plain["components"][0]["fwhm_error"] == 0
    assert plain["y_intercept"] is None and plain["slope_error"] is None


def test_fit_profile_values_are_numpy_arrays(session, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = FIT
    fit = session.fit_profile([1, 2, 4], [0.1, 0.5, None])
    assert isinstance(fit.model, np.ndarray) and math.isnan(fit.model[2]) and math.isnan(fit.residual[2])


def test_fit_profile_with_lines_and_a_continuum(session, session_call_action):
    session_call_action.return_value = dict(FIT, continuum=dict(FIT["continuum"], order="linear", slope=0.02))
    fit = session.fit_profile(
        [1, 2, 3],
        [1, 2, 3],
        [Line(2, 1, 0.5, fixed={"center", "fwhm"}), Line(3, -0.5, 1)],
        function="lorentzian",
        continuum="linear",
        y_intercept=0.1,
        slope=0.01,
        fixed_continuum=["slope"],
        x_range=(1, 3),
    )
    assert session_call_action.call_args.args[2] == {
        "function": "lorentzian",
        "components": [
            {"center": 2, "amplitude": 1, "fwhm": 0.5, "fixedCenter": True, "fixedAmplitude": False, "fixedFwhm": True},
            {
                "center": 3,
                "amplitude": -0.5,
                "fwhm": 1,
                "fixedCenter": False,
                "fixedAmplitude": False,
                "fixedFwhm": False,
            },
        ],
        "continuum": {"order": "linear", "yIntercept": 0.1, "slope": 0.01, "fixedSlope": True},
        "range": [1, 3],
    }
    assert fit.continuum == "linear" and fit.slope == 0.02 and fit.y_intercept == 0


def test_fit_profile_detecting_the_continuum(session, session_call_action):
    session_call_action.return_value = dict(FIT, continuum=dict(FIT["continuum"], order="constant", yIntercept=0.3))
    fit = session.fit_profile([1, 2, 3], [1, 2, 3], detect_continuum=True)
    assert session_call_action.call_args.args[2] == {"function": "gaussian", "autoDetect": {"withContinuum": True}}
    assert fit.continuum == "constant" and fit.y_intercept == 0.3
    session.fit_profile([1, 2, 3], [1, 2, 3], detect_continuum=True, fixed_continuum=["y_intercept"])
    assert session_call_action.call_args.args[2] == {
        "function": "gaussian",
        "autoDetect": {"withContinuum": True},
        "continuum": {"fixedYIntercept": True},
    }


def test_fit_profile_with_numpy_scalars(session, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = FIT
    session.fit_profile(
        [1, 2, 3],
        [1, 2, 3],
        [Line(np.float32(2), np.int64(1), np.float64(0.5))],
        continuum="linear",
        y_intercept=np.float32(0.5),
        slope=np.int64(1),
        x_range=np.array([1, 3]),
    )
    settings = session_call_action.call_args.args[2]
    assert settings["components"][0] == {
        "center": 2,
        "amplitude": 1,
        "fwhm": 0.5,
        "fixedCenter": False,
        "fixedAmplitude": False,
        "fixedFwhm": False,
    }
    assert settings["continuum"] == {"order": "linear", "yIntercept": 0.5, "slope": 1} and settings["range"] == [1, 3]
    values = [*settings["components"][0].values(), *settings["continuum"].values(), *settings["range"]]
    assert not any(type(v).__module__ == "numpy" for v in values)


def test_fit_profile_with_other_real_numbers(session, session_call_action):
    session_call_action.return_value = FIT
    session.fit_profile(
        [Fraction(1), Fraction(2), 3],
        [1, Fraction(1, 2), Fraction(1, 4)],
        [Line(Fraction(2), Fraction(3, 2), Fraction(1, 2))],
        continuum="linear",
        y_intercept=Fraction(1, 2),
        slope=Fraction(3, 2),
        x_range=(Fraction(1), Fraction(3)),
    )
    profile, settings = session_call_action.call_args.args[1:3]
    assert profile == {"x": [1.0, 2.0, 3.0], "y": [1.0, 0.5, 0.25]}
    assert settings["continuum"] == {"order": "linear", "yIntercept": 0.5, "slope": 1.5} and settings["range"] == [1, 3]
    json.dumps([profile, settings])


def test_smooth_profile_with_other_real_numbers(session, session_call_action):
    session_call_action.return_value = {"x": [1, 2], "y": [0.5, 0.6]}
    session.smooth_profile([1, 2], [1, 2], "savitzky_golay", width=Fraction(7), order=Fraction(2))
    session.smooth_profile([1, 2], [1, 2], "gaussian", sigma=Fraction(5, 2))
    first, second = (c.args[2] for c in session_call_action.call_args_list)
    assert first == {"method": "savitzkyGolay", "savitzkyGolaySize": 7, "savitzkyGolayOrder": 2}
    assert second["gaussianSigma"] == 2.5
    json.dumps([first, second])


def test_fit_profile_with_every_value_fixed_is_sent_to_the_frontend(session, session_call_action):
    # The frontend refuses it with [invalid_settings].
    session_call_action.return_value = FIT
    session.fit_profile([1, 2, 3], [1, 2, 3], [Line(1, 1, 1, fixed={"center", "amplitude", "fwhm"})])
    component = session_call_action.call_args.args[2]["components"][0]
    assert component["fixedCenter"] and component["fixedAmplitude"] and component["fixedFwhm"]


def test_line_fixed_parameters_are_normalised():
    line = Line(1, 1, 1, fixed={"fwhm", "center"})
    assert line.fixed == ("center", "fwhm") and line == Line(1, 1, 1, fixed=["center", "fwhm", "center"])
    assert hash(line) == hash(Line(1, 1, 1, fixed=("fwhm", "center")))


@pytest.mark.parametrize(
    "args, kwargs, message",
    [
        ((), {"function": "voigt"}, "voigt"),
        ((), {"continuum": "quadratic"}, "quadratic"),
        ((), {"slope": 1}, "Give the continuum"),
        ((), {"detect_continuum": True, "continuum": "constant"}, "leave out continuum"),
        ((), {"detect_continuum": True, "y_intercept": 1}, "leave out continuum"),
        ((), {"detect_continuum": True, "slope": 1}, "leave out continuum"),
        ((), {"continuum": "linear", "fixed_continuum": True}, "fixed continuum"),
        ((), {"continuum": "linear", "fixed_continuum": [["slope"]]}, "fixed continuum"),
        ((), {"continuum": "linear", "y_intercept": float("nan")}, "finite"),
        ((), {"continuum": "linear", "slope": float("inf")}, "finite"),
        ((), {"continuum": "linear", "y_intercept": 10**400}, "finite"),
        (([Line(1, 10**400, 1)],), {}, "the amplitude"),
        ((), {"x_range": (float("-inf"), 3)}, "finite"),
        ((), {"continuum": "linear", "slope": True}, "number was expected"),
        (([Line(1, 1, float("nan"))],), {}, "the FWHM"),
        (([Line(True, 1, 1)],), {}, "the center"),
        (([Line(1, 1, 1, fixed=[["center"]])],), {}, "Line 0 is not valid"),
        (([Line(1, 1, 1)],), {"continuum": "constant", "detect_continuum": True}, "leave out the components"),
        ((), {"continuum": "constant", "slope": 1}, "no slope"),
        ((), {"continuum": "linear", "fixed_continuum": "slope"}, "fixed continuum"),
        ((), {"x_range": (3, 1)}, "min below max"),
        (([],), {}, "at least 1"),
        (([Line(1, 0, 1)],), {}, "Line 0 is not valid: the amplitude"),
        (([Line(1, 1, 1), Line(1, 1, 1, fixed={"width"})],), {}, "Line 1 is not valid: 'width'"),
        (([Line(1, 1, 1, fixed="center")],), {}, "collection of names"),
    ],
)
def test_fit_profile_invalid(session, session_call_action, args, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        session.fit_profile([1, 2, 3], [1, 2, 3], *args, **kwargs)
    session_call_action.assert_not_called()


def test_fit_a_spectral_profile(session, session_call_action):
    profile = SpectralProfile._from_frontend(PROFILE, session)
    session_call_action.return_value = FIT
    profile.fit(continuum="constant", x_range=(1, 4))
    assert session_call_action.call_args.args == (
        "scripting.fitProfile",
        {"x": [1.0, 2.0, 4.0], "y": [0.1, 0.5, None]},
        {
            "function": "gaussian",
            "autoDetect": True,
            "continuum": {"order": "constant"},
            "range": [1, 4],
            "xUnit": "km/s",
            "yUnit": "Jy/beam",
        },
    )


@pytest.mark.parametrize("result", [{}, dict(FIT, components=[{}]), dict(FIT, continuum=None)])
def test_fit_that_cannot_be_read(result):
    with pytest.raises(CartaBadResponse):
        ProfileFit._from_frontend(result)


# SHOWING A FIT

PLACED = {"id": "spectral-profiler-0", "type": "spectral-profiler", "title": "Z Profile", "place": "docked"}


def test_show_a_profile_with_its_fit(session, session_call_action):
    raw = dict(PROFILE, regionId=3, x=[1.0, 2.0, 3.0, 4.0], xUnit="km/s", yUnit="Jy/beam")
    profile = SpectralProfile._from_frontend(raw, session)
    session_call_action.return_value = FIT
    fit = profile.fit()
    session_call_action.return_value = PLACED
    assert profile.show(fit).widget_id == "spectral-profiler-0"
    action, image_id, region_id, settings = session_call_action.call_args.args
    assert (action, image_id, region_id) == ("scripting.showSpectralProfile", profile.image_id, 3)
    assert (settings["xUnit"], settings["yUnit"], settings["isFloating"]) == ("km/s", "Jy/beam", False)
    # The fit goes back as the frontend gave it.
    for key in ("function", "components", "continuum", "initialComponents", "log"):
        assert settings["fit"][key] == FIT[key]
    # The fit used 3 of the 4 values.
    assert settings["range"] == [1 - 0.75, 4 + 0.75]
    profile.show(floating=True)
    settings = session_call_action.call_args.args[3]
    assert "fit" not in settings and "range" not in settings and settings["isFloating"] is True


def test_show_refuses_what_the_widget_cannot_show(session, session_call_action):
    with pytest.raises(CartaValidationFailed, match="whole image"):
        SpectralProfile._from_frontend(dict(PROFILE, regionId=-1), session).show()
    with pytest.raises(CartaValidationFailed, match="no session"):
        SpectralProfile._from_frontend(dict(PROFILE, regionId=3)).show()
    session_call_action.return_value = FIT
    fit = session.fit_profile([1, 2, 4], [1, 2, 3])
    session_call_action.reset_mock()
    with pytest.raises(CartaValidationFailed, match="other units"):
        SpectralProfile._from_frontend(dict(PROFILE, regionId=3, xUnit="GHz"), session).show(fit)
    session_call_action.assert_not_called()


def test_show_refuses_the_fit_of_another_profile(session, session_call_action):
    raw = dict(PROFILE, regionId=3, channels=[0, 1, 3], x=[1.0, 2.0, 4.0], y=[0.1, 0.5, 0.7])
    first, second = (SpectralProfile._from_frontend(dict(raw, regionId=id), session) for id in (3, 4))
    answer = dict(FIT, x=[1.0, 2.0, 4.0], model=[0.2, 0.7, 0.6], residual=[-0.1, -0.2, 0.1])
    session_call_action.return_value = answer
    of_first, of_values = first.fit(), session.fit_profile(list(first.x), list(first.y))
    of_others = session.fit_profile([1.0, 2.0, 4.0], [5, 6, 7])
    session_call_action.return_value = PLACED
    first.show(of_first)
    first.show(of_values)
    session_call_action.reset_mock()
    with pytest.raises(CartaValidationFailed, match="another profile"):
        second.show(of_first)
    changed = SpectralProfile._from_frontend(dict(raw, y=[5, 6, 7]), session)
    with pytest.raises(CartaValidationFailed, match="another profile"):
        changed.show(of_others)
    session_call_action.assert_not_called()
