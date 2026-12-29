"""Live tests of the widgets and of running JavaScript."""

import time

import pytest

from carta.util import CartaActionFailed, CartaJobFailed, CartaValidationFailed

pytestmark = pytest.mark.live


def test_widgets_open_and_close(session):
    before = session.widgets()
    assert "image-view" in [w.type for w in before]
    widget = session.show_widget("spectral-line-query")
    assert widget in session.widgets()
    assert session.show_widget("spectral-line-query") == widget
    second = session.show_widget("spectral-line-query", new=True)
    assert second != widget
    widget.close()
    second.close()
    assert session.widgets() == before
    with pytest.raises(CartaActionFailed, match="is open"):
        widget.close()


def test_show_and_close_a_docked_widget(session):
    docked = [w for w in session.widgets() if w.place == "docked" and w.type != "image-view"]
    widget = docked[-1]
    assert session.show_widget(widget.type).type == widget.type
    widget.close()
    assert widget not in session.widgets()
    new = session.show_widget(widget.type, new=True)
    assert new.type == widget.type and new.place == "docked"
    new.close()


COVERED = """
const box = selector => document.querySelector(selector)?.getBoundingClientRect();
const covers = (widget, other) => !!other && widget.left < other.right - 1 && widget.right > other.left + 1 && widget.top < other.bottom - 1 && widget.bottom > other.top + 1;
const others = [box(".image-view-div"), box("[data-testid=script-connection-button]")];
return [...document.querySelectorAll(".floating-widget")].map(e => e.getBoundingClientRect()).some(widget => others.some(other => covers(widget, other)));
"""


@pytest.mark.parametrize("widget_type", ["spectral-profiler", "histogram", "catalog-overlay", "stats", "region-list"])
def test_new_widgets_leave_the_image_and_the_stop_button_free(session, widget_type):
    widgets = [session.show_widget(widget_type, new=True) for _ in range(3)]
    time.sleep(0.3)
    assert not session._browser.driver.execute_script(COVERED), [w.place for w in widgets]
    for widget in widgets:
        widget.close()


def test_move_a_widget(session):
    def is_covered():
        time.sleep(0.2)
        return session._browser.driver.execute_script(COVERED)

    before = session.widgets()
    widget = session.show_widget("histogram", new=True)
    assert widget.place == "docked" and not is_covered()
    moved = widget.move((100, 80), (500, 300))
    assert (moved.type, moved.place) == ("histogram", "floating") and is_covered()
    # A widget which floats already moves too.
    moved = moved.move((300, 200), (600, 400))
    time.sleep(0.2)
    box = "const r = document.querySelector('.floating-widget').getBoundingClientRect(); return [r.x, r.y, r.width, r.height];"
    x, y, width, height = session._browser.driver.execute_script(box)
    assert (x, y, width) == (300, 200, 600) and height == pytest.approx(400, abs=30)
    docked = moved.dock()
    assert docked.place == "docked" and not is_covered() and docked.widget_id in {a.id for a in session.added()}
    docked.close()
    floating = session.show_widget("histogram", new=True, floating=True)
    assert floating.place == "floating"
    floating.close()
    assert session.widgets() == before


def test_widgets_which_cannot_open_or_close(session):
    with pytest.raises(CartaValidationFailed, match="spatial-profiler"):
        session.show_widget("clock")
    [image_view] = [w for w in session.widgets() if w.type == "image-view"]
    with pytest.raises(CartaActionFailed, match="cannot be closed"):
        image_view.close()


@pytest.fixture
def snippets(session):
    session.call_action("preferenceStore.setPreference", "codeSnippetsEnabled", True)
    yield
    session.call_action("preferenceStore.setPreference", "codeSnippetsEnabled", False)


def test_execute_js_is_off_by_default(session):
    with pytest.raises(CartaActionFailed, match="preferences"):
        session.execute_js("return 1;")


def test_execute_js(session, snippets):
    image = session.open_image("cube.fits")
    assert session.execute_js("return app.activeFrame.frameInfo.fileId;") == image.image_id
    assert session.execute_js("await app.delay?.(1); return {list: [1, NaN]};") == {"list": [1, None]}
    with pytest.raises(CartaValidationFailed, match="SyntaxError"):
        session.execute_js("return (")
    with pytest.raises(CartaJobFailed, match="RangeError: no") as e:
        session.execute_js("throw new RangeError('no');")
    assert e.value.reason == "code_failed"
    with pytest.raises(CartaJobFailed) as e:
        session.execute_js("return app.activeFrame;")
    assert e.value.reason == "invalid_result"
