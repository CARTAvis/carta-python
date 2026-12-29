import base64
import datetime
import json
import warnings

import pytest

from carta.jobs import ScriptingJob
from carta.util import CartaBadResponse, CartaJobFailed, CartaTimeout, CartaValidationFailed
from carta.workspace import WorkspaceInfo, WorkspaceIssue, WorkspaceLoadResult

# FIXTURES


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


ISSUE = {
    "kind": "image",
    "subject": "moment.fits",
    "message": "The image moment.fits is not saved to a file.",
    "hint": "Save the image first.",
    "outcome": None,
    "reason": None,
}

LOADED = {
    "name": "figure",
    "issues": [{**ISSUE, "hint": None, "outcome": "skipped", "reason": "missing"}],
    "newerVersion": None,
}


def done(result):
    return {"id": 9, "status": "done", "progress": 1, "error": None, "reason": None, "result": result}


# LIST, SAVE AND DELETE


def test_list_workspaces(session, call_action):
    call_action.return_value = [{"name": "figure", "date": 1764900000}]
    [info] = session.list_workspaces()
    call_action.assert_called_once_with("scripting.listWorkspaces", response_expected=True)
    assert info == WorkspaceInfo("figure", datetime.datetime.fromtimestamp(1764900000, tz=datetime.timezone.utc))


@pytest.mark.parametrize("result", [None, [{"name": "x"}], [{"name": "x", "date": "today"}]])
def test_list_workspaces_that_cannot_be_read(session, call_action, result):
    call_action.return_value = result
    with pytest.raises(CartaBadResponse):
        session.list_workspaces()


def test_list_workspaces_with_a_date_out_of_range(session, call_action, mocker):
    # On Windows, fromtimestamp raises OSError for a time out of its range.
    mocker.patch("carta.workspace.datetime").datetime.fromtimestamp.side_effect = OSError("out of range")
    call_action.return_value = [{"name": "figure", "date": 1764900000}]
    with pytest.raises(CartaBadResponse):
        session.list_workspaces()


def test_save_workspace(session, call_action):
    call_action.return_value = {"name": "figure", "issues": [ISSUE]}
    [issue] = session.save_workspace(" figure ")
    assert call_action.call_args.args == ("scripting.saveWorkspace", " figure ", {"canOverwrite": False})
    assert call_action.call_args.kwargs["timeout"] == session.DRAW_TIMEOUT + session.default_timeout
    assert isinstance(issue, WorkspaceIssue)
    assert (issue.kind, issue.subject, issue.hint, issue.outcome) == (
        "image",
        "moment.fits",
        "Save the image first.",
        None,
    )
    assert str(issue) == "The image moment.fits is not saved to a file."


@pytest.mark.parametrize("name", ["", "  ", "a/b", 3])
def test_workspace_names_are_checked(session, call_action, name):
    for method in (session.save_workspace, session.delete_workspace, session.load_workspace):
        with pytest.raises(CartaValidationFailed):
            method(name)
    call_action.assert_not_called()


def test_save_workspace_that_cannot_be_read(session, call_action):
    call_action.return_value = {"name": "figure"}
    with pytest.raises(CartaBadResponse, match="saved workspace"):
        session.save_workspace("figure")


def test_share_workspace(session, call_action):
    call_action.return_value = {"name": "figure", "url": "https://carta.example/?key=abc"}
    assert session.share_workspace("figure") == "https://carta.example/?key=abc"
    call_action.assert_called_once_with("scripting.shareWorkspace", "figure", response_expected=True)
    call_action.return_value = {}
    with pytest.raises(CartaBadResponse):
        session.share_workspace("figure")


def test_delete_workspace(session, call_action):
    session.delete_workspace("figure")
    call_action.assert_called_once_with("scripting.deleteWorkspace", "figure")


# EXPORT AND IMPORT


def test_export_workspace(session, call_action, tmp_path):
    workspace = {"workspaceVersion": 1, "files": []}
    call_action.return_value = {"workspace": workspace, "issues": []}
    path = tmp_path / "figure.json"
    assert session.export_workspace(path, thumbnail=True) == workspace
    assert call_action.call_args.args == ("scripting.exportWorkspace", {"thumbnail": True})
    assert json.loads(path.read_text()) == workspace


def test_export_workspace_sends_a_boolean(session, call_action):
    np = pytest.importorskip("numpy")
    call_action.return_value = {"workspace": {}, "issues": []}
    session.export_workspace(thumbnail=np.True_)
    assert type(call_action.call_args.args[1]["thumbnail"]) is bool


def test_export_workspace_warns_about_left_out_items(session, call_action):
    call_action.return_value = {"workspace": {}, "issues": [ISSUE]}
    with pytest.warns(UserWarning, match="leaves out some items: The image moment.fits"):
        session.export_workspace()
    assert call_action.call_args.args == ("scripting.exportWorkspace", {"thumbnail": False})


def test_export_workspace_writes_the_file_before_it_warns(session, call_action, tmp_path):
    workspace = {"workspaceVersion": 1, "files": []}
    call_action.return_value = {"workspace": workspace, "issues": [ISSUE]}
    path = tmp_path / "figure.json"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="leaves out some items"):
            session.export_workspace(path)
    assert json.loads(path.read_text()) == workspace


def test_export_workspace_checks_the_directory_first(session, call_action, tmp_path):
    with pytest.raises(CartaValidationFailed, match="does not exist"):
        session.export_workspace(tmp_path / "missing" / "figure.json")
    call_action.assert_not_called()


