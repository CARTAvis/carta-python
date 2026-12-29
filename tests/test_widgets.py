import pytest

from carta.jobs import ScriptingJob
from carta.util import CartaBadResponse, CartaJobFailed, CartaValidationFailed
from carta.widgets import Widget

RAW = {"id": "histogram-0", "type": "histogram", "title": "Histogram", "place": "floating"}


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


def test_widgets(session, call_action):
    call_action.return_value = [RAW]
    [widget] = session.widgets()
    call_action.assert_called_once_with("scripting.listWidgets", response_expected=True)
    assert widget == Widget("histogram-0", "histogram", "Histogram", "floating", session)
    widget.close()
    call_action.assert_called_with("scripting.closeWidget", "histogram-0")


@pytest.mark.parametrize("raw", [None, [{"id": "log"}], [None]])
def test_widgets_which_cannot_be_read(session, call_action, raw):
    call_action.return_value = raw
    with pytest.raises(CartaBadResponse):
        session.widgets()


@pytest.mark.parametrize("new", [False, True])
def test_show_widget(session, call_action, new):
    call_action.return_value = RAW
    assert session.show_widget("histogram", new=new).widget_id == "histogram-0"
    call_action.assert_called_once_with(
        "scripting.showWidget", "histogram", {"isNew": new, "isFloating": False}, response_expected=True
    )


def test_execute_js(session, call_action):
    done = {"id": 4, "status": "done", "progress": 1, "error": None, "result": {"x": 1}}
    call_action.side_effect = [{"id": 4, "status": "running"}, done, None]
    assert session.execute_js("return {x: 1};") == {"x": 1}
    assert call_action.call_args_list[0].args == ("scripting.startCode", "return {x: 1};")
    assert call_action.call_args_list[-1].args == ("scripting.deleteJob", 4)


def test_execute_js_which_fails(session, call_action):
    failed = {
        "id": 4,
        "status": "failed",
        "error": "TypeError: x is undefined",
        "reason": "code_failed",
        "result": None,
    }
    call_action.side_effect = [{"id": 4, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed, match="x is undefined") as e:
        session.execute_js("x.y")
    assert e.value.reason == "code_failed"


def test_execute_js_without_waiting(session, call_action):
    call_action.return_value = {"id": 4, "status": "running"}
    assert isinstance(session.execute_js("return 1;", wait=False), ScriptingJob)
    with pytest.raises(CartaValidationFailed):
        session.execute_js(1)


def test_move_and_dock_a_widget(session, call_action):
    widget = Widget("histogram-0", "histogram", "Histogram", "docked", session)
    call_action.return_value = RAW
    assert widget.move((10, 20), (300, 200)).place == "floating"
    bounds = {"x": 10, "y": 20, "width": 300, "height": 200}
    call_action.assert_called_with("scripting.moveWidget", "histogram-0", bounds, response_expected=True)
    widget.move(size=(300, 200))
    assert call_action.call_args.args[2] == {"width": 300, "height": 200}
    widget.dock()
    call_action.assert_called_with("scripting.dockWidget", "histogram-0", response_expected=True)
    for bad in ((1,), (-1, 2), "ab"):
        with pytest.raises(CartaValidationFailed):
            widget.move(bad)
