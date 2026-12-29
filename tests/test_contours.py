import pytest

from carta.jobs import ScriptingJob
from carta.util import CartaValidationFailed

from carta.contours import Contours
from carta.constants import Colormap as CM, SmoothingMode as SM, ContourDashMode as CDM

# FIXTURES


@pytest.fixture
def contours(image):
    return Contours(image)


@pytest.fixture
def call_action(contours, mock_call_action):
    return mock_call_action(contours)


@pytest.fixture
def method(contours, mock_method):
    return mock_method(contours)


@pytest.fixture
def image_call_action(image, mock_call_action):
    return mock_call_action(image)


# The parameters which plot gives to apply by default
APPLIED = {"wait": True, "timeout": None}


# TESTS
@pytest.mark.parametrize(
    "args,kwargs,expected_args",
    [
        ([[1, 2, 3], SM.GAUSSIAN_BLUR, 4], {}, [[1, 2, 3], SM.GAUSSIAN_BLUR, 4]),
        ([], {"levels": [1, 2, 3]}, [[1, 2, 3], "M(smoothingMode)", "M(smoothingFactor)"]),
        ([], {"smoothing_mode": SM.GAUSSIAN_BLUR}, ["M(levels)", SM.GAUSSIAN_BLUR, "M(smoothingFactor)"]),
        ([], {"smoothing_factor": 4}, ["M(levels)", "M(smoothingMode)", 4]),
    ],
)
def test_configure(contours, call_action, method, args, kwargs, expected_args):
    method("macro", lambda _, v: f"M({v})")
    contours.configure(*args, **kwargs)
    if expected_args is None:
        call_action.assert_not_called()
    else:
        call_action.assert_called_with("setContourConfiguration", *expected_args)


def test_configure_sends_a_set_of_levels_as_a_sorted_list(contours, call_action):
    contours.configure({3, 1, 2}, SM.GAUSSIAN_BLUR, 4)
    call_action.assert_called_with("setContourConfiguration", [1, 2, 3], SM.GAUSSIAN_BLUR, 4)


@pytest.mark.parametrize("levels", ["1 2 3", {1: 2}])
def test_configure_refuses_levels_which_are_not_a_collection_of_numbers(contours, call_action, levels):
    with pytest.raises(CartaValidationFailed):
        contours.configure(levels, SM.GAUSSIAN_BLUR, 4)
    call_action.assert_not_called()


@pytest.mark.parametrize("factor", [1, 33])
def test_configure_accepts_the_smoothing_factors_of_the_gui(contours, call_action, factor):
    contours.configure([1], SM.GAUSSIAN_BLUR, factor)
    call_action.assert_called_with("setContourConfiguration", [1], SM.GAUSSIAN_BLUR, factor)


@pytest.mark.parametrize("factor", [0, 34, 2.5, -1])
def test_configure_refuses_smoothing_factors_outside_the_range_of_the_gui(contours, call_action, factor):
    with pytest.raises(CartaValidationFailed):
        contours.configure([1], SM.GAUSSIAN_BLUR, factor)
    call_action.assert_not_called()


@pytest.mark.parametrize("thickness", [0, 0.4, 10.5, -1])
def test_set_thickness_refuses_values_outside_the_range_of_the_gui(contours, call_action, thickness):
    with pytest.raises(CartaValidationFailed):
        contours.set_thickness(thickness)
    call_action.assert_not_called()


def test_set_dash_mode(mocker, contours, call_action):
    contours.set_dash_mode(CDM.DASHED)
    call_action.assert_called_with("setDashMode", CDM.DASHED)


def test_set_thickness(mocker, contours, call_action):
    contours.set_thickness(2)
    call_action.assert_called_with("setThickness", 2)


def test_set_color(mocker, contours, call_action):
    contours.set_color("blue")
    call_action.assert_has_calls(
        [
            mocker.call("setColor", "blue"),
            mocker.call("setColormapEnabled", False),
        ]
    )


def test_set_colormap(mocker, contours, call_action):
    contours.set_colormap(CM.VIRIDIS)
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
def test_set_bias_and_contrast(mocker, contours, call_action, args, kwargs, expected_calls):
    contours.set_bias_and_contrast(*args, **kwargs)
    call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize("kwargs", [{"bias": -1.5}, {"bias": 1.5}, {"contrast": -0.5}, {"contrast": 3.5}])
