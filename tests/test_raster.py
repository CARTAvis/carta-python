import pytest

from carta.raster import ALPHA_RANGES, Raster, SessionRaster
from carta.constants import ClipRule, Colormap as CM, Scaling as SC, Auto, PaletteColor as PC
from carta.region import Region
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
            mocker.call("setNumColors", 0),
        ]
    )


def test_set_colormap_with_steps(raster, call_action):
    raster.set_colormap(CM.GRAY, num_colors=8)
    call_action.assert_called_with("setNumColors", 8)
    for num_colors in (1, 65, 2.5):
        with pytest.raises(CartaValidationFailed):
            raster.set_colormap(CM.GRAY, num_colors=num_colors)


@pytest.mark.parametrize(
    "args,kwargs,settings",
    [
        ((SC.LOG, 5, 0.5), {}, {"scaling": SC.LOG, "alpha": 5, "gamma": 0.5}),
        ((), {"scaling": SC.LINEAR}, {"scaling": SC.LINEAR}),
        ((), {"alpha": 0.05}, {"alpha": 0.05}),
        # CARTA refuses the values which are not in the range of the scaling.
        ((), {"scaling": SC.LINEAR, "gamma": 20}, {"scaling": SC.LINEAR, "gamma": 20}),
    ],
)
def test_set_scaling(raster, session_call_action, args, kwargs, settings):
    raster.set_scaling(*args, **kwargs)
    session_call_action.assert_called_once_with("scripting.setRasterScaling", raster.image.image_id, settings)


@pytest.mark.parametrize("kwargs", [{}, {"alpha": "5"}, {"gamma": float("nan")}, {"alpha": True}])
def test_set_scaling_invalid(raster, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        raster.set_scaling(**kwargs)
    session_call_action.assert_not_called()


def test_set_scaling_documents_every_range():
    doc = Raster.set_scaling.__doc__
    for scaling, (low, high) in ALPHA_RANGES.items():
        assert f"``{scaling.name}`` ({format(low, 'f').rstrip('0').rstrip('.')} to {high})" in doc
    assert "``0.01``" in doc and "``10``" in doc


@pytest.mark.parametrize("scaling", [SC.EXP, SC.CUSTOM])
def test_set_scaling_rejects_unsupported_scaling(raster, session_call_action, scaling):
    with pytest.raises(CartaValidationFailed):
        raster.set_scaling(scaling)
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        ([], {"min": 10, "max": 1000}, [("setCustomScale", 10, 1000)]),
    ],
)
def test_set_clip_valid(mocker, raster, call_action, args, kwargs, expected_calls):
    raster.set_clip(*args, **kwargs)
    call_action.assert_has_calls([mocker.call(*call) for call in expected_calls])


@pytest.mark.parametrize(
    "kwargs,settings",
    [
        ({"rule": ClipRule.AUTO}, {"rule": ClipRule.AUTO}),
        ({"rank": 98}, {"percentile": 98}),
        ({"rank": 99, "min": 10, "max": 1000}, {"percentile": 99}),
        ({"rank": 99.9, "region": 5}, {"percentile": 99.9, "regionId": 5}),
        ({"rule": ClipRule.ZSCALE, "region": 5}, {"rule": ClipRule.ZSCALE, "regionId": 5}),
    ],
)
def test_set_clip_from_the_pixels(raster, session_call_action, kwargs, settings):
    if "region" in kwargs:
        kwargs = {**kwargs, "region": Region(raster.image.regions, kwargs["region"])}
    raster.set_clip(**kwargs)
    session_call_action.assert_called_once_with("scripting.setClip", raster.image.image_id, settings)


def test_set_clip_region_without_a_rank_or_a_rule(raster):
    region = Region(raster.image.regions, 5)
    for kwargs in ({}, {"min": 0, "max": 1}):
        with pytest.raises(CartaValidationFailed, match="rank or a rule"):
            raster.set_clip(region=region, **kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rank": -1},
        {"rank": 101},
        {"rule": "other"},
        {"rule": ClipRule.AUTO, "rank": 99},
        {"rule": ClipRule.AUTO, "min": 0, "max": 1},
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
    session_get_value.assert_called_with("preferenceStore.isPixelGridVisible")
    assert visible


@pytest.mark.parametrize("state", [True, False])
def test_set_pixel_grid_visible(session_raster, session_call_action, state):
    session_raster.set_pixel_grid_visible(state)
    session_call_action.assert_called_with(
        "scripting.setPreference", "pixelGridVisible", state, {"isSessionOnly": False}
    )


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


@pytest.mark.parametrize("stored, color", [(PC.BLUE, PC.BLUE), ("#0a1b2c", "#0a1b2c")])
def test_pixel_grid_color(session_raster, session_call_action, stored, color):
    # The GUI's color picker can store a hex triplet in the preference.
    session_call_action.return_value = {"pixelGridColor": {"value": stored, "isSessionOnly": False, "scope": "session"}}
    assert session_raster.pixel_grid_color == color
    session_call_action.assert_called_with("scripting.getPreferences", ["pixelGridColor"], response_expected=True)


def test_set_pixel_grid_color(session_raster, session_call_action):
    session_raster.set_pixel_grid_color(PC.BLUE)
    session_call_action.assert_called_with(
        "scripting.setPreference", "pixelGridColor", PC.BLUE, {"isSessionOnly": False}
    )


@pytest.mark.parametrize(
    "args,kwargs,expected_calls",
    [
        (
            [True, PC.BLUE],
            {},
            [
                ("scripting.setPreference", "pixelGridVisible", True, {"isSessionOnly": False}),
                ("scripting.setPreference", "pixelGridColor", PC.BLUE, {"isSessionOnly": False}),
            ],
        ),
        ([], {"visible": True}, [("scripting.setPreference", "pixelGridVisible", True, {"isSessionOnly": False})]),
        ([], {"color": PC.BLUE}, [("scripting.setPreference", "pixelGridColor", PC.BLUE, {"isSessionOnly": False})]),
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


def test_raster_getters(raster, mocker):
    values = {
        "colorMap": "viridis",
        "isInverted": True,
        "numColors": 0,
        "scaling": 1,
        "alpha": 1000,
        "gamma": 1.5,
        "scaleMinVal": -0.1,
        "scaleMaxVal": 2.5,
        "selectedPercentileVal": 99.5,
        "clipRule": None,
        "clipRegionId": None,
        "bias": 0.2,
        "contrast": 1.3,
        "isVisible": False,
    }
    get_value = mocker.patch.object(raster, "get_value", side_effect=values.__getitem__)
    assert raster.colormap is CM.VIRIDIS
    assert raster.colormap_inverted is True
    assert raster.num_colors is None
    values["numColors"] = 5
    assert (raster.num_colors, Raster._state(values)["num_colors"]) == (5, 5)
    values["colorMap"] = "custom"
    assert raster.colormap is None
    assert raster.scaling is SC.LOG
    assert (raster.alpha, raster.gamma) == (1000, 1.5)
    assert raster.clip == (-0.1, 2.5)
    assert raster.clip_rank == 99.5
    assert (raster.bias, raster.contrast, raster.visible) == (0.2, 1.3, False)
    values["selectedPercentileVal"] = -1
    assert raster.clip_rank is None
    assert raster.clip_rule is None
    values.update(selectedPercentileVal=99.5, clipRule="zscale")
    assert (raster.clip_rank, raster.clip_rule) == (None, ClipRule.ZSCALE)
    assert Raster._state(values)["clip_rule"] is ClipRule.ZSCALE
    assert Raster._state(values)["clip_rank"] is None
    assert get_value.call_count == 20
