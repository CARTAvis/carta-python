import pytest

from carta.raster import Raster, SessionRaster
from carta.constants import Colormap as CM, Scaling as SC, Auto, PaletteColor as PC
from carta.util import CartaValidationFailed

# FIXTURES


@pytest.fixture
def raster(image):
    """Return a vector overlay object which uses the image fixture."""
    return Raster(image)


@pytest.fixture
def call_action(raster, mock_call_action):
    return mock_call_action(raster)


@pytest.fixture
def method(raster, mock_method):
    return mock_method(raster)


@pytest.fixture
def session_raster(session):
    return SessionRaster(session)


@pytest.fixture
def session_raster_method(session_raster, mock_method):
    return mock_method(session_raster)


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def session_get_value(session, mock_get_value):
    return mock_get_value(session)


# TESTS


@pytest.mark.parametrize("colormap", [CM.VIRIDIS])
@pytest.mark.parametrize("invert", [True, False])
def test_set_colormap(mocker, raster, call_action, colormap, invert):
    raster.set_colormap(colormap, invert)
    call_action.assert_has_calls(
        [
            mocker.call("setColorMap", colormap),
            mocker.call("setInverted", invert),
        ]
    )


@pytest.fixture
def current_scaling(mocker):
    """Mock the current scaling type."""

    def func(scaling):
        return mocker.patch.object(Raster, "scaling", new_callable=mocker.PropertyMock, return_value=scaling)

    return func


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        (
            (SC.LOG, 5, 0.5),
            {},
            [
                ("setScaling", SC.LOG),
                ("setAlpha", 5),
                ("setGamma", 0.5),
            ],
        ),
        ([], {"scaling": SC.LINEAR}, [("setScaling", SC.LINEAR)]),
        ([], {"alpha": 5}, [("setAlpha", 5)]),
        ([], {"gamma": 0.05}, [("setGamma", 0.05)]),
        ([], {"gamma": 10}, [("setGamma", 10)]),
        ([], {"scaling": SC.POWER, "alpha": 0.01}, [("setScaling", SC.POWER), ("setAlpha", 0.01)]),
        ([], {"scaling": SC.ASINH, "alpha": 0.000001}, [("setScaling", SC.ASINH), ("setAlpha", 0.000001)]),
        ([], {"scaling": SC.SINH, "alpha": 3}, [("setScaling", SC.SINH), ("setAlpha", 3)]),
    ],
)
def test_set_scaling_valid(mocker, raster, call_action, current_scaling, args, kwargs, expected_calls):
    current_scaling(SC.LOG)
    raster.set_scaling(*args, **kwargs)
    assert call_action.call_args_list == [mocker.call(*call) for call in expected_calls]


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"alpha": 0}, "lower bound 1e-06"),
        ({"gamma": 0}, "lower bound 0.01"),
        ({"gamma": 20}, "upper bound 10"),
        ({"alpha": 2000000}, "upper bound 1000000"),
        ({"alpha": 0.05}, "LOG scaling type must be between 0.1 and 1e\\+06, not 0.05"),
        ({"scaling": SC.SINH, "alpha": 5}, "SINH scaling type must be between 0.05 and 3, not 5"),
        ({"scaling": SC.ASINH, "alpha": 3.5}, "ASINH scaling type must be between"),
        ({"scaling": SC.LINEAR, "alpha": 5}, "LINEAR scaling type does not use an alpha value"),
        ({"scaling": SC.GAMMA, "alpha": 1}, "GAMMA scaling type does not use an alpha value"),
    ],
)
def test_set_scaling_invalid(raster, call_action, current_scaling, kwargs, error):
    current_scaling(SC.LOG)
    with pytest.raises(CartaValidationFailed, match=error):
        raster.set_scaling(**kwargs)
    call_action.assert_not_called()


def test_set_alpha_of_the_current_scaling(raster, call_action, current_scaling):
    current_scaling(SC.SQRT)
    with pytest.raises(CartaValidationFailed, match="SQRT scaling type does not use an alpha value"):
        raster.set_scaling(alpha=5)
    current_scaling(SC.POWER)
    raster.set_scaling(alpha=0.001)
    call_action.assert_called_once_with("setAlpha", 0.001)


@pytest.mark.parametrize("scaling", [SC.EXP, SC.CUSTOM])
def test_set_scaling_rejects_unsupported_scaling(raster, call_action, scaling):
    with pytest.raises(CartaValidationFailed):
        raster.set_scaling(scaling)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ((99, 10, 1000), {}, [("setPercentileRank", 99)]),
        ([], {"rank": 98}, [("setPercentileRank", 98), ("setPercentileRank", -1)]),
        ([], {"min": 10, "max": 1000}, [("setCustomScale", 10, 1000)]),
    ],
)
def test_set_clip_valid(mocker, raster, call_action, args, kwargs, expected_calls):
    raster.set_clip(*args, **kwargs)
    call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rank": -1},
        {"rank": 101},
    ],
)
def test_set_clip_invalid(raster, kwargs):
    with pytest.raises(CartaValidationFailed):
        raster.set_clip(**kwargs)


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([0.5, 0.5], {}, [("setBias", 0.5), ("setContrast", 0.5)]),
        ([], {"bias": Auto.AUTO, "contrast": Auto.AUTO}, [("resetBias",), ("resetContrast",)]),
    ],
)
def test_set_bias_and_contrast_valid(mocker, raster, call_action, args, kwargs, expected_calls):
    raster.set_bias_and_contrast(*args, **kwargs)
    call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bias": -5},
        {"contrast": -1},
        {"bias": 2},
        {"contrast": 5},
    ],
)
def test_set_bias_and_contrast_invalid(raster, kwargs):
    with pytest.raises(CartaValidationFailed):
        raster.set_bias_and_contrast(**kwargs)


