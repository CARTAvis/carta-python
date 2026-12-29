"""Live tests of the widgets and of running JavaScript."""

import pytest

from carta.util import CartaActionFailed, CartaJobFailed, CartaValidationFailed

pytestmark = pytest.mark.live


def test_widgets_open_and_close(session):
    before = session.widgets()
    assert "image-view" in [w.type for w in before]
    widget = session.show_widget("spectral-line-query")
    assert widget.place == "floating" and widget in session.widgets()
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
    assert new.type == widget.type and new.place == "floating"
    new.close()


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
