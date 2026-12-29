import pytest

from carta.jobs import ScriptingJob
from carta.vector_overlay import VectorOverlay
from carta.util import Macro, CartaValidationFailed
from carta.constants import VectorOverlaySource as VOS, Polarization as Pol, Auto, Colormap as CM
from tests.helpers import with_numpy

# FIXTURES


@pytest.fixture
def vector_overlay(image):
    return VectorOverlay(image)


@pytest.fixture
def call_action(vector_overlay, mock_call_action):
    return mock_call_action(vector_overlay)


@pytest.fixture
def method(vector_overlay, mock_method):
    return mock_method(vector_overlay)


@pytest.fixture
def image_call_action(image, mock_call_action):
    return mock_call_action(image)


@pytest.fixture(params=["configure", "plot"])
def configure_or_plot(request, vector_overlay, mocker):
    """Run each configuration test through both configure and plot, which draws nothing here."""
    mocker.patch.object(vector_overlay, "apply")
    return getattr(vector_overlay, request.param)


# The frontend attributes in the order of the setVectorOverlayConfiguration parameters.
CONFIGURATION_ATTRIBUTES = (
    "angularSource",
    "intensitySource",
    "pixelAveraging",
    "isFractionalIntensity",
    "isThresholdEnabled",
    "threshold",
    "isDebiasing",
    "qError",
    "uError",
    "thresholdOption",
)


def expected_configuration(**values):
    """The expected configuration arguments. Attributes that are not given keep their current value."""
    return tuple(values.get(attribute, f"M({attribute})") for attribute in CONFIGURATION_ATTRIBUTES)


# The parameters which plot gives to apply by default
APPLIED = {"wait": True, "timeout": None}


# TESTS


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        # Everything
        (
            {
                "angular_source": VOS.CURRENT,
                "intensity_source": VOS.CURRENT,
                "pixel_averaging": 1,
                "fractional_intensity": True,
                "threshold_enabled": True,
                "threshold": 3,
                "threshold_option": Pol.I,
                "debiasing": True,
                "q_error": 4,
                "u_error": 5,
            },
            {
                "angularSource": VOS.CURRENT,
                "intensitySource": VOS.CURRENT,
                "pixelAveraging": 1,
                "isFractionalIntensity": True,
                "isThresholdEnabled": True,
                "threshold": 3,
                "isDebiasing": True,
                "qError": 4,
                "uError": 5,
                "thresholdOption": Pol.I,
            },
        ),
        # Pixel averaging is passed directly to the frontend
        ({"pixel_averaging": 1}, {"pixelAveraging": 1}),
        # Deduce threshold flag
        ({"threshold": 2}, {"isThresholdEnabled": True, "threshold": 2}),
        # Don't deduce threshold flag
        ({"threshold": 2, "threshold_enabled": False}, {"isThresholdEnabled": False, "threshold": 2}),
        # Deduce debiasing flag
        ({"q_error": 3, "u_error": 4}, {"isDebiasing": True, "qError": 3, "uError": 4}),
        # Don't deduce debiasing flag
        ({"q_error": 3, "u_error": 4, "debiasing": False}, {"isDebiasing": False, "qError": 3, "uError": 4}),
        # Disable debiasing (no q_error)
        ({"u_error": 4, "debiasing": True}, {"isDebiasing": False, "uError": 4}),
        # Disable debiasing (no u_error)
        ({"q_error": 3, "debiasing": True}, {"isDebiasing": False, "qError": 3}),
    ],
)
def test_configure(vector_overlay, call_action, method, kwargs, expected):
    method("macro", lambda _, v: f"M({v})")
    vector_overlay.configure(**kwargs)
    if expected is None:
        call_action.assert_not_called()
    else:
        call_action.assert_called_with("setVectorOverlayConfiguration", *expected_configuration(**expected))


@pytest.mark.parametrize("value", [True, False, with_numpy(lambda np: np.True_), None])
def test_fractional_intensity_accepts_boolean_or_preserves_current(
    value, configure_or_plot, call_action, image_call_action, method
):
    method("macro", lambda _, attribute: f"M({attribute})")

    configure_or_plot(pixel_averaging=4, fractional_intensity=value)

    expected = {"pixelAveraging": 4}
    if value is not None:
        expected["isFractionalIntensity"] = bool(value)
    call_action.assert_called_once_with("setVectorOverlayConfiguration", *expected_configuration(**expected))
    if value is not None:
        assert call_action.call_args.args[4] is bool(value)


