from datetime import datetime, timezone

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


def test_time_series_steps(session, action):
    steps = [{"fileId": 5, "timeIndex": 1, "mjdUtc": 61353.5}, {"fileId": 2, "timeIndex": None, "mjdUtc": 61354}]
    action.return_value = {"fileIds": [5, 2], "steps": steps}
    first, second = session.time_series_steps
    assert first == (Image(session, 5), 1, datetime(2026, 11, 9, 12, tzinfo=timezone.utc))
    assert (second.image, second.index, second.time.day) == (Image(session, 2), None, 10)
    action.return_value = {"fileIds": [], "steps": []}
    assert session.time_series_steps == ()
    for answer in (None, {"steps": [{}]}):
        action.return_value = answer
        with pytest.raises(CartaBadResponse, match="time series"):
            session.time_series_steps
