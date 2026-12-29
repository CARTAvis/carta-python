"""Live tests of the preferences, the theme and the layouts."""

import pytest

from carta.constants import Theme
from carta.util import CartaActionFailed, CartaValidationFailed

pytestmark = pytest.mark.live

LAYOUT = "carta python live test"


@pytest.fixture
def preferences(session):
    before = session.preferences.all()
    yield session.preferences
    for name, preference in session.preferences.all().items():
        if preference.session_only:
            session.preferences.reset([name], session_only=True)
    for name, preference in session.preferences.all().items():
        if preference.value != before[name].value:
            session.preferences.set(name, before[name].value)


def test_a_preference_for_this_session_only(session, preferences):
    image = session.open_image("image.fits")
    stored = preferences.get("regionLineWidth")
    preferences.set("regionLineWidth", stored + 1.5, session_only=True)
    assert preferences.all()["regionLineWidth"].session_only
    assert image.regions.add_rectangle((20, 20), (10, 10)).line_width == stored + 1.5
    preferences.reset(["regionLineWidth"], session_only=True)
    assert preferences.get("regionLineWidth") == stored
    assert image.regions.add_rectangle((20, 20), (10, 10)).line_width == stored


def test_a_preference_for_the_user_stays_after_a_reload(session, preferences):
    preferences.set("regionDashLength", 7)
    preferences.set("autoWCSMatching", 3)
    preferences.set("autoWCSMatching", 1)
    assert not preferences.all()["regionDashLength"].session_only
    assert (preferences.get("regionDashLength"), preferences.get("autoWCSMatching")) == (7, 1)
    stored = session.call_action("apiService.getPreferences", response_expected=True)
    assert (stored["regionDashLength"], stored["autoWCSMatching"]) == (7, 1)
    preferences.reset(["regionDashLength"])
    assert preferences.get("regionDashLength") == 0


def test_the_theme(session, preferences):
    for theme in (Theme.DARK, Theme.LIGHT):
        session.set_theme(theme)
        assert session.theme is theme
        assert session.get_value("isDarkTheme") is (theme is Theme.DARK)


def test_the_form_of_shown_numbers(session, preferences):
    names = ("numberNotation", "numberDigits", "extraCoordinateDigits")
    # A stored preference of the user who runs the test comes back afterwards.
    for name in names:
        assert not preferences.all()[name].allows_session_only
    for value in (("scientific", 4, 2), ("decimal", 12, 4), ("automatic", 0, 0)):
        for name, new in zip(names, value):
            preferences.set(name, new)
        assert tuple(preferences.get(name) for name in names) == value
        stored = session.call_action("apiService.getPreferences", response_expected=True)
        assert tuple(stored[name] for name in names) == value


@pytest.mark.parametrize(
    "name, value, parameter",
    [
        ("regionLineWidth", 11, "value"),
        ("theme", "blue", "value"),
        ("nope", 1, "name"),
        ("layout", "nope", "value"),
        ("numberDigits", 1, "value"),
        ("numberNotation", "nope", "value"),
        ("extraCoordinateDigits", 5, "value"),
    ],
)
def test_what_a_preference_cannot_be(preferences, name, value, parameter):
    with pytest.raises(CartaValidationFailed) as e:
        preferences.set(name, value)
    assert e.value.parameter == parameter


def test_a_permission_of_the_user(session, preferences):
    protected = [name for name, preference in preferences.all().items() if preference.protected]
    assert "codeSnippetsEnabled" in protected
    for name in protected:
        for session_only in (False, True):
            with pytest.raises(CartaActionFailed, match="Only the user") as e:
                preferences.set(name, preferences.get(name), session_only=session_only)
            assert e.value.reason == "preference_protected"
        with pytest.raises(CartaActionFailed, match="Only the user"):
            preferences.reset([name])


@pytest.fixture
def layouts(session):
    yield
    session.apply_layout("Default")


def current(session):
    return [layout.name for layout in session.layouts() if layout.current]


def test_layouts(session, layouts):
    name = LAYOUT
    session.apply_layout("Cube View")
    assert current(session) == ["Cube View"]
    types = [w.type for w in session.widgets()]
    try:
        session.save_layout(name)
        with pytest.raises(CartaValidationFailed, match="already a layout"):
            session.save_layout(name)
        session.save_layout(name, overwrite=True)
        session.apply_layout("Default")
        assert [w.type for w in session.widgets()] != types
        session.apply_layout(name)
        assert [w.type for w in session.widgets()] == types
        assert not session.layouts()[-1].preset
    finally:
        session.delete_layout(name)
    assert name not in [layout.name for layout in session.layouts()]
    for call in (session.apply_layout, session.delete_layout):
        with pytest.raises(CartaValidationFailed) as e:
            call(name)
        assert e.value.parameter == "name"
    with pytest.raises(CartaValidationFailed):
        session.delete_layout("Default")