def test_load_workspace(session, call_action, no_sleep):
    call_action.side_effect = [{"id": 9, "status": "running"}, done(LOADED), None]
    result = session.load_workspace("figure")
    assert call_action.call_args_list[0].args == ("scripting.startLoadWorkspace", "figure", {})
    assert call_action.call_args_list[1].args == ("scripting.getJob", 9)
    assert call_action.call_args_list[2].args == ("scripting.deleteJob", 9)
    assert isinstance(result, WorkspaceLoadResult)
    assert result.name == "figure" and result.newer_version is None
    assert [issue.outcome for issue in result.issues] == ["skipped"]


def test_load_workspace_without_waiting(session, call_action):
    call_action.return_value = {"id": 9, "status": "running"}
    job = session.load_workspace("figure", check_window_size=True, wait=False)
    assert call_action.call_args.args == ("scripting.startLoadWorkspace", "figure", {"checkWindowSize": True})
    assert isinstance(job, ScriptingJob)


def test_load_workspace_replaced_by_another_load(session, call_action, no_sleep):
    failed = {
        "id": 9,
        "status": "failed",
        "progress": 0.5,
        "error": "another workspace load started",
        "reason": "workspace_loaded",
        "result": None,
    }
    call_action.side_effect = [{"id": 9, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed) as e:
        session.load_workspace("figure")
    assert e.value.reason == "workspace_loaded"
    assert call_action.call_args_list[-1].args == ("scripting.deleteJob", 9)


@pytest.mark.parametrize("from_file", [False, True])
def test_import_workspace(session, call_action, tmp_path, from_file):
    workspace = {"workspaceVersion": 1, "files": []}
    path = tmp_path / "figure.json"
    path.write_text(json.dumps(workspace))
    call_action.return_value = {"id": 9, "status": "running"}
    session.import_workspace(path if from_file else workspace, wait=False)
    assert call_action.call_args.args == ("scripting.startImportWorkspace", workspace, {})


def test_import_workspace_from_a_missing_file(session, call_action, tmp_path):
    with pytest.raises(FileNotFoundError):
        session.import_workspace(tmp_path / "missing.json")
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "text, message", [("{not json", "is not a JSON file"), ("", "is not a JSON file"), ("[1, 2]", "not a JSON object")]
)
def test_import_workspace_from_a_file_which_is_not_a_workspace(session, call_action, tmp_path, text, message):
    path = tmp_path / "figure.json"
    path.write_text(text)
    with pytest.raises(CartaValidationFailed, match=message):
        session.import_workspace(path)
    call_action.assert_not_called()


def test_import_workspace_invalid(session, call_action):
    with pytest.raises(CartaValidationFailed):
        session.import_workspace(["not", "a", "workspace"])
    call_action.assert_not_called()


def test_load_result_that_cannot_be_read():
    with pytest.raises(CartaBadResponse, match="cannot be read"):
        WorkspaceLoadResult._from_frontend({"name": "figure", "issues": None})


# SCREENSHOT

PNG = b"\x89PNG\r\n\x1a\nfake"


def shot(pending=()):
    return {"dataUrl": "data:image/png;base64," + base64.b64encode(PNG).decode(), "pending": list(pending)}


def test_screenshot(session, call_action, tmp_path):
    call_action.return_value = shot()
    path = tmp_path / "view.png"
    assert session.screenshot(path) == PNG
    assert path.read_bytes() == PNG
    assert call_action.call_args.args == (
        "scripting.screenshot",
        {"wholeApp": False, "maxWidth": 1024, "format": "png", "keepOverlays": False, "timeoutMs": 60000},
    )
    assert call_action.call_args.kwargs["timeout"] == session.DRAW_TIMEOUT + 2 * session.default_timeout


def test_screenshot_options(session, call_action):
    call_action.return_value = shot()
    session.screenshot(whole_window=True, max_width=0, format="jpeg", quality=0.8, keep_overlays=True)
    assert call_action.call_args.args[1] == {
        "wholeApp": True,
        "maxWidth": 0,
        "format": "jpeg",
        "keepOverlays": True,
        "timeoutMs": 60000,
        "quality": 0.8,
    }


def test_screenshot_sends_booleans(session, call_action):
    np = pytest.importorskip("numpy")
    call_action.return_value = shot()
    session.screenshot(whole_window=np.True_, keep_overlays=np.True_)
    options = call_action.call_args.args[1]
    assert options["wholeApp"] is True and options["keepOverlays"] is True


def test_screenshot_warns_when_not_everything_is_drawn(session, call_action):
    call_action.return_value = shot(["tiles"])
    with pytest.warns(UserWarning, match="still waiting for: tiles") as record:
        assert session.screenshot() == PNG
    assert record[0].filename == __file__


def test_screenshot_strict(session, call_action, tmp_path):
    call_action.return_value = shot(["contours"])
    with pytest.raises(CartaTimeout):
        session.screenshot(tmp_path / "view.png", strict=True)
    assert not (tmp_path / "view.png").exists()


def test_screenshot_writes_the_file_before_it_warns(session, call_action, tmp_path):
    call_action.return_value = shot(["tiles"])
    path = tmp_path / "view.png"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="still waiting for: tiles"):
            session.screenshot(path)
    assert path.read_bytes() == PNG


@pytest.mark.parametrize("kwargs", [{"format": "gif"}, {"quality": 2}, {"max_width": -1}, {"whole_window": "yes"}])
def test_screenshot_invalid(session, call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        session.screenshot(**kwargs)
    call_action.assert_not_called()


@pytest.mark.parametrize("result", [None, {"dataUrl": "nothing"}, {"pending": []}])
def test_screenshot_that_cannot_be_read(session, call_action, result):
    call_action.return_value = result
    with pytest.raises(CartaBadResponse, match="screenshot"):
        session.screenshot()
