import pytest

from carta.constants import Theme
from carta.preferences import Preference
from carta.util import CartaBadResponse, CartaValidationFailed
from carta.widgets import Layout


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


def test_read(session, call_action):
    call_action.return_value = {
        "astColor": {"value": "auto-red", "isSessionOnly": True, "scope": "session"},
        "codeSnippetsEnabled": {"value": False, "isSessionOnly": False, "scope": "none"},
    }
    assert session.preferences.all() == {
        "astColor": Preference("astColor", "auto-red", True, True, False),
        "codeSnippetsEnabled": Preference("codeSnippetsEnabled", False, False, False, True),
    }
    call_action.assert_called_once_with("scripting.getPreferences", response_expected=True)
    assert session.preferences.get("astColor") == "auto-red"
    call_action.assert_called_with("scripting.getPreferences", ["astColor"], response_expected=True)
    call_action.return_value = [1]
    with pytest.raises(CartaBadResponse):
        session.preferences.all()


def test_set_and_reset(session, call_action):
    session.preferences.set("regionLineWidth", 4)
    call_action.assert_called_with("scripting.setPreference", "regionLineWidth", 4, {"isSessionOnly": False})
    session.preferences.set("regionLineWidth", 4, session_only=True)
    call_action.assert_called_with("scripting.setPreference", "regionLineWidth", 4, {"isSessionOnly": True})
    session.preferences.reset(["regionLineWidth"], session_only=True)
    call_action.assert_called_with("scripting.resetPreferences", ["regionLineWidth"], {"isSessionOnly": True})


def test_theme(session, call_action):
    call_action.return_value = {"theme": {"value": "dark", "isSessionOnly": False, "scope": "user"}}
    assert session.theme is Theme.DARK
    session.set_theme("light")
    call_action.assert_called_with("scripting.setPreference", "theme", "light", {"isSessionOnly": False})
    with pytest.raises(CartaValidationFailed):
        session.set_theme("blue")


def test_layouts(session, call_action):
    call_action.return_value = {
        "current": "Mine",
        "layouts": [{"name": "Default", "isPreset": True}, {"name": "Mine", "isPreset": False}],
    }
    assert session.layouts() == [Layout("Default", True, False), Layout("Mine", False, True)]
    session.apply_layout("Default")
    call_action.assert_called_with("scripting.applyLayout", "Default")
    session.save_layout("Mine", overwrite=True)
    call_action.assert_called_with("scripting.saveLayout", "Mine", {"canOverwrite": True})
    session.delete_layout("Mine")
    call_action.assert_called_with("scripting.deleteLayout", "Mine")
