import pytest

from carta.image import Image
from carta.util import CartaBadResponse, CartaValidationFailed


@pytest.fixture
def action(session, mock_call_action):
    return mock_call_action(session)


def test_set_time_series(session, action):
    session.set_time_series([Image(session, 3), Image(session, 1)])
    action.assert_called_once_with("scripting.setTimeSeries", [3, 1], response_expected=True)
    session.set_time_series([])
    action.assert_called_with("scripting.setTimeSeries", [], response_expected=True)


@pytest.mark.parametrize("images", [None, [3], "image.fits"])
def test_set_time_series_of_something_else(session, action, images):
    with pytest.raises(CartaValidationFailed):
        session.set_time_series(images)
    action.assert_not_called()


def test_set_time_series_of_another_session(session, action, mocker):
    with pytest.raises(CartaValidationFailed, match="belong to this session"):
        session.set_time_series([Image(mocker.Mock(), 1)])
    action.assert_not_called()


def test_time_series(session, action):
    action.return_value = {"fileIds": [2, 5], "steps": []}
    assert session.time_series == [Image(session, 2), Image(session, 5)]
    action.assert_called_once_with("scripting.getTimeSeries", response_expected=True)
    action.return_value = None
    with pytest.raises(CartaBadResponse, match="time series"):
        session.time_series
