import pytest

from carta.channel_map import ChannelMapLabels
from carta.constants import FontFamily as FF, FontStyle as FS, PaletteColor as PC
from carta.image import Image
from carta.util import CartaActionFailed, CartaValidationFailed

# FIXTURES


@pytest.fixture
def channel_map(session):
    return session.channel_map


@pytest.fixture
def get_value(session, mock_get_value):
    return mock_get_value(session)


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def image_property(mock_property):
    return mock_property("carta.image.Image")


@pytest.fixture
def displayed(mocker):
    """Make the channel map show an image with the given ID, or no image."""

    def func(image_id):
        image = None if image_id is None else Image(None, image_id)
        return mocker.patch("carta.channel_map.ChannelMap.image", new_callable=mocker.PropertyMock, return_value=image)

    return func


# ENABLING


def test_repr(channel_map):
    assert repr(channel_map) == "ChannelMap(session_id=0)"


def test_enabled(channel_map, get_value):
    get_value.return_value = True
    assert channel_map.enabled is True
    get_value.assert_called_with("channelMapStore.isChannelMapEnabled", return_path=None)


@pytest.mark.parametrize(
    "method,args,state",
    [("set_enabled", [True], True), ("set_enabled", [False], False), ("enable", [], True), ("disable", [], False)],
)
def test_set_enabled(channel_map, call_action, method, args, state):
    getattr(channel_map, method)(*args)
    call_action.assert_called_with("channelMapStore.setChannelMapEnabled", state)


def test_set_enabled_refuses_a_non_boolean(channel_map, call_action):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_enabled("yes")
    call_action.assert_not_called()


# CHANNELS


def test_image(channel_map, get_value):
    get_value.return_value = 3
    image = channel_map.image
    assert isinstance(image, Image) and image.image_id == 3
    get_value.assert_called_with("channelMapStore.displayedFrame", return_path="frameInfo.fileId")


def test_image_without_images(channel_map, get_value):
    get_value.side_effect = CartaActionFailed(
        "failed", frontend_message="Cannot read response path from a non-object response (null)."
    )
    assert channel_map.image is None


def test_start_channel_and_channels(channel_map, get_value):
    get_value.side_effect = [4, [4, 5, 6, 7]]
    assert channel_map.start_channel == 4
    assert channel_map.channels == (4, 5, 6, 7)
    get_value.assert_called_with("channelMapStore.channelArray", return_path=None)


def test_set_start_channel(channel_map, call_action, displayed, image_property):
    displayed(0)
    image_property("depth", 20)
    assert channel_map.set_start_channel(19) == 19
    call_action.assert_called_with("channelMapStore.setStartChannel", 19)
    channel = channel_map.set_start_channel(3.0)
    assert channel == 3 and isinstance(channel, int)


@pytest.mark.parametrize("kwargs", [{"velocity": "5 km/s"}, {"frequency": "230.5 GHz"}])
def test_set_start_channel_by_velocity_or_frequency(channel_map, call_action, displayed, mocker, kwargs):
    displayed(0)
    find_channel = mocker.patch.object(Image, "find_channel", return_value=6)
    assert channel_map.set_start_channel(**kwargs) == 6
    find_channel.assert_called_with(velocity=kwargs.get("velocity"), frequency=kwargs.get("frequency"))
    call_action.assert_called_with("channelMapStore.setStartChannel", 6)


@pytest.mark.parametrize(
    "args,kwargs,error",
    [
        ([], {}, "not none"),
        ([2], {"velocity": "5 km/s"}, "not channel and velocity"),
        ([], {"velocity": "5 km/s", "frequency": "230 GHz"}, "not velocity and frequency"),
        ([-1], {}, "-1"),
        ([1.5], {}, "1.5"),
    ],
)
def test_set_start_channel_refuses(channel_map, call_action, displayed, args, kwargs, error):
    displayed(0)
    with pytest.raises(CartaValidationFailed, match=error):
        channel_map.set_start_channel(*args, **kwargs)
    call_action.assert_not_called()


def test_set_start_channel_outside_the_image(channel_map, call_action, displayed, image_property):
    displayed(0)
    image_property("depth", 20)
    with pytest.raises(CartaValidationFailed, match="channels 0 to 19"):
        channel_map.set_start_channel(20)
    call_action.assert_not_called()


def test_set_start_channel_without_an_image(channel_map, call_action, displayed):
    displayed(None)
    with pytest.raises(CartaValidationFailed, match="no image is open"):
        channel_map.set_start_channel(0)
    call_action.assert_not_called()


def test_channel_step(channel_map, get_value):
    get_value.return_value = 3
    assert channel_map.channel_step == 3
    get_value.assert_called_with("channelMapStore.channelStep", return_path=None)


def test_set_channel_step(channel_map, get_value, call_action):
    get_value.return_value = 20
    channel_map.set_channel_step(20)
    get_value.assert_called_with("channelMapStore.maxChannelStep", return_path=None)
    call_action.assert_called_with("channelMapStore.setChannelStep", 20)
    channel_map.set_channel_step(2.0)
    assert call_action.call_args.args == ("channelMapStore.setChannelStep", 2)
    assert isinstance(call_action.call_args.args[1], int)


@pytest.mark.parametrize("step", [0, -1, 1.5, "2"])
def test_set_channel_step_refuses_an_invalid_step(channel_map, get_value, call_action, step):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_channel_step(step)
    call_action.assert_not_called()


