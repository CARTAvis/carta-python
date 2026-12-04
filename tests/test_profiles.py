import math

import numpy as np
import pytest

from carta.profiles import FittedLine, Line, ProfileFit
from carta.results import SpectralProfile
from carta.util import CartaBadResponse, CartaValidationFailed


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
    x, y = session.smooth_profile(np.arange(3), [0.1, float("nan"), 0.3], method, **kwargs)
    assert session_call_action.call_args.args == (
        "scripting.smoothProfile",
        {"x": [0, 1, 2], "y": [0.1, None, 0.3]},
        settings,
    )
    assert list(x) == [1, 2] and y[0] == 0.5 and math.isnan(y[1])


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
    ],
)
def test_smooth_profile_invalid(session, session_call_action, x, y, method, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        session.smooth_profile(x, y, method, **kwargs)
    session_call_action.assert_not_called()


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
    assert "channel" not in binned.to_astropy().colnames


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
    assert fit.units["integral"] == "Jy/beam * km/s" and fit.units["y_intercept"] == "Jy/beam"
    assert fit.initial_components == [Line(2.1, 0.6, 1, fixed=("amplitude",))]
    assert list(fit.x) == [1.0, 2.0, 4.0] and math.isnan(fit.model[2])
    plain = fit.to_dict()
    assert plain["residual"] == [-0.1, -0.2, None]
    assert plain["initial_components"][0]["fixed"] == ["amplitude"]
    assert plain["components"][0]["fwhm_error"] == 0


def test_fit_profile_with_lines_and_a_continuum(session, session_call_action):
    session_call_action.return_value = dict(FIT, continuum=dict(FIT["continuum"], order="linear"))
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
    assert fit.continuum == "linear"


def test_fit_profile_detecting_the_continuum(session, session_call_action):
    session_call_action.return_value = FIT
    session.fit_profile([1, 2, 3], [1, 2, 3], continuum="constant", detect_continuum=True)
    assert session_call_action.call_args.args[2] == {
        "function": "gaussian",
        "autoDetect": {"withContinuum": True},
        "continuum": {"order": "constant"},
    }


@pytest.mark.parametrize(
    "args, kwargs, message",
    [
        ((), {"function": "voigt"}, "voigt"),
        ((), {"continuum": "quadratic"}, "quadratic"),
        ((), {"slope": 1}, "Give the continuum"),
        ((), {"detect_continuum": True}, "Give the continuum"),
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