@pytest.mark.parametrize("parameter, index", [("threshold_enabled", 5), ("debiasing", 7)])
@pytest.mark.parametrize("value", [False, with_numpy(lambda np: np.True_)])
def test_flags_are_sent_as_booleans(parameter, index, value, configure_or_plot, call_action, image_call_action, method):
    method("macro", lambda _, attribute: f"M({attribute})")

    configure_or_plot(**{parameter: value})

    assert call_action.call_args.args[index] is bool(value)


@pytest.mark.parametrize("value", [0, 1, 1.0, 2, -1, 0.5, "true"])
def test_fractional_intensity_rejects_non_boolean(value, configure_or_plot, call_action, image_call_action):
    with pytest.raises(CartaValidationFailed, match="boolean"):
        configure_or_plot(fractional_intensity=value)

    call_action.assert_not_called()
    image_call_action.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        (VOS.CURRENT,),
        (VOS.CURRENT, VOS.CURRENT),
        # The removed pixel_averaging_enabled flag followed by a width, as in 1.x
        (None, None, True, 4),
    ],
)
def test_all_parameters_are_keyword_only(args, configure_or_plot, call_action, image_call_action):
    with pytest.raises(TypeError, match="takes no positional arguments"):
        configure_or_plot(*args)

    call_action.assert_not_called()
    image_call_action.assert_not_called()


@pytest.mark.parametrize("value", [0, -3, 2.5])
def test_pixel_averaging_must_be_positive_integer(configure_or_plot, call_action, image_call_action, value):
    with pytest.raises(CartaValidationFailed):
        configure_or_plot(pixel_averaging=value)
    call_action.assert_not_called()
    image_call_action.assert_not_called()


def test_pixel_averaging_enabled_is_removed(configure_or_plot, call_action, image_call_action):
    with pytest.raises(CartaValidationFailed, match="pixel_averaging_enabled"):
        configure_or_plot(pixel_averaging_enabled=False)

    call_action.assert_not_called()
    image_call_action.assert_not_called()


def test_threshold_option_is_forwarded_by_keyword(configure_or_plot, call_action, image_call_action, method):
    method("macro", lambda _, value: f"M({value})")

    configure_or_plot(threshold_option=Pol.PLINEAR)

    call_action.assert_called_once_with(
        "setVectorOverlayConfiguration", *expected_configuration(thresholdOption=Pol.PLINEAR)
    )


def test_threshold_option_rejects_unsupported_polarization(configure_or_plot, call_action):
    with pytest.raises(CartaValidationFailed):
        configure_or_plot(threshold_option=Pol.Q)
    call_action.assert_not_called()


def test_set_thickness(vector_overlay, call_action):
    vector_overlay.set_thickness(5)
    call_action.assert_called_with("setThickness", 5)


@pytest.mark.parametrize(
    "args,kwargs,expected_args",
    [
        # Nothing
        # Everything
        ((2, 3), {}, ("setIntensityRange", 2, 3)),
        # No intensity min; auto intensity max
        ((), {"intensity_max": Auto.AUTO}, ("setIntensityRange", "M(intensityMin)", Macro.UNDEFINED)),
        # Auto intensity min; no intensity max
        ((), {"intensity_min": Auto.AUTO}, ("setIntensityRange", Macro.UNDEFINED, "M(intensityMax)")),
    ],
)
def test_set_intensity_range(vector_overlay, call_action, method, args, kwargs, expected_args):
    method("macro", lambda _, v: f"M({v})")
    vector_overlay.set_intensity_range(*args, **kwargs)
    if expected_args is not None:
        call_action.assert_called_with(*expected_args)
    else:
        call_action.assert_not_called()


def test_set_length_range(vector_overlay, call_action):
    vector_overlay.set_length_range(2, 3)
    call_action.assert_called_with("setLengthRange", 2, 3)


def test_set_length_range_accepts_equal_values(vector_overlay, call_action):
    vector_overlay.set_length_range(0, 0)
    call_action.assert_called_with("setLengthRange", 0, 0)


@pytest.mark.parametrize("args", [(-1, 3), (2, -1), (5, 3)])
def test_set_length_range_refuses_negative_or_reversed_values(vector_overlay, call_action, args):
    with pytest.raises(CartaValidationFailed):
        vector_overlay.set_length_range(*args)
    call_action.assert_not_called()


@pytest.mark.parametrize("thickness", [0.5, 10])
def test_set_thickness_accepts_the_range_of_the_gui(vector_overlay, call_action, thickness):
    vector_overlay.set_thickness(thickness)
    call_action.assert_called_with("setThickness", thickness)


@pytest.mark.parametrize("thickness", [0, 0.4, 10.5, -1])
def test_set_thickness_refuses_values_outside_the_range_of_the_gui(vector_overlay, call_action, thickness):
    with pytest.raises(CartaValidationFailed):
        vector_overlay.set_thickness(thickness)
    call_action.assert_not_called()