def test_set_channel_step_refuses_a_step_larger_than_the_image(channel_map, get_value, call_action, mocker):
    mocker.patch.object(type(channel_map), "image", new_callable=mocker.PropertyMock, return_value=object())
    get_value.return_value = 20
    with pytest.raises(CartaValidationFailed, match="largest step for this image is 20"):
        channel_map.set_channel_step(21)
    call_action.assert_not_called()


def test_set_channel_step_without_an_image(channel_map, get_value, call_action, mocker):
    mocker.patch.object(type(channel_map), "image", new_callable=mocker.PropertyMock, return_value=None)
    get_value.return_value = 1
    with pytest.raises(CartaValidationFailed, match="No image is open, so the largest step is 1"):
        channel_map.set_channel_step(2)
    call_action.assert_not_called()


# GRID


def test_columns_and_rows(channel_map, get_value):
    get_value.side_effect = [3, 2]
    assert (channel_map.columns, channel_map.rows) == (3, 2)
    get_value.assert_any_call("channelMapStore.numColumns", return_path=None)
    get_value.assert_called_with("channelMapStore.numRows", return_path=None)


@pytest.mark.parametrize(
    "kwargs,calls",
    [
        ({"columns": 4, "rows": 3}, [("setNumColumns", 4), ("setNumRows", 3)]),
        ({"columns": 1}, [("setNumColumns", 1)]),
        ({"rows": 10}, [("setNumRows", 10)]),
    ],
)
def test_set_grid(channel_map, call_action, kwargs, calls):
    channel_map.set_grid(**kwargs)
    assert [c.args for c in call_action.call_args_list] == [(f"channelMapStore.{a}", v) for a, v in calls]


@pytest.mark.parametrize("kwargs", [{}, {"columns": 0}, {"rows": 11}, {"columns": 2.5}])
def test_set_grid_refuses(channel_map, call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_grid(**kwargs)
    call_action.assert_not_called()


# LABELS


def test_labels(channel_map, get_value):
    get_value.return_value = {
        "shouldShowChannelString": True,
        "shouldShowFrequencyString": False,
        "shouldShowVelocityString": True,
        "shouldShowFrequencyStringUnit": True,
        "shouldShowVelocityStringUnit": False,
    }
    assert channel_map.labels == ChannelMapLabels(True, False, True, True, False)
    assert get_value.call_args.args[0] == "channelMapStore"


def test_set_labels(channel_map, call_action):
    channel_map.set_labels(channel=True, velocity=True, velocity_unit=False)
    assert [c.args for c in call_action.call_args_list] == [
        ("channelMapStore.setShowChannelString", True),
        ("channelMapStore.setShowVelocityString", True),
        ("channelMapStore.setShowVelocityStringUnit", False),
    ]


def test_set_labels_needs_a_value(channel_map, call_action):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_labels()
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "font_id,font",
    [
        (0, (FF.SANS_SERIF, FS.NORMAL)),
        (9, (FF.ARIAL, FS.ITALIC)),
        (10, (FF.ARIAL, FS.BOLD)),
        (19, (FF.COURIER_NEW, FS.BOLD_ITALIC)),
    ],
)
def test_label_font(channel_map, get_value, font_id, font):
    get_value.return_value = font_id
    assert channel_map.label_font == font
    get_value.assert_called_with("channelMapStore.font", return_path=None)


@pytest.mark.parametrize(
    "kwargs,font_id",
    [
        ({"font_family": FF.ARIAL, "font_style": FS.BOLD}, 10),
        ({"font_family": FF.TIMES}, 6),
        ({"font_style": FS.ITALIC}, 1),
    ],
)
def test_set_label_font(channel_map, get_value, call_action, kwargs, font_id):
    get_value.return_value = 2  # Sans-serif bold
    channel_map.set_label_font(**kwargs)
    call_action.assert_called_with("channelMapStore.setFont", font_id)


def test_label_font_size(channel_map, get_value, call_action):
    get_value.return_value = 12
    assert channel_map.label_font_size == 12
    channel_map.set_label_font_size(20)
    call_action.assert_called_with("channelMapStore.setFontSize", 20)


@pytest.mark.parametrize("size", [6, 97])
def test_set_label_font_size_refuses(channel_map, call_action, size):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_label_font_size(size)
    call_action.assert_not_called()


@pytest.mark.parametrize("value,color", [("auto-light_gray", PC.LIGHT_GRAY), ("#ff0000", "#ff0000")])
def test_label_color(channel_map, get_value, value, color):
    get_value.return_value = value
    assert channel_map.label_color == color


@pytest.mark.parametrize("color", [PC.RED, "#00ff00", "white"])
def test_set_label_color(channel_map, call_action, color):
    channel_map.set_label_color(color)
    assert [c.args for c in call_action.call_args_list] == [
        ("channelMapStore.setColor", color),
        ("channelMapStore.setCustomColor", True),
    ]


def test_set_label_color_refuses(channel_map, call_action):
    with pytest.raises(CartaValidationFailed):
        channel_map.set_label_color("not a color")
    call_action.assert_not_called()


def test_custom_label_color(channel_map, get_value, call_action):
    get_value.return_value = False
    assert channel_map.custom_label_color is False
    channel_map.set_custom_label_color(True)
    call_action.assert_called_with("channelMapStore.setCustomColor", True)