def test_set_bias_and_contrast_invalid(contours, call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        contours.set_bias_and_contrast(**kwargs)
    call_action.assert_not_called()


@pytest.fixture
def session_call_action(contours, mocker):
    """Answers like a frontend whose job is done."""
    state = {
        "id": 3,
        "status": "done",
        "progress": 1,
        "error": None,
        "notes": [],
        "result": {"fileId": 0, "channel": 0, "levels": [{"level": 1.5, "vertices": 20, "error": None}]},
    }
    return mocker.patch.object(contours.session, "call_action", return_value=state)


def test_apply_waits_for_the_drawing(mocker, contours, session_call_action):
    assert contours.apply() == {1.5: 20}
    assert session_call_action.call_args_list[:2] == [
        mocker.call("scripting.startContours", contours.image.image_id, {}, response_expected=True),
        mocker.call("scripting.getJob", 3, response_expected=True),
    ]


def test_apply_without_waiting(contours, session_call_action):
    job = contours.apply(wait=False)
    assert isinstance(job, ScriptingJob) and job.job_id == 3
    session_call_action.assert_called_once()


def test_plot_gives_the_wait_parameters_to_apply(mocker, contours, call_action):
    apply = mocker.patch.object(contours, "apply")
    assert contours.plot(color="red", wait=False, timeout=5) is apply.return_value
    apply.assert_called_once_with(wait=False, timeout=5)


def test_clear(contours, image_call_action):
    contours.clear()
    image_call_action.assert_called_with("clearContours", True)


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        (
            [[1, 2, 3], SM.GAUSSIAN_BLUR, 4, CDM.DASHED, 2, "blue", CM.VIRIDIS, 0.5, 1.5],
            {},
            [
                ("configure", [1, 2, 3], SM.GAUSSIAN_BLUR, 4),
                ("set_dash_mode", CDM.DASHED),
                ("set_thickness", 2),
                ("set_color", "blue"),
                ("set_colormap", CM.VIRIDIS),
                ("set_bias_and_contrast", 0.5, 1.5),
                ("apply", APPLIED),
            ],
        ),
        ([], {"smoothing_mode": SM.GAUSSIAN_BLUR}, [("configure", None, SM.GAUSSIAN_BLUR, None), ("apply", APPLIED)]),
        ([], {"dash_mode": CDM.DASHED}, [("set_dash_mode", CDM.DASHED), ("apply", APPLIED)]),
        ([], {"thickness": 2}, [("set_thickness", 2), ("apply", APPLIED)]),
        ([], {"color": "blue"}, [("set_color", "blue"), ("apply", APPLIED)]),
        ([], {"colormap": CM.VIRIDIS}, [("set_colormap", CM.VIRIDIS), ("apply", APPLIED)]),
        ([], {"bias": 0.5}, [("set_bias_and_contrast", 0.5, None), ("apply", APPLIED)]),
    ],
)
def test_plot(contours, method, args, kwargs, expected_calls):
    mocks = {}
    for method_name in (
        "configure",
        "set_dash_mode",
        "set_thickness",
        "set_color",
        "set_colormap",
        "set_bias_and_contrast",
        "apply",
    ):
        mocks[method_name] = method(method_name, None)

    contours.plot(*args, **kwargs)

    for method_name, *expected_args in expected_calls:
        if expected_args == [APPLIED]:
            mocks[method_name].assert_called_with(**APPLIED)
        else:
            mocks[method_name].assert_called_with(*expected_args)


@pytest.mark.parametrize("state", [True, False])
def test_set_visible(contours, call_action, state):
    contours.set_visible(state)
    call_action.assert_called_with("setVisible", state)


def test_show(contours, method):
    mock_set_visible = method("set_visible", None)
    contours.show()
    mock_set_visible.assert_called_with(True)


def test_hide(contours, method):
    mock_set_visible = method("set_visible", None)
    contours.hide()
    mock_set_visible.assert_called_with(False)


@pytest.mark.parametrize("colormap_enabled", [False, True])
def test_contour_getters(contours, mocker, colormap_enabled):
    values = {
        "isEnabled": True,
        "levels": [1, 2, 3],
        "smoothingMode": 1,
        "smoothingFactor": 4,
        "dashMode": "Negative only",
        "thickness": 1.5,
        "isColormapEnabled": colormap_enabled,
        "color": {"r": 255, "g": 0, "b": 16, "a": 1},
        "colormap": "magma",
        "colormapBias": 0.1,
        "colormapContrast": 1.2,
        "isVisible": True,
    }
    mocker.patch.object(contours, "get_value", side_effect=values.__getitem__)
    assert contours.applied is True
    assert contours.levels == [1, 2, 3]
    assert contours.smoothing_mode is SM(1)
    assert contours.smoothing_factor == 4
    assert contours.dash_mode is CDM.NEGATIVE_ONLY
    assert contours.thickness == 1.5
    assert contours.color == (None if colormap_enabled else "#ff0010")
    assert contours.colormap == (CM.MAGMA if colormap_enabled else None)
    assert (contours.bias, contours.contrast, contours.visible) == (0.1, 1.2, True)