def test_set_rotation_offset(vector_overlay, call_action):
    vector_overlay.set_rotation_offset(5)
    call_action.assert_called_with("setRotationOffset", 5)


def test_set_color(mocker, vector_overlay, call_action):
    vector_overlay.set_color("blue")
    call_action.assert_has_calls(
        [
            mocker.call("setColor", "blue"),
            mocker.call("setColormapEnabled", False),
        ]
    )


def test_set_colormap(mocker, vector_overlay, call_action):
    vector_overlay.set_colormap(CM.VIRIDIS)
    call_action.assert_has_calls(
        [
            mocker.call("setColormap", CM.VIRIDIS),
            mocker.call("setColormapEnabled", True),
        ]
    )


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([0.5, 1.5], {}, [("setColormapBias", 0.5), ("setColormapContrast", 1.5)]),
        ([], {"bias": 0.5}, [("setColormapBias", 0.5)]),
        ([], {"contrast": 1.5}, [("setColormapContrast", 1.5)]),
        ([], {"contrast": 2.5}, [("setColormapContrast", 2.5)]),
        ([-1, 3], {}, [("setColormapBias", -1), ("setColormapContrast", 3)]),
    ],
)
def test_set_bias_and_contrast(mocker, vector_overlay, call_action, args, kwargs, expected_calls):
    vector_overlay.set_bias_and_contrast(*args, **kwargs)
    call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize("kwargs", [{"bias": -1.5}, {"bias": 1.5}, {"contrast": -0.5}, {"contrast": 3.5}])
def test_set_bias_and_contrast_invalid(vector_overlay, call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        vector_overlay.set_bias_and_contrast(**kwargs)
    call_action.assert_not_called()


@pytest.fixture
def session_call_action(vector_overlay, mocker):
    """Answers like a frontend whose job is done."""
    state = {
        "id": 3,
        "status": "done",
        "progress": 1,
        "error": None,
        "notes": [],
        "result": {"fileId": 0, "channel": 0},
    }
    return mocker.patch.object(vector_overlay.session, "call_action", return_value=state)


def test_apply_waits_for_the_drawing(mocker, vector_overlay, session_call_action):
    assert vector_overlay.apply() is None
    assert session_call_action.call_args_list[:2] == [
        mocker.call("scripting.startVectorOverlay", vector_overlay.image.image_id, {}, response_expected=True),
        mocker.call("scripting.getJob", 3, response_expected=True),
    ]


def test_apply_without_waiting(vector_overlay, session_call_action):
    job = vector_overlay.apply(wait=False)
    assert isinstance(job, ScriptingJob) and job.job_id == 3
    session_call_action.assert_called_once()


def test_plot_gives_the_wait_parameters_to_apply(mocker, vector_overlay, call_action):
    apply = mocker.patch.object(vector_overlay, "apply")
    assert vector_overlay.plot(color="red", wait=False, timeout=5) is apply.return_value
    apply.assert_called_once_with(wait=False, timeout=5)


def test_clear(vector_overlay, image_call_action):
    vector_overlay.clear()
    image_call_action.assert_called_with("clearVectorOverlay", True)


CONFIGURATION_NONE = {
    "angular_source": None,
    "intensity_source": None,
    "pixel_averaging": None,
    "fractional_intensity": None,
    "threshold_enabled": None,
    "threshold": None,
    "threshold_option": None,
    "debiasing": None,
    "q_error": None,
    "u_error": None,
}


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        (
            [],
            {
                "angular_source": VOS.CURRENT,
                "intensity_source": VOS.CURRENT,
                "pixel_averaging": 1,
                "fractional_intensity": True,
                "threshold_enabled": True,
                "threshold": 3,
                "threshold_option": Pol.I,
                "debiasing": True,
                "q_error": 4,
                "u_error": 5,
                "thickness": 1,
                "intensity_min": 2,
                "intensity_max": 3,
                "length_min": 4,
                "length_max": 5,
                "rotation_offset": 6,
                "color": "blue",
                "colormap": CM.VIRIDIS,
                "bias": 0.5,
                "contrast": 1.5,
            },
            [
                (
                    "configure",
                    {
                        "angular_source": VOS.CURRENT,
                        "intensity_source": VOS.CURRENT,
                        "pixel_averaging": 1,
                        "fractional_intensity": True,
                        "threshold_enabled": True,
                        "threshold": 3,
                        "threshold_option": Pol.I,
                        "debiasing": True,
                        "q_error": 4,
                        "u_error": 5,
                    },
                ),
                ("set_thickness", 1),
                ("set_intensity_range", 2, 3),
                ("set_length_range", 4, 5),
                ("set_rotation_offset", 6),
                ("set_color", "blue"),
                ("set_colormap", CM.VIRIDIS),
                ("set_bias_and_contrast", 0.5, 1.5),
                ("apply", APPLIED),
            ],
        ),
        (
            [],
            {"pixel_averaging": 1, "thickness": 2, "color": "blue", "bias": 0.5},
            [
                ("configure", {**CONFIGURATION_NONE, "pixel_averaging": 1}),
                ("set_thickness", 2),
                ("set_color", "blue"),
                ("set_bias_and_contrast", 0.5, None),
                ("apply", APPLIED),
            ],
        ),
        (
            [],
            {"angular_source": VOS.COMPUTED},
            [("configure", {**CONFIGURATION_NONE, "angular_source": VOS.COMPUTED}), ("apply", APPLIED)],
        ),
        ([], {"thickness": 2}, [("set_thickness", 2), ("apply", APPLIED)]),
    ],
)
def test_plot(vector_overlay, method, args, kwargs, expected_calls):
    mocks = {}
    for method_name in (
        "configure",
        "set_thickness",
        "set_intensity_range",
        "set_length_range",
        "set_rotation_offset",
        "set_color",
        "set_colormap",
        "set_bias_and_contrast",
        "apply",
    ):
        mocks[method_name] = method(method_name, None)

    vector_overlay.plot(*args, **kwargs)

    for method_name, *expected_args in expected_calls:
        if method_name in ("configure", "apply"):
            (expected_keywords,) = expected_args
            mocks[method_name].assert_called_with(**expected_keywords)
        else:
            mocks[method_name].assert_called_with(*expected_args)
    if not any(name == "configure" for name, *_ in expected_calls):
        mocks["configure"].assert_not_called()