@pytest.mark.parametrize("state", [True, False])
def test_set_visible(raster, call_action, state):
    raster.set_visible(state)
    call_action.assert_called_with("setVisible", state)


def test_show(raster, method):
    mock_set_visible = method("set_visible", None)
    raster.show()
    mock_set_visible.assert_called_with(True)


def test_hide(raster, method):
    mock_set_visible = method("set_visible", None)
    raster.hide()
    mock_set_visible.assert_called_with(False)


# GLOBAL RASTER SETTINGS


def test_pixel_grid_visible(session_raster, session_get_value):
    session_get_value.side_effect = [True]
    visible = session_raster.pixel_grid_visible
    session_get_value.assert_called_with("preferenceStore.pixelGridVisible", return_path=None)
    assert visible


@pytest.mark.parametrize("state", [True, False])
def test_set_pixel_grid_visible(session_raster, session_call_action, state):
    session_raster.set_pixel_grid_visible(state)
    session_call_action.assert_called_with("preferenceStore.setPreference", "pixelGridVisible", state)


def test_show_hide_pixel_grid(mocker, session_raster, session_raster_method):
    set_visible = session_raster_method("set_pixel_grid_visible", None)
    session_raster.show_pixel_grid()
    session_raster.hide_pixel_grid()
    set_visible.assert_has_calls(
        [
            mocker.call(True),
            mocker.call(False),
        ]
    )


def test_pixel_grid_color(session_raster, session_get_value):
    session_get_value.side_effect = [PC.BLUE]
    color = session_raster.pixel_grid_color
    session_get_value.assert_called_with("preferenceStore.pixelGridColor", return_path=None)
    assert color is PC.BLUE


def test_pixel_grid_color_which_is_not_in_the_palette(session_raster, session_get_value):
    # The GUI's color picker can store a hex triplet in the preference.
    session_get_value.side_effect = ["#0a1b2c"]
    assert session_raster.pixel_grid_color == "#0a1b2c"


def test_set_pixel_grid_color(session_raster, session_call_action):
    session_raster.set_pixel_grid_color(PC.BLUE)
    session_call_action.assert_called_with("preferenceStore.setPreference", "pixelGridColor", PC.BLUE)


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        (
            [True, PC.BLUE],
            {},
            [
                ("preferenceStore.setPreference", "pixelGridVisible", True),
                ("preferenceStore.setPreference", "pixelGridColor", PC.BLUE),
            ],
        ),
        ([], {"visible": True}, [("preferenceStore.setPreference", "pixelGridVisible", True)]),
        ([], {"color": PC.BLUE}, [("preferenceStore.setPreference", "pixelGridColor", PC.BLUE)]),
    ],
)
def test_set_pixel_grid(mocker, session_raster, session_call_action, args, kwargs, expected_calls):
    session_raster.set_pixel_grid(*args, **kwargs)
    session_call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize("kwargs", [{"min": 10}, {"max": 1000}])
def test_set_clip_with_only_one_bound_raises(raster, call_action, kwargs):
    with pytest.raises(CartaValidationFailed, match="needs both min and max"):
        raster.set_clip(**kwargs)
    call_action.assert_not_called()


def test_set_clip_with_rank_ignores_a_single_bound(mocker, raster, call_action):
    raster.set_clip(rank=99, min=10)
    call_action.assert_has_calls([mocker.call("setPercentileRank", 99)])


def test_raster_getters(raster, mocker):
    values = {
        "colorMap": "viridis",
        "isInverted": True,
        "scaling": 1,
        "alpha": 1000,
        "gamma": 1.5,
        "scaleMinVal": -0.1,
        "scaleMaxVal": 2.5,
        "selectedPercentileVal": 99.5,
        "bias": 0.2,
        "contrast": 1.3,
        "isVisible": False,
    }
    get_value = mocker.patch.object(raster, "get_value", side_effect=values.__getitem__)
    assert raster.colormap is CM.VIRIDIS
    assert raster.colormap_inverted is True
    values["colorMap"] = "custom"
    assert raster.colormap is None
    assert raster.scaling is SC.LOG
    assert (raster.alpha, raster.gamma) == (1000, 1.5)
    assert raster.clip == (-0.1, 2.5)
    assert raster.clip_rank == 99.5
    assert (raster.bias, raster.contrast, raster.visible) == (0.2, 1.3, False)
    values["selectedPercentileVal"] = -1
    assert raster.clip_rank is None
    assert get_value.call_count == 13
