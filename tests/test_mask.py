import math

import pytest

from carta.constants import Polarization
from carta.image import Mask
from carta.util import CartaValidationFailed


@pytest.fixture
def call_action(image, mocker):
    return mocker.patch.object(image.session, "call_action", return_value=[])


@pytest.mark.parametrize(
    "args, kwargs, polarization, settings",
    [
        ((0.01,), {}, None, {"min": 0.01, "max": None, "hides": "outside"}),
        ((), {"max": 0}, None, {"min": None, "max": 0, "hides": "outside"}),
        ((1, 2), {"hide": "inside"}, None, {"min": 1, "max": 2, "hides": "inside"}),
        ((3,), {"polarization": Polarization.PLINEAR}, 14, {"min": 3, "max": None, "hides": "outside"}),
    ],
)
def test_set_mask(image, call_action, args, kwargs, polarization, settings):
    image.set_mask(*args, **kwargs)
    call_action.assert_called_once_with(
        "scripting.setMask", image.image_id, polarization, settings, response_expected=True
    )


def test_a_mask_needs_a_valid_range(image, call_action):
    with pytest.raises(CartaValidationFailed, match="clear_mask"):
        image.set_mask()
    for args, kwargs in [(("1 Jy",), {}), ((math.nan,), {}), ((math.inf,), {}), ((1,), {"hide": "all"})]:
        with pytest.raises(CartaValidationFailed):
            image.set_mask(*args, **kwargs)
    call_action.assert_not_called()


def test_clear_mask(image, call_action):
    image.clear_mask()
    image.clear_mask(Polarization.Q)
    assert [call.args[2:] for call in call_action.call_args_list] == [(None, None), (Polarization.Q, None)]


def test_masks(image, mocker):
    values = {
        "chosen.pixels.masks": [
            {"stokes": 0, "min": 0.5, "isInsideHidden": False},
            {"stokes": 14, "max": 3, "isInsideHidden": True},
        ],
        "polarizations": [1, 2, 14],
        "stokesNumbers": [0, 1, 14],
    }
    mocker.patch.object(image, "get_value", side_effect=values.get)
    linear = Mask(None, 3, "inside", Polarization.PLINEAR)
    assert image.masks == (Mask(0.5, None, "outside", Polarization.I), linear)

    shown = mocker.patch.object(type(image), "polarization", new_callable=mocker.PropertyMock)
    shown.return_value = Polarization.PLINEAR
    assert image.mask == linear
    shown.return_value = Polarization.Q
    assert image.mask is None

    # An image without a polarization axis
    values.update(
        {"chosen.pixels.masks": [{"stokes": 0, "min": 0.5, "max": 1, "isInsideHidden": False}], "polarizations": []}
    )
    shown.return_value = None
    assert image.mask == Mask(0.5, 1, "outside", None)
    values["chosen.pixels.masks"] = []
    assert (image.mask, image.masks) == (None, ())