@pytest.mark.parametrize("state", [True, False])
def test_set_visible(vector_overlay, call_action, state):
    vector_overlay.set_visible(state)
    call_action.assert_called_with("setVisible", state)


def test_show(vector_overlay, method):
    mock_set_visible = method("set_visible", None)
    vector_overlay.show()
    mock_set_visible.assert_called_with(True)


def test_hide(vector_overlay, method):
    mock_set_visible = method("set_visible", None)
    vector_overlay.hide()
    mock_set_visible.assert_called_with(False)


@pytest.mark.parametrize("enabled", [False, True])
def test_vector_overlay_getters(vector_overlay, image, mocker, enabled):
    values = {
        "isEnabled": enabled,
        "angularSource": 1,
        "intensitySource": 0,
        "pixelAveraging": 4,
        "isFractionalIntensity": enabled,
        "isThresholdEnabled": enabled,
        "threshold": 0.5,
        "thresholdOption": Pol.PLINEAR.value,
        "isDebiasing": enabled,
        "qError": 0.1,
        "uError": 0.2,
        "lengthMin": 0,
        "lengthMax": 20,
        "rotationOffset": 15,
        "thickness": 1,
        "isColormapEnabled": False,
        "color": {"r": 0, "g": 0, "b": 0, "a": 0.5},
        "colormapBias": 0,
        "colormapContrast": 1,
        "isVisible": True,
    }
    mocker.patch.object(vector_overlay, "get_value", side_effect=values.__getitem__)
    image_get_value = mocker.patch.object(image, "get_value", return_value={"min": None, "max": 3.0})
    assert vector_overlay.applied is enabled
    assert vector_overlay.angular_source is VOS(1)
    assert vector_overlay.intensity_source is VOS(0)
    assert vector_overlay.pixel_averaging == 4
    assert vector_overlay.fractional_intensity is enabled
    assert vector_overlay.threshold == (0.5 if enabled else None)
    assert vector_overlay.threshold_option is Pol.PLINEAR
    assert vector_overlay.debiasing == ((0.1, 0.2) if enabled else None)
    assert vector_overlay.intensity_range == (Auto.AUTO, 3.0)
    image_get_value.assert_called_with(
        "vectorOverlayConfig", return_path={"min": "intensityMin", "max": "intensityMax"}
    )
    assert vector_overlay.length_range == (0, 20)
    assert vector_overlay.rotation_offset == 15
    assert vector_overlay.thickness == 1
    assert vector_overlay.color == "#00000080"
    assert vector_overlay.colormap is None
    assert (vector_overlay.bias, vector_overlay.contrast) == (0, 1)
    assert vector_overlay.visible is True

    values.update({"isColormapEnabled": True, "colormap": "viridis"})
    assert vector_overlay.color is None
    assert vector_overlay.colormap is CM.VIRIDIS
