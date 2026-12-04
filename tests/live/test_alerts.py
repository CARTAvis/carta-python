"""Live tests of the alerts of the frontend, and of waiting until everything is drawn before an export."""

import warnings

import pytest

from carta.util import CartaActionFailed

pytestmark = pytest.mark.live


def test_a_failed_open_is_an_error_alert(session):
    session.alerts()  # read the earlier alerts
    with pytest.raises(CartaActionFailed):
        session.open_image("missing.fits")
    alerts = session.alerts()
    assert alerts, "opening a missing file made no alert"
    assert alerts[-1].level == "error"
    # The headless browser which the tests start does not show alert dialogs.
    assert alerts[-1].shown is False
    # The alerts since the previous call are returned.
    assert session.alerts() == []
    assert session.alerts(after_id=alerts[-1].alert_id - 1) == alerts[-1:]


def test_export_waits_until_everything_is_drawn(session, tmp_path):
    cube = session.open_image("cube.fits")
    cube.contours.configure(levels=[0.5, 1.0])
    cube.contours.apply()
    cube.set_channel(7)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = session.export_png(tmp_path / "out.png", strict=True)
    assert result.width > 0 and (tmp_path / "out.png").stat().st_size > 0


def test_alerts_hidden(session):
    # The headless browser of the tests keeps the dialogs off afterwards.
    with session.alerts_hidden():
        with pytest.raises(CartaActionFailed):
            session.open_image("missing.fits")
    [alert] = session.alerts()[-1:]
    assert alert.shown is False


def test_read_only(session):
    assert session.read_only is False
    assert session.describe()["read_only"] is False
