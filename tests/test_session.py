import contextlib
from carta.backend import Backend
from carta.browser import Browser
from carta.token import BackendToken, ControllerToken
import gc
import inspect
import sys
import threading
import time
from unittest.mock import call
import logging

import pytest

from carta.image import Image
from carta.color_blending import ColorBlending
from carta.session import Session
from carta.util import (
    CartaStoppedByUser,
    CartaActionFailed,
    CartaBadID,
    CartaBadIndex,
    CartaBadRequest,
    CartaBadResponse,
    CartaBadSession,
    CartaMissingResponse,
    CartaRequestFailed,
    CartaUnsupportedVersion,
    CartaValidationFailed,
    Macro,
    Point as Pt,
)
from carta.constants import (
    ColormapSet,
    ComplexComponent as CC,
    GridMode,
    ImageType,
    PanelMode,
    Polarization as Pol,
    VersionMismatchAction,
)
from tests.helpers import with_numpy

# FIXTURES


@pytest.fixture
def get_value(session, mock_get_value):
    return mock_get_value(session)


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def headless(session, mocker):
    """Make the session look like one whose browser carta-python started."""
    session._browser = mocker.Mock()
    return session


@pytest.fixture
def method(session, mock_method):
    return mock_method(session)


# TESTS

# TODO fill in missing session tests


@pytest.mark.parametrize(
    "name,classname",
    [
        ("wcs", "SessionWCSOverlay"),
    ],
)
def test_subobjects(session, name, classname):
    assert isinstance(session, Session)
    assert getattr(session, name).__class__.__name__ == classname


def test_carta_version_property(session, get_value):
    get_value.return_value = "6.0.0"

    assert session.carta_version == "6.0.0"
    assert session.carta_version == "6.0.0"

    get_value.assert_called_once_with("frontendVersion")


def test_session_repr_includes_carta_version(session, get_value, mocker):
    session._protocol = mocker.Mock(frontend_url="http://localhost:3000")
    get_value.return_value = "6.0.0"

    assert repr(session) == "Session(session_id=0, uri='http://localhost:3000', carta_version='6.0.0')"


def test_session_repr_leaves_out_user_information_and_query(session, mocker):
    session._protocol = mocker.Mock(frontend_url="http://user:token-value-123@localhost:3000/?token=token-value-123")
    session._cache = {"carta_version": "6.0.0"}

    assert repr(session) == "Session(session_id=0, uri='http://localhost:3000/', carta_version='6.0.0')"


def test_session_repr_uses_cached_carta_version_without_lookup(session, mocker):
    session._protocol = mocker.Mock(frontend_url="http://localhost:3000")
    session._cache = {"carta_version": "6.0.0"}
    get_value = mocker.patch.object(session, "get_value")

    assert repr(session) == "Session(session_id=0, uri='http://localhost:3000', carta_version='6.0.0')"
    get_value.assert_not_called()


def test_session_repr_omits_carta_version_when_lookup_fails(session, mocker):
    session._protocol = mocker.Mock(frontend_url="http://localhost:3000")
    mocker.patch.object(
        session,
        "get_value",
        side_effect=CartaActionFailed("frontendVersion unavailable"),
    )

    assert repr(session) == "Session(session_id=0, uri='http://localhost:3000')"


def test_direct_session_construction_does_not_validate_session(mocker):
    validate_session = mocker.patch.object(Session, "_validate_session")

    session = Session(0, None)

    assert session.session_id == 0
    validate_session.assert_not_called()


@pytest.mark.parametrize("timeout", [0.1, 3])
def test_validate_session_fetches_frontend_version_with_timeout(session, call_action, timeout):
    call_action.return_value = "7.0.0-dev"

    assert session._validate_session(timeout=timeout) == "7.0.0-dev"

    call_action.assert_called_once_with(
        "fetchParameter",
        Macro("", "frontendVersion"),
        response_expected=True,
        timeout=timeout,
    )
    assert session.carta_version == "7.0.0-dev"


@pytest.mark.parametrize("timeout", [-1, 0])
def test_validate_session_rejects_nonpositive_timeout_before_action(session, call_action, timeout):
    with pytest.raises(CartaValidationFailed):
        session._validate_session(timeout=timeout)

    call_action.assert_not_called()


def test_validate_session_warns_for_unsupported_version_when_requested(session, call_action, caplog):
    call_action.return_value = "6.0.0"

    session._validate_session(timeout=3, version_mismatch_action=VersionMismatchAction.WARN)

    assert "older than the minimum" in caplog.text
    assert "complete functionality with carta-python 2.0.x" in caplog.text
    assert "\n\nSuggested actions:\n" in caplog.text
    assert "Upgrade CARTA to at least '7.0.0'." in caplog.text
    assert "version_mismatch_action=VersionMismatchAction.WARN" not in caplog.text


def test_validate_session_raises_for_unsatisfied_minimum_in_error_mode(session, call_action):
    call_action.return_value = "5.9.0"

    with pytest.raises(CartaUnsupportedVersion, match="older than the minimum"):
        session._validate_session(
            timeout=3,
            version_mismatch_action=VersionMismatchAction.ERROR,
        )


@pytest.mark.parametrize(
    "version_mismatch_action",
    [VersionMismatchAction.WARN, VersionMismatchAction.ERROR],
)
def test_validate_session_accepts_newer_frontend_major(session, call_action, caplog, version_mismatch_action):
    call_action.return_value = "7.0.0"

    assert (
        session._validate_session(
            timeout=3,
            version_mismatch_action=version_mismatch_action,
        )
        == "7.0.0"
    )

    assert not caplog.text


def test_validate_session_validates_action_before_fetching_version(session, call_action):
    with pytest.raises(CartaValidationFailed):
        session._validate_session(timeout=3, version_mismatch_action="invalid")

    call_action.assert_not_called()


def test_validate_session_reports_invalid_frontend_version_in_error_mode(session, call_action):
    call_action.return_value = "bad.version"

    with pytest.raises(CartaUnsupportedVersion, match="invalid CARTA version"):
        session._validate_session(timeout=2, version_mismatch_action=VersionMismatchAction.ERROR)


@pytest.mark.parametrize(
    "error",
    [
        CartaActionFailed("frontendVersion unavailable"),
        CartaMissingResponse("frontendVersion returned no response"),
    ],
)
def test_validate_session_reports_unavailable_frontend_version_in_error_mode(session, call_action, error):
    call_action.side_effect = error

    with pytest.raises(CartaUnsupportedVersion) as e:
        session._validate_session(timeout=2)

    message = str(e.value)
    assert "Could not retrieve `frontendVersion`" in message
    assert "earlier than '6.0.0'" in message
    assert "carta-python 2.0.x requires CARTA '7.0.0' or later" in message
    assert "\n\nSuggested actions:\n" in message
    assert "Upgrade CARTA to at least '7.0.0'." in message
    assert "CARTA is already '6.0.0' or newer" in message
    assert "version_mismatch_action=VersionMismatchAction.WARN" in message
    assert "Original error" not in message
    assert e.value.__cause__ is error


def test_validate_session_warns_when_frontend_version_is_unavailable(session, call_action, caplog):
    call_action.side_effect = CartaMissingResponse("frontendVersion returned no response")

    assert (
        session._validate_session(
            timeout=2,
            version_mismatch_action=VersionMismatchAction.WARN,
        )
        is None
    )

    assert "Could not retrieve `frontendVersion`" in caplog.text
    assert "\n\nSuggested actions:\n" in caplog.text
    assert "Original error" not in caplog.text
    assert "version_mismatch_action=VersionMismatchAction.WARN" not in caplog.text
    assert not hasattr(session, "_cache")


def test_validate_session_logs_why_frontend_version_is_unavailable(session, call_action, caplog):
    call_action.side_effect = CartaActionFailed("Missing action function: fetchParameter")

    with caplog.at_level(logging.DEBUG, logger="carta_scripting"):
        session._validate_session(version_mismatch_action=VersionMismatchAction.WARN)

    debug = [r.getMessage() for r in caplog.records if r.levelno == logging.DEBUG]
    assert debug == ["Fetching frontendVersion failed: CartaActionFailed: Missing action function: fetchParameter"]


def test_validate_session_wraps_connection_failure(session, call_action, mocker):
    session._protocol = mocker.Mock(frontend_url="http://localhost:3000")
    call_action.side_effect = CartaRequestFailed("session unavailable")

    with pytest.raises(CartaBadSession) as e:
        session._validate_session(timeout=2)

    message = str(e.value)
    assert "Could not validate CARTA session 0" in message
    assert "http://localhost:3000" in message
    assert "2" in message
    assert "CartaRequestFailed" in message
    assert "session unavailable" in message
    assert "Possible causes:" not in message


def test_validate_session_reports_status_from_chained_request_failure(session, call_action, mocker):
    session._protocol = mocker.Mock(frontend_url="http://localhost:3000")
    request_error = CartaRequestFailed(
        "request failed",
        status_code=404,
        backend_message="No session with this ID",
    )
    wrapped_error = CartaBadRequest("wrapped request failure")
    wrapped_error.__cause__ = request_error
    call_action.side_effect = wrapped_error

    with pytest.raises(CartaBadSession) as e:
        session._validate_session(timeout=2)

    message = str(e.value)
    assert "HTTP status 404" in message
    assert "Reason: No session with this ID" in message
    assert "Original error" not in message


def fail_action(session, mocker, error, version="7.0.0"):
    """Make the next action requests on ``session`` fail with ``error``."""
    if version is not None:
        session._cache = {"carta_version": version}
    session._protocol = mocker.Mock()
    session._protocol.request_scripting_action.side_effect = error
    return error


def test_call_action_adds_compatibility_suggestion_to_frontend_failure(session, mocker):
    original_error = fail_action(
        session,
        mocker,
        CartaActionFailed(
            "Error: Missing action function: newAction", frontend_message="Missing action function: newAction"
        ),
    )

    with pytest.raises(CartaActionFailed) as error:
        session.call_action("newAction")

    message = str(error.value)
    assert error.value is original_error
    assert "Missing action function: newAction" in message
    assert "\n\nCompatibility suggestions:\n" in message
    assert "verify that the frontend action, attribute, or response path exists" in message
    assert "upgrade carta-python to the latest available release" in message


def test_call_action_does_not_duplicate_compatibility_suggestions(session, mocker):
    original_error = fail_action(
        session,
        mocker,
        CartaActionFailed(
            "Error: Missing action function: newAction", frontend_message="Missing action function: newAction"
        ),
    )

    with pytest.raises(CartaActionFailed):
        session.call_action("newAction")
    first_message = str(original_error)

    with pytest.raises(CartaActionFailed):
        session.call_action("newAction")

    assert str(original_error) == first_message
    assert str(original_error).count("\n\nCompatibility suggestions:\n") == 1


def test_call_action_does_not_add_suggestions_to_ordinary_failure(session, mocker):
    fail_action(session, mocker, CartaActionFailed("Error: File not found", frontend_message="File not found"))

    with pytest.raises(CartaActionFailed) as error:
        session.call_action("openFile", "missing.fits")

    assert str(error.value) == "Error: File not found"


@pytest.mark.parametrize(
    "error, version",
    [
        (
            CartaActionFailed(
                "Error: Missing action function: newAction", frontend_message="Missing action function: newAction"
            ),
            None,
        ),
        (CartaRequestFailed("session is unavailable"), "7.0.0"),
    ],
)
def test_call_action_leaves_error_unchanged_without_suggestions(session, mocker, error, version):
    original_message = str(error)
    fail_action(session, mocker, error, version=version)

    with pytest.raises(type(error)) as raised:
        session.call_action("newAction")

    assert raised.value is error
    assert str(error) == original_message


@pytest.fixture
def protocol(mocker):
    """A Protocol mock returned by ``carta._launch.Protocol``."""
    protocol = mocker.Mock(frontend_url="http://localhost:3000")
    mocker.patch("carta._launch.Protocol", return_value=protocol)
    return protocol


@pytest.fixture
def make_backend(mocker):
    """Return a factory for a started Backend mock returned by ``carta._launch.Backend``."""

    def make_backend(**attributes):
        values = dict(frontend_url="http://localhost:3000", last_session_id=123, debug_no_auth=False, errors=[])
        values.update(attributes)
        backend = mocker.Mock(spec=Backend, **values)
        backend.start.return_value = True
        mocker.patch("carta._launch.Backend", return_value=backend)
        return backend

    return make_backend


def test_interact_checks_connection_by_default(mocker, protocol):
    validate_session = mocker.patch.object(Session, "_validate_session")

    session = Session.interact("http://localhost:3000?token=x", "123")

    assert session.session_id == 123
    assert session._protocol is protocol
    validate_session.assert_called_once_with(timeout=10, version_mismatch_action=VersionMismatchAction.ERROR)


@pytest.mark.parametrize(
    "options, expected",
    [
        ({"connection_check_timeout": 4}, {"timeout": 4, "version_mismatch_action": VersionMismatchAction.ERROR}),
        (
            {"version_mismatch_action": VersionMismatchAction.WARN},
            {"timeout": 10, "version_mismatch_action": VersionMismatchAction.WARN},
        ),
    ],
)
def test_interact_passes_connection_check_options(mocker, protocol, options, expected):
    validate_session = mocker.patch.object(Session, "_validate_session")

    Session.interact("http://localhost:3000?token=x", 123, **options)

    validate_session.assert_called_once_with(**expected)


def test_start_and_interact_passes_connection_check_options(mocker, make_backend, protocol):
    backend = make_backend()
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)
    validate_session = mocker.patch.object(Session, "_validate_session")

    result = Session.start_and_interact(connection_check_timeout=4, version_mismatch_action=VersionMismatchAction.WARN)

    protocol_class.assert_called_once_with("http://localhost:3000", None, debug_no_auth=False)
    validate_session.assert_called_once_with(timeout=4, version_mismatch_action=VersionMismatchAction.WARN)
    assert result.session_id == 123
    assert result._protocol is protocol
    assert result._backend is backend
    backend.stop.assert_not_called()


@pytest.mark.parametrize("error", [CartaBadSession("startup check failed"), KeyboardInterrupt()])
@pytest.mark.parametrize("stop_error", [None, RuntimeError("stop failed")])
def test_start_and_interact_stops_backend_when_connection_check_fails(
    mocker, make_backend, protocol, error, stop_error
):
    backend = make_backend()
    backend.stop.side_effect = stop_error
    mocker.patch.object(Session, "_validate_session", side_effect=error)

    with pytest.raises(type(error)):
        Session.start_and_interact()

    backend.stop.assert_called_once_with()


@pytest.mark.parametrize("error", [FileNotFoundError("carta"), KeyboardInterrupt()])
@pytest.mark.parametrize("stop_error", [None, RuntimeError("stop failed")])
def test_start_and_interact_stops_backend_when_backend_start_raises(make_backend, error, stop_error):
    backend = make_backend()
    backend.start.side_effect = error
    backend.stop.side_effect = stop_error

    with pytest.raises(type(error)):
        Session.start_and_interact()

    backend.stop.assert_called_once_with()


@pytest.mark.parametrize(
    "frontend_url, last_session_id, error, match",
    [
        (None, None, CartaBadSession, "Could not parse CARTA frontend URL"),
        ("http://localhost:3000", None, CartaBadSession, "Could not parse default CARTA session ID"),
    ],
)
def test_start_and_interact_preserves_parse_error_when_backend_stop_fails(
    make_backend, frontend_url, last_session_id, error, match
):
    backend = make_backend(frontend_url=frontend_url, last_session_id=last_session_id)
    backend.stop.side_effect = RuntimeError("stop failed")

    with pytest.raises(error, match=match):
        Session.start_and_interact()

    backend.stop.assert_called_once_with()


def test_start_and_interact_attaches_backend_only_after_validation(make_backend):
    backend = make_backend(debug_no_auth=True)

    class FailingSession(Session):
        def _validate_session(self, **kwargs):
            assert self._backend is None
            raise CartaBadSession("startup check failed")

    with pytest.raises(CartaBadSession, match="startup check failed"):
        FailingSession.start_and_interact()

    backend.stop.assert_called_once_with()


def test_create_passes_connection_check_options_to_launch(mocker):
    token = BackendToken("token")
    browser = mocker.Mock(spec=Browser)
    expected_session = mocker.Mock()
    create = mocker.patch("carta._launch.create", return_value=expected_session)

    result = Session.create(
        browser,
        "http://localhost:3000?token=x",
        token=token,
        timeout=7,
        debug_no_auth=True,
        connection_check_timeout=4,
        version_mismatch_action=VersionMismatchAction.WARN,
    )

    assert result is expected_session
    create.assert_called_once_with(
        Session,
        browser,
        "http://localhost:3000?token=x",
        token,
        None,
        7,
        True,
        4,
        VersionMismatchAction.WARN,
    )


def test_start_and_create_passes_connection_check_options_to_launch(mocker):
    token = BackendToken("token")
    browser = mocker.Mock(spec=Browser)
    expected_session = mocker.Mock()
    start_and_create = mocker.patch("carta._launch.start_and_create", return_value=expected_session)

    result = Session.start_and_create(
        browser,
        executable_path="carta-custom",
        remote_host="remote",
        params=("--verbosity", "5"),
        timeout=7,
        token=token,
        frontend_url_timeout=8,
        connection_check_timeout=4,
        version_mismatch_action=VersionMismatchAction.WARN,
    )

    assert result is expected_session
    start_and_create.assert_called_once_with(
        Session,
        browser,
        "carta-custom",
        "remote",
        ("--verbosity", "5"),
        7,
        token,
        8,
        4,
        VersionMismatchAction.WARN,
    )


# PATHS


@pytest.mark.parametrize(
    "path, expected_path",
    [
        ("foo", "/current/dir/foo"),
        ("/foo", "/foo"),
        ("..", "/current"),
        (".", "/current/dir"),
        ("foo/..", "/current/dir"),
        ("foo/../bar", "/current/dir/bar"),
        # Linux and macOS allow these names.
        ("a\\b.fits", "/current/dir/a\\b.fits"),
        ("C:a.fits", "/current/dir/C:a.fits"),
    ],
)
def test_resolve_file_path(session, method, path, expected_path):
    method("pwd", ["/current/dir"])
    assert session.resolve_file_path(path) == expected_path


@pytest.mark.parametrize(
    "directory, expected", [("current/dir/", "/current/dir"), ("/current/dir", "/current/dir"), ("", "/"), ("/", "/")]
)
def test_pwd(session, call_action, directory, expected):
    call_action.side_effect = [directory]
    pwd = session.pwd()
    # The list of the file browser is not used: it is empty while the file browser opens.
    call_action.assert_called_once_with(
        "backendService.getFileList", Macro("fileBrowserStore", "startingDirectory"), 2, return_path="directory"
    )
    assert pwd == expected


def test_ls(session, method, call_action):
    method("pwd", ["/current/dir"])
    call_action.side_effect = [
        {"files": [{"name": "foo.fits"}, {"name": "bar.fits"}], "subdirectories": [{"name": "baz"}]}
    ]
    ls = session.ls()
    call_action.assert_called_with("backendService.getFileList", "/current/dir", 2)
    assert ls == ["bar.fits", "baz/", "foo.fits"]


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/data/a.fits", "/data/a.fits"),
        ("C:\\data\\a.fits", "/C:/data/a.fits"),
        ("C:/data/a.fits", "/C:/data/a.fits"),
        ("/C:/data/a.fits", "/C:/data/a.fits"),
        ("d:\\data/sub\\..\\a.fits", "/d:/data/a.fits"),
        ("C:\\", "/C:"),
    ],
)
def test_an_absolute_path_does_not_need_the_current_directory(session, call_action, path, expected):
    assert session.resolve_file_path(path) == expected
    call_action.assert_not_called()


WINDOWS_PATHS = ["C:\\data\\a.fits", "C:/data/a.fits", "/C:/data/a.fits"]


@pytest.mark.parametrize("path", WINDOWS_PATHS)
def test_methods_with_a_path_accept_drives(session, call_action, path):
    image = Image(session, 1)

    for open_it, expected in [
        (lambda: session.open_image(path, append=True), ("/C:/data", "a.fits")),
        (lambda: session.open_complex_image(path, append=True), ("/C:/data", 'AMPLITUDE("a.fits")')),
        (lambda: session.open_lel_image("a", path, append=True), ("/C:/data/a.fits", "a")),
    ]:
        call_action.reset_mock()
        call_action.side_effect = [{"id": 7}, {"status": "done", "result": {"fileId": 5}}, None]
        open_it()
        settings = call_action.call_args_list[0].args[1]
        assert (settings["directory"], settings["file"]) == expected
    call_action.side_effect = None
    call_action.return_value = 1
    image.regions.export_to(path)
    settings = call_action.call_args.args[2]
    assert (settings["directory"], settings["filename"]) == ("/C:/data", "a.fits")

    call_action.reset_mock()
    call_action.return_value = {"id": "1", "status": "running"}
    image.save(path, wait=False)
    settings = call_action.call_args_list[0].args[2]
    assert (settings["directory"], settings["filename"]) == ("/C:/data", "a.fits")
    image.catalogs.load(path, wait=False)
    settings = call_action.call_args.args[2]
    assert (settings["directory"], settings["filename"]) == ("/C:/data", "a.fits")

    call_action.reset_mock()
    call_action.side_effect = [1, None]
    image.regions.import_from(path)
    assert [c.args[1:3] for c in call_action.call_args_list] == [("/C:/data", "a.fits")] * 2


@pytest.mark.parametrize("path", ["C:\\data\\", "C:\\data\\.."])
def test_a_path_with_a_drive_needs_a_file_name(session, call_action, path):
    for method in (Image(session, 1).save, Image(session, 1).catalogs.load):
        with pytest.raises(CartaValidationFailed, match="name"):
            method(path)
    call_action.assert_not_called()


def test_a_path_on_another_computer_is_refused(session, call_action):
    path = "\\\\server\\share\\a.fits"
    image = Image(session, 1)
    for method in (session.cd, session.ls, session.open_image, image.save, image.catalogs.load):
        with pytest.raises(CartaValidationFailed, match="drive letter"):
            method(path, **({"append": True} if method == session.open_image else {}))
    call_action.assert_not_called()


def test_cd(session, method, call_action):
    method("resolve_file_path", ["/resolved/file/path"])
    session.cd("original/path")
    assert [c.args[:2] for c in call_action.call_args_list] == [
        ("backendService.getFileList", "/resolved/file/path"),
        ("fileBrowserStore.setStartingDirectory", "/resolved/file/path"),
    ]


def test_cd_does_not_save_a_directory_which_does_not_exist(session, call_action):
    call_action.side_effect = CartaActionFailed("File list failed: Directory does not exist")
    with pytest.raises(CartaActionFailed):
        session.cd("/missing")
    call_action.assert_called_once()


@pytest.mark.parametrize("method_name", ["cd", "resolve_file_path"])
@pytest.mark.parametrize("path", [5, None, ["a"]])
def test_paths_which_are_not_strings_are_refused(session, call_action, method_name, path):
    with pytest.raises(CartaValidationFailed):
        getattr(session, method_name)(path)
    call_action.assert_not_called()


# VIEWS / IMAGES / COLOR-BLENDING HELPERS


def test_views_heterogeneous(session, get_value):
    get_value.return_value = [
        {"type": ImageType.FRAME, "id": 10},
        {"type": ImageType.COLOR_BLENDING, "id": 3},
        {"type": ImageType.FRAME, "id": 20},
    ]

    views = session.views()

    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary")
    assert len(views) == 3
    assert isinstance(views[0], Image) and views[0].image_id == 10
    assert isinstance(views[1], ColorBlending) and views[1].color_blending_id == 3
    assert isinstance(views[2], Image) and views[2].image_id == 20


def test_views_skips_unsupported_view_type(session, get_value, caplog, capsys):
    get_value.return_value = [
        {"type": ImageType.FRAME, "id": 10},
        {"type": ImageType.PV_PREVIEW, "id": 11},
        {"type": ImageType.FRAME, "id": 20},
    ]

    with caplog.at_level(logging.WARNING, logger="carta_scripting"):
        views = session.views()

    assert [view.image_id for view in views] == [10, 20]
    assert [record.getMessage() for record in caplog.records] == ["Skipping unsupported PV_PREVIEW view at index 1."]
    assert capsys.readouterr().out == ""


def test_image_list_is_deprecated_and_calls_images(session, mocker):
    images = mocker.patch.object(session, "images", return_value=["image"])

    with pytest.warns(DeprecationWarning) as warning:
        assert session.image_list() == ["image"]

    assert str(warning[0].message) == (
        "Session.image_list() is deprecated; use Session.images() for images, "
        "Session.views() for all views, or Session.color_blendings() for color blendings."
    )
    images.assert_called_once_with()


def test_image_by_id_is_deprecated_and_calls_view_by_id(session, mocker):
    view_by_id = mocker.patch.object(session, "view_by_id", return_value=Image(session, 12))

    with pytest.warns(
        DeprecationWarning,
        match=r"Session.image_by_id\(\) is deprecated; use Session.view_by_id\(image_id=image_id\) instead\.",
    ):
        image = session.image_by_id(12)

    assert image.image_id == 12
    view_by_id.assert_called_once_with(image_id=12)


@pytest.mark.parametrize("image_id", [-1, 1.5, "12"])
def test_image_by_id_rejects_invalid_ids(session, image_id):
    with pytest.warns(DeprecationWarning):
        with pytest.raises(CartaValidationFailed):
            session.image_by_id(image_id)


def test_views_empty(session, get_value):
    get_value.return_value = []
    assert session.views() == []
    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary")


def test_views_uses_one_summary_for_explicit_indices(session, get_value):
    get_value.return_value = [
        {"type": ImageType.FRAME, "id": 10},
        {"type": ImageType.COLOR_BLENDING, "id": 3},
        {"type": ImageType.FRAME, "id": 20},
    ]

    views = session.views(view_indices=[2, 0, 2])

    assert [(type(view), view.image_id if isinstance(view, Image) else view.color_blending_id) for view in views] == [
        (Image, 20),
        (Image, 10),
        (Image, 20),
    ]
    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary")


def test_views_explicit_indices_list_all_out_of_range(session, get_value):
    get_value.return_value = [
        {"type": ImageType.FRAME, "id": 10},
    ]

    with pytest.raises(CartaBadIndex) as exc_info:
        session.views(view_indices=[2, 0, 1])

    assert isinstance(exc_info.value, IndexError) and isinstance(exc_info.value, CartaBadID)

    assert str(exc_info.value) == "No views with indices [2, 1] are open."

    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary")


def test_views_explicit_indices_raise_for_unsupported_type(session, get_value):
    get_value.return_value = [{"type": ImageType.PV_PREVIEW, "id": -2}]

    with pytest.raises(NotImplementedError):
        session.views(view_indices=[0])

    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary")


@pytest.mark.parametrize("view_indices", [[-1], [1.5], ["1"]])
def test_views_rejects_invalid_indices(session, get_value, view_indices):
    with pytest.raises(CartaValidationFailed):
        session.views(view_indices=view_indices)

    get_value.assert_not_called()


def test_images_uses_projected_frame_names(session, get_value):
    get_value.return_value = [10, 20]

    images = session.images()

    assert [image.image_id for image in images] == [10, 20]
    get_value.assert_called_once_with("frameNames", return_path="value")


def test_images_uses_frame_names_for_explicit_ids(session, get_value):
    get_value.return_value = [10, 20]

    images = session.images(image_ids=[20, 10, 20])

    assert [image.image_id for image in images] == [20, 10, 20]
    get_value.assert_called_once_with("frameNames", return_path="value")


def test_images_accepts_a_set_of_ids(session, get_value):
    get_value.return_value = [10, 20]

    images = session.images(image_ids={20, 10})

    assert [image.image_id for image in images] == [10, 20]


def test_views_uses_a_set_of_indices_in_ascending_order(session, get_value):
    get_value.return_value = [{"type": ImageType.FRAME, "id": 10}, {"type": ImageType.FRAME, "id": 20}]

    views = session.views(view_indices=frozenset({1, 0}))

    assert [view.image_id for view in views] == [10, 20]


def test_color_blendings_uses_a_set_of_ids_in_ascending_order(session, call_action):
    call_action.return_value = [3, 7]

    color_blendings = session.color_blendings({7, 3})

    assert [color_blending.color_blending_id for color_blending in color_blendings] == [3, 7]


def test_open_hypercube_with_a_wrong_dictionary_does_not_advise_a_list(session, method):
    with pytest.raises(CartaValidationFailed) as e:
        session.open_hypercube({Pol.I: "a.fits"})
    assert "pass a list" not in str(e.value)


def test_open_images_refuses_a_single_path(session, method):
    mock_open_image = method("open_image", None)
    with pytest.raises(CartaValidationFailed, match=r"put a single value in a list, for example \['foo.fits'\]"):
        session.open_images("foo.fits")
    mock_open_image.assert_not_called()


def test_images_list_all_closed_explicit_ids(session, get_value):
    get_value.return_value = [10]

    with pytest.raises(CartaBadID) as exc_info:
        session.images(image_ids=[30, 10, 20])

    assert str(exc_info.value) == "No images with image_ids [30, 20] are open."

    get_value.assert_called_once_with("frameNames", return_path="value")


def test_color_blendings_uses_frontend_type_helper(session, call_action):
    call_action.return_value = [3, 7]

    color_blendings = session.color_blendings()

    assert [color_blending.color_blending_id for color_blending in color_blendings] == [3, 7]
    call_action.assert_called_once_with(
        "imageViewConfigStore.getImageIdsByType",
        ImageType.COLOR_BLENDING,
        response_expected=True,
    )


def test_color_blendings_uses_type_helper_for_explicit_ids(session, call_action):
    call_action.return_value = [3, 7]

    color_blendings = session.color_blendings([7, 3, 7])

    assert [color_blending.color_blending_id for color_blending in color_blendings] == [7, 3, 7]
    call_action.assert_called_once_with(
        "imageViewConfigStore.getImageIdsByType",
        ImageType.COLOR_BLENDING,
        response_expected=True,
    )


def test_color_blendings_type_helper_rejects_closed_explicit_ids(session, call_action):
    call_action.return_value = [3]

    with pytest.raises(CartaBadID) as exc_info:
        session.color_blendings([7, 3, 5])

    assert str(exc_info.value) == "No color blendings with color_blending_ids [7, 5] are open."

    call_action.assert_called_once_with(
        "imageViewConfigStore.getImageIdsByType",
        ImageType.COLOR_BLENDING,
        response_expected=True,
    )


def test_find_view_index_single_round_trip(session, call_action):
    call_action.side_effect = [2, 1]

    assert session._find_view_index(ImageType.FRAME, 3) == 2
    assert session._find_view_index(ImageType.COLOR_BLENDING, 7) == 1
    assert call_action.call_args_list == [
        call(
            "imageViewConfigStore.getImageListIndex",
            ImageType.FRAME,
            3,
            response_expected=True,
        ),
        call(
            "imageViewConfigStore.getImageListIndex",
            ImageType.COLOR_BLENDING,
            7,
            response_expected=True,
        ),
    ]


def test_find_view_index_raises_when_missing(session, call_action):
    call_action.return_value = -1
    with pytest.raises(CartaBadID):
        session._find_view_index(ImageType.FRAME, 99)


# session.view_by_id


def test_view_by_id_requires_exactly_one_keyword(session, get_value):
    # Zero keywords -> CartaValidationFailed with all three names listed.
    with pytest.raises(CartaValidationFailed) as e:
        session.view_by_id()
    for name in ("view_index", "image_id", "color_blending_id"):
        assert name in str(e.value)
    assert "got 0 with values {}" in str(e.value)
    # Multiple keywords -> CartaValidationFailed.
    with pytest.raises(CartaValidationFailed) as e:
        session.view_by_id(image_id=1, color_blending_id=2)
    assert "'image_id': 1" in str(e.value)
    assert "'color_blending_id': 2" in str(e.value)


def test_view_by_id_rejects_positional(session):
    with pytest.raises(TypeError):
        session.view_by_id(0)


@pytest.mark.parametrize(
    "keyword",
    [
        "view_index",
        "image_id",
        "color_blending_id",
    ],
)
@pytest.mark.parametrize("value", [-1, 1.5, "1"])
def test_view_by_id_rejects_invalid_identifier(session, get_value, keyword, value):
    with pytest.raises(CartaValidationFailed):
        session.view_by_id(**{keyword: value})

    get_value.assert_not_called()


@pytest.mark.parametrize(
    "entry,expected_type,expected_id",
    [
        ({"type": ImageType.FRAME, "id": 10}, Image, 10),
        (
            {"type": ImageType.COLOR_BLENDING, "id": 7},
            ColorBlending,
            7,
        ),
    ],
)
def test_view_by_id_by_view_index(session, get_value, entry, expected_type, expected_id):
    get_value.return_value = entry

    img = session.view_by_id(view_index=0)
    assert isinstance(img, expected_type)
    assert (img.image_id if expected_type is Image else img.color_blending_id) == expected_id
    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary[0]")


def test_view_by_id_by_view_index_out_of_range(session, get_value):
    get_value.side_effect = CartaBadResponse("undefined")

    with pytest.raises(CartaBadIndex):
        session.view_by_id(view_index=99)

    get_value.assert_called_once_with("imageViewConfigStore.imageListSummary[99]")


def test_view_by_id_by_view_index_raises_on_unsupported_type(session, get_value):
    get_value.return_value = {"type": ImageType.PV_PREVIEW, "id": -2}

    with pytest.raises(NotImplementedError):
        session.view_by_id(view_index=0)


def test_view_by_id_by_image_id(session, get_value):
    get_value.return_value = 20

    img = session.view_by_id(image_id=20)
    assert isinstance(img, Image)
    assert img.image_id == 20
    get_value.assert_called_once_with(
        "frameMap[20]",
        return_path="frameInfo.fileId",
    )


def test_view_by_id_by_image_id_no_cross_type_fallback(session, get_value):
    get_value.side_effect = CartaBadResponse("undefined")

    with pytest.raises(CartaBadID):
        session.view_by_id(image_id=7)


def test_view_by_id_by_color_blending_id(session, get_value):
    get_value.return_value = 7

    cb = session.view_by_id(color_blending_id=7)
    assert isinstance(cb, ColorBlending)
    assert cb.color_blending_id == 7
    get_value.assert_called_once_with(
        "imageViewConfigStore.colorBlendingImageMap[7]",
        return_path="id",
    )


def test_view_by_id_by_color_blending_id_no_cross_type_fallback(session, get_value):
    get_value.side_effect = CartaBadResponse("undefined")

    with pytest.raises(CartaBadID):
        session.view_by_id(color_blending_id=10)


def test_view_by_id_uses_targeted_frontend_lookups(session, get_value):
    get_value.side_effect = [
        {"type": ImageType.FRAME, "id": 10},
        10,
        7,
    ]

    session.view_by_id(view_index=0)
    session.view_by_id(image_id=10)
    session.view_by_id(color_blending_id=7)

    assert get_value.call_args_list == [
        call("imageViewConfigStore.imageListSummary[0]"),
        call("frameMap[10]", return_path="frameInfo.fileId"),
        call(
            "imageViewConfigStore.colorBlendingImageMap[7]",
            return_path="id",
        ),
    ]


# session.active_view


def test_active_view_uses_structured_lookup_for_image(session, get_value):
    get_value.return_value = {"type": ImageType.FRAME, "id": 12}
    active = session.active_view
    assert isinstance(active, Image)
    assert active.image_id == 12
    get_value.assert_called_once_with(
        "activeImage",
        return_path={"type": "type", "id": "store.id"},
    )


def test_active_view_uses_structured_lookup_for_color_blending(session, get_value):
    get_value.return_value = {"type": ImageType.COLOR_BLENDING, "id": 3}
    active = session.active_view
    assert isinstance(active, ColorBlending)
    assert active.color_blending_id == 3
    get_value.assert_called_once_with(
        "activeImage",
        return_path={"type": "type", "id": "store.id"},
    )


def test_active_view_is_none_without_images(session, get_value):
    get_value.side_effect = CartaActionFailed(
        "failed", frontend_message="Cannot read response path from a non-object response: {}"
    )
    assert session.active_view is None


def test_active_view_raises_on_unsupported_type(session, get_value):
    get_value.return_value = {"type": ImageType.PV_PREVIEW, "id": -2}
    with pytest.raises(NotImplementedError):
        session.active_view


def test_active_frame_is_deprecated_and_returns_active_image(session, mocker):
    active = Image(session, 12)
    active_view = mocker.patch.object(Session, "active_view", new_callable=mocker.PropertyMock, return_value=active)

    with pytest.warns(
        DeprecationWarning,
        match=r"Session.active_frame\(\) is deprecated; use Session.active_view instead\.",
    ):
        assert session.active_frame() is active

    active_view.assert_called_once_with()


def test_active_frame_raises_for_non_image_active_view(session, mocker):
    active_view = mocker.patch.object(
        Session, "active_view", new_callable=mocker.PropertyMock, return_value=ColorBlending(session, 3)
    )

    with pytest.warns(DeprecationWarning):
        with pytest.raises(TypeError, match="currently active view is not an image"):
            session.active_frame()

    active_view.assert_called_once_with()


# open_as_color_blending / create_color_blending


@pytest.mark.parametrize(
    "files",
    [
        ["a.fits"],
        ["a.fits", "b.fits"],
        ["a.fits", "b.fits", "c.fits"],
        ["a.fits", "b.fits", "c.fits", "d.fits"],
    ],
)
def test_open_as_color_blending_opens_files_sets_matching_and_creates_blending(session, mocker, files):
    images = [mocker.MagicMock(name=f"image{i}") for i in range(len(files))]
    open_images = mocker.patch.object(
        session,
        "_open_images",
        return_value=images,
    )
    fake_cb = mocker.MagicMock(name="ColorBlending")
    create_color_blending = mocker.patch.object(
        session,
        "create_color_blending",
        return_value=fake_cb,
    )

    result = session.open_as_color_blending(files)
    open_images.assert_called_once_with(files, None, "open_as_color_blending")
    create_color_blending.assert_called_once_with(images)
    assert result is fake_cb


@pytest.mark.parametrize("append", [True, False])
def test_open_as_color_blending_passes_append(session, mocker, append):
    open_images = mocker.patch.object(session, "_open_images", return_value=["image"])
    mocker.patch.object(session, "create_color_blending")
    session.open_as_color_blending(["a.fits"], append=append)
    open_images.assert_called_once_with(["a.fits"], append, "open_as_color_blending")


def test_open_as_color_blending_rejects_empty_file_list(session, mocker):
    open_images = mocker.patch.object(session, "_open_images")
    create_color_blending = mocker.patch.object(session, "create_color_blending")

    with pytest.raises(CartaValidationFailed) as e:
        session.open_as_color_blending([])

    assert "at least 1" in str(e.value)
    open_images.assert_not_called()
    create_color_blending.assert_not_called()


@pytest.mark.parametrize(
    "open_image_count,layer_count,expected_colormap_set",
    [
        (1, 1, ColormapSet.RGB),
        (3, 3, ColormapSet.RGB),
        (5, 3, ColormapSet.RGB),
        (5, 4, ColormapSet.RAINBOW),
    ],
)
def test_create_color_blending_calls_frontend_create_action(
    session, mocker, open_image_count, layer_count, expected_colormap_set
):
    get_value = mocker.patch.object(
        session,
        "get_value",
        side_effect=[
            open_image_count,
            layer_count,
        ],
    )
    call_action = mocker.patch.object(
        session,
        "call_action",
        return_value=123,
    )
    mock_set_colormap = mocker.patch.object(ColorBlending, "set_colormap_set")

    result = session.create_color_blending()
    assert get_value.call_args_list == [
        mocker.call("frames.length"),
        mocker.call(
            "imageViewConfigStore.colorBlendingImageMap[123].frames.length",
            return_path=None,
        ),
    ]
    call_action.assert_called_once_with(
        "imageViewConfigStore.createColorBlending",
        return_path="id",
    )
    mock_set_colormap.assert_called_once_with(expected_colormap_set)
    assert isinstance(result, ColorBlending)
    assert result.color_blending_id == 123


def test_create_color_blending_with_images_sets_reference_and_matching(session, mocker):
    images = [Image(session, 10), Image(session, 20), Image(session, 30)]
    for image in images:
        mocker.patch.object(image, "make_spatial_reference")
        mocker.patch.object(image, "set_spatial_matching")
    mocker.patch.object(session, "call_action", return_value=123)
    mocker.patch.object(
        ColorBlending,
        "depth",
        new_callable=mocker.PropertyMock,
        side_effect=[4, 3],
    )
    delete_layer = mocker.patch.object(ColorBlending, "delete_layer")
    add_layer = mocker.patch.object(ColorBlending, "add_layer")
    mock_set_colormap = mocker.patch.object(ColorBlending, "set_colormap_set")

    result = session.create_color_blending(images=images)

    images[0].make_spatial_reference.assert_called_once_with()
    images[0].set_spatial_matching.assert_not_called()
    images[1].set_spatial_matching.assert_called_once_with(True)
    images[2].set_spatial_matching.assert_called_once_with(True)
    assert delete_layer.call_args_list == [
        mocker.call(3),
        mocker.call(2),
        mocker.call(1),
    ]
    assert add_layer.call_args_list == [
        mocker.call(images[1]),
        mocker.call(images[2]),
    ]
    mock_set_colormap.assert_called_once_with(ColormapSet.RGB)
    assert isinstance(result, ColorBlending)


@pytest.mark.parametrize("images", [[], [object()]])
def test_create_color_blending_rejects_invalid_images(session, mocker, images):
    call_action = mocker.patch.object(session, "call_action")

    with pytest.raises(CartaValidationFailed):
        session.create_color_blending(images=images)

    call_action.assert_not_called()


def test_create_color_blending_rejects_duplicate_images(session, mocker):
    images = [Image(session, 10), Image(session, 20), Image(session, 10)]
    call_action = mocker.patch.object(session, "call_action")

    with pytest.raises(
        CartaValidationFailed,
        match="must not contain duplicate images",
    ):
        session.create_color_blending(images=images)

    call_action.assert_not_called()


def test_create_color_blending_rejects_image_from_another_session(session, mocker):
    images = [Image(session, 10), Image(Session(1, None), 20)]
    call_action = mocker.patch.object(session, "call_action")

    with pytest.raises(CartaValidationFailed, match="current session"):
        session.create_color_blending(images=images)

    call_action.assert_not_called()


def test_create_color_blending_raises_when_no_images_are_open(session, mocker):
    get_value = mocker.patch.object(session, "get_value", return_value=0)
    call_action = mocker.patch.object(session, "call_action")
    mock_set_colormap = mocker.patch.object(ColorBlending, "set_colormap_set")

    with pytest.raises(CartaValidationFailed, match="No images are open"):
        session.create_color_blending()

    get_value.assert_called_once_with("frames.length")
    call_action.assert_not_called()
    mock_set_colormap.assert_not_called()


def test_set_cursor(session, call_action):
    session.set_cursor(1, 2)
    call_action.assert_called_once_with("activeFrame.setCursorPosition", Pt(1, 2))


# OPENING IMAGES


@pytest.mark.parametrize(
    "args,kwargs,expected_args,expected_kwargs",
    [
        # Open plain image
        (
            ["subdir/image.fits"],
            {},
            ["subdir", "image.fits", "", None, False],
            {"make_active": True, "update_directory": False},
        ),
        # Append plain image
        (
            ["subdir/image.fits"],
            {"append": True},
            ["subdir", "image.fits", "", True, False],
            {"make_active": True, "update_directory": False},
        ),
        # Append plain image; don't make active
        (
            ["subdir/image.fits"],
            {"append": True, "make_active": False},
            ["subdir", "image.fits", "", True, False],
            {"make_active": False, "update_directory": False},
        ),
        # Open plain image; select different HDU
        (
            ["subdir/image.fits"],
            {"hdu": "3"},
            ["subdir", "image.fits", "3", None, False],
            {"make_active": True, "update_directory": False},
        ),
        # Open plain image; update file browser directory
        (
            ["subdir/image.fits"],
            {"update_directory": True},
            ["subdir", "image.fits", "", None, False],
            {"make_active": True, "update_directory": True},
        ),
    ],
)
def test_open_image(mocker, session, headless, args, kwargs, expected_args, expected_kwargs):
    mock_image_new = mocker.patch.object(Image, "new")
    session.open_image(*args, **kwargs)
    mock_image_new.assert_called_with(session, *expected_args, **expected_kwargs, axes=None, axis_indices=None)


@pytest.mark.parametrize(
    "args,kwargs,expected_args,expected_kwargs",
    [
        # Open complex image with default component
        (
            ["subdir/image.fits"],
            {},
            ["subdir", 'AMPLITUDE("image.fits")', "", None, True],
            {"make_active": True, "update_directory": False},
        ),
        # Open complex image with component selected
        (
            ["subdir/image.fits"],
            {"component": CC.PHASE},
            ["subdir", 'PHASE("image.fits")', "", None, True],
            {"make_active": True, "update_directory": False},
        ),
        # Append complex image
        (
            ["subdir/image.fits"],
            {"component": CC.REAL, "append": True},
            ["subdir", 'REAL("image.fits")', "", True, True],
            {"make_active": True, "update_directory": False},
        ),
        # Append complex image; don't make active
        (
            ["subdir/image.fits"],
            {"component": CC.REAL, "append": True, "make_active": False},
            ["subdir", 'REAL("image.fits")', "", True, True],
            {"make_active": False, "update_directory": False},
        ),
        # Open complex image; update file browser directory
        (
            ["subdir/image.fits"],
            {"component": CC.IMAG, "update_directory": True},
            ["subdir", 'IMAG("image.fits")', "", None, True],
            {"make_active": True, "update_directory": True},
        ),
    ],
)
def test_open_complex_image(mocker, session, headless, args, kwargs, expected_args, expected_kwargs):
    mock_image_new = mocker.patch.object(Image, "new")
    session.open_complex_image(*args, **kwargs)
    mock_image_new.assert_called_with(session, *expected_args, **expected_kwargs, method_name="open_complex_image")


@pytest.mark.parametrize(
    "args,kwargs,expected_args,expected_kwargs",
    [
        # Open LEL image
        (
            ["2*image.fits"],
            {},
            [".", "2*image.fits", "", None, True],
            {"make_active": True, "update_directory": False},
        ),
        # Append LEL image
        (
            ["2*image.fits+image.fits"],
            {"append": True},
            [".", "2*image.fits+image.fits", "", True, True],
            {"make_active": True, "update_directory": False},
        ),
        # Append LEL image; don't make active
        (
            ["2*image.fits+image.fits"],
            {"append": True, "make_active": False},
            [".", "2*image.fits+image.fits", "", True, True],
            {"make_active": False, "update_directory": False},
        ),
        # Open LEL image; update file browser directory
        (
            ["2*image.fits/image.fits"],
            {"update_directory": True},
            [".", "2*image.fits/image.fits", "", None, True],
            {"make_active": True, "update_directory": True},
        ),
    ],
)
def test_open_lel_image(mocker, session, headless, args, kwargs, expected_args, expected_kwargs):
    mock_image_new = mocker.patch.object(Image, "new")
    session.open_lel_image(*args, **kwargs)
    mock_image_new.assert_called_with(session, *expected_args, **expected_kwargs, method_name="open_lel_image")


def test_open_LEL_image_is_deprecated(mocker, session, headless):
    mock_image_new = mocker.patch.object(Image, "new")
    with pytest.warns(DeprecationWarning, match="use Session.open_lel_image"):
        session.open_LEL_image("2*image.fits", append=True)
    mock_image_new.assert_called_with(
        session,
        ".",
        "2*image.fits",
        "",
        True,
        True,
        make_active=True,
        update_directory=False,
        method_name="open_lel_image",
    )


@pytest.mark.parametrize("append", [True, False])
def test_open_images(mocker, session, append):
    new = mocker.patch.object(Image, "new", side_effect=["1", "2", "3"])
    assert session.open_images(["foo.fits", "sub/bar.fits", "baz.fits"], append) == ["1", "2", "3"]
    assert [call.args[1:5] for call in new.call_args_list] == [
        ("", "foo.fits", "", append),
        ("sub", "bar.fits", "", True),
        ("", "baz.fits", "", True),
    ]


@pytest.mark.parametrize(
    "paths,expected_args",
    [
        (
            ["foo.fits", "bar.fits", "baz.fits"],
            [
                [
                    {"directory": "/resolved/path", "file": "foo.fits", "hdu": "", "polarizationType": 1},
                    {"directory": "/resolved/path", "file": "bar.fits", "hdu": "", "polarizationType": 2},
                    {"directory": "/resolved/path", "file": "baz.fits", "hdu": "", "polarizationType": 3},
                ],
                "/current/dir",
                "",
            ],
        ),
    ],
)
@pytest.mark.parametrize("append", [True, False])
def test_open_hypercube_guess_polarization(mocker, session, call_action, method, paths, expected_args, append):
    method("pwd", ["/current/dir"])
    method("resolve_file_path", ["/resolved/path"] * 3)
    call_action.side_effect = [*expected_args[0], {"id": 7}, {"status": "done", "result": {"fileId": 123}}, None]

    hypercube = session.open_hypercube(paths, append)

    call_action.assert_has_calls(
        [
            mocker.call("fileBrowserStore.getStokesFile", "/resolved/path", "foo.fits", ""),
            mocker.call("fileBrowserStore.getStokesFile", "/resolved/path", "bar.fits", ""),
            mocker.call("fileBrowserStore.getStokesFile", "/resolved/path", "baz.fits", ""),
            mocker.call(
                "scripting.startOpenImage",
                {"directory": expected_args[1], "stokesFiles": expected_args[0], "append": append},
                response_expected=True,
            ),
        ]
    )

    assert type(hypercube) is Image
    assert hypercube.session == session
    assert hypercube.image_id == 123


@pytest.mark.parametrize(
    "paths,expected_calls,mocked_side_effect,expected_error",
    [
        (
            ["foo.fits", "bar.fits"],
            [
                ("fileBrowserStore.getStokesFile", "/resolved/path", "foo.fits", ""),
            ],
            [
                None,
            ],
            "Could not deduce polarization for",
        ),
        (
            ["foo.fits", "bar.fits"],
            [
                ("fileBrowserStore.getStokesFile", "/resolved/path", "foo.fits", ""),
                ("fileBrowserStore.getStokesFile", "/resolved/path", "bar.fits", ""),
            ],
            [
                {"directory": "/resolved/path", "file": "foo.fits", "hdu": "", "polarizationType": 1},
                {"directory": "/resolved/path", "file": "bar.fits", "hdu": "", "polarizationType": 1},
            ],
            "Duplicate polarizations deduced",
        ),
    ],
)
def test_open_hypercube_guess_polarization_bad(
    mocker, session, headless, call_action, method, paths, expected_calls, mocked_side_effect, expected_error
):
    method("pwd", ["/current/dir"])
    method("resolve_file_path", ["/resolved/path"] * 3)
    call_action.side_effect = mocked_side_effect

    with pytest.raises(CartaValidationFailed) as e:
        session.open_hypercube(paths)
    assert expected_error in str(e.value)

    call_action.assert_has_calls([mocker.call(*args) for args in expected_calls])


@pytest.mark.parametrize(
    "paths,expected_args",
    [
        (
            {Pol.I: "foo.fits", Pol.Q: "bar.fits", Pol.U: "baz.fits"},
            [
                [
                    {"directory": "/resolved/path", "file": "foo.fits", "hdu": "", "polarizationType": 1},
                    {"directory": "/resolved/path", "file": "bar.fits", "hdu": "", "polarizationType": 2},
                    {"directory": "/resolved/path", "file": "baz.fits", "hdu": "", "polarizationType": 3},
                ],
                "/current/dir",
                "",
            ],
        ),
    ],
)
@pytest.mark.parametrize("append", [True, False])
def test_open_hypercube_explicit_polarization(mocker, session, call_action, method, paths, expected_args, append):
    method("pwd", ["/current/dir"])
    method("resolve_file_path", ["/resolved/path"] * 3)
    call_action.side_effect = [{"id": 7}, {"status": "done", "result": {"fileId": 123}}, None]

    hypercube = session.open_hypercube(paths, append)

    call_action.assert_has_calls(
        [
            mocker.call(
                "scripting.startOpenImage",
                {"directory": expected_args[1], "stokesFiles": expected_args[0], "append": append},
                response_expected=True,
            ),
        ]
    )

    assert type(hypercube) is Image
    assert hypercube.session == session
    assert hypercube.image_id == 123


@pytest.mark.parametrize(
    "paths,expected_error",
    [
        ({Pol.I: "foo.fits"}, "at least 2"),
        (["foo.fits"], "at least 2"),
    ],
)
@pytest.mark.parametrize("append", [True, False])
def test_open_hypercube_bad(mocker, session, call_action, method, paths, expected_error, append):
    method("pwd", ["/current/dir"])
    method("resolve_file_path", ["/resolved/path"] * 3)

    with pytest.raises(Exception) as e:
        session.open_hypercube(paths, append)
    assert expected_error in str(e.value)


@pytest.mark.parametrize(
    "method,args",
    [
        ("interact", ("http://localhost:3000?token=x", 123)),
        ("start_and_interact", ()),
        ("create", ("browser", "http://localhost:3000?token=x")),
        ("start_and_create", ("browser",)),
    ],
)
@pytest.mark.parametrize(
    "options",
    [
        {"connection_check_timeout": -1},
        {"connection_check_timeout": 0},
        {"connection_check_timeout": "invalid"},
        {"version_mismatch_action": "invalid"},
    ],
)
@pytest.mark.parametrize("positional", [False, True])
def test_session_creation_rejects_options_before_side_effects(method, args, options, positional, mocker):
    backend = mocker.patch("carta._launch.Backend")
    protocol = mocker.patch("carta._launch.Protocol")
    browser = mocker.Mock(spec=Browser)
    args = tuple(browser if arg == "browser" else arg for arg in args)

    create_session = getattr(Session, method)
    if positional:
        bound = inspect.signature(create_session).bind(*args, **options)
        bound.apply_defaults()
        args, options = bound.args, bound.kwargs

    with pytest.raises(CartaValidationFailed):
        create_session(*args, **options)

    backend.assert_not_called()
    protocol.assert_not_called()
    assert browser.mock_calls == []


@pytest.mark.parametrize(
    "method,options",
    [
        ("interact", {"frontend_url": None}),
        ("interact", {"session_id": None}),
        ("interact", {"session_id": -1}),
        ("interact", {"session_id": 1.5}),
        ("interact", {"session_id": "-1"}),
        ("interact", {"session_id": "invalid"}),
        ("interact", {"token": "token"}),
        ("interact", {"debug_no_auth": "invalid"}),
        ("interact", {"backend": object()}),
        ("start_and_interact", {"executable_path": None}),
        ("start_and_interact", {"remote_host": 123}),
        ("start_and_interact", {"params": None}),
        ("start_and_interact", {"token": "token"}),
        ("start_and_interact", {"frontend_url_timeout": -1}),
        ("start_and_interact", {"session_creation_timeout": -1}),
        ("create", {"browser": object()}),
        ("create", {"frontend_url": None}),
        ("create", {"token": "token"}),
        ("create", {"timeout": -1}),
        ("create", {"debug_no_auth": "invalid"}),
        ("start_and_create", {"browser": object()}),
        ("start_and_create", {"executable_path": None}),
        ("start_and_create", {"remote_host": 123}),
        ("start_and_create", {"params": None}),
        ("start_and_create", {"timeout": -1}),
        ("start_and_create", {"token": "token"}),
        ("start_and_create", {"frontend_url_timeout": -1}),
    ],
)
@pytest.mark.parametrize("positional", [False, True])
def test_session_creation_validates_all_parameters_before_side_effects(method, options, positional, mocker):
    backend = mocker.patch("carta._launch.Backend")
    protocol = mocker.patch("carta._launch.Protocol")
    browser = mocker.Mock(spec=Browser)
    values = {}
    if method in ("interact", "create"):
        values["frontend_url"] = "http://localhost:3000?token=x"
    if method == "interact":
        values["session_id"] = 123
    if method in ("create", "start_and_create"):
        values["browser"] = browser
    values.update(options)
    create_session = getattr(Session, method)
    bound = inspect.signature(create_session).bind(**values)
    bound.apply_defaults()

    with pytest.raises(CartaValidationFailed):
        if positional:
            create_session(*bound.args, **bound.kwargs)
        else:
            create_session(**values)

    backend.assert_not_called()
    protocol.assert_not_called()
    assert browser.mock_calls == []


@pytest.mark.parametrize("method", ["create", "start_and_create"])
def test_session_creation_rejects_non_browser_with_instance_message(method):
    args = ("http://localhost:3000?token=x",) if method == "create" else ()
    value = object()

    with pytest.raises(CartaValidationFailed) as error:
        getattr(Session, method)(value, *args)

    assert str(error.value) == (
        f"Invalid function parameter passed to {method}: "
        f"{value} has type {type(value)} but an instance of carta.browser.Browser was expected."
    )


@pytest.mark.parametrize("session_id", [0, "0", 123, "123"])
@pytest.mark.parametrize("token_class", [BackendToken, ControllerToken])
def test_interact_accepts_integer_and_digit_string_ids(session_id, token_class, mocker):
    protocol = mocker.Mock()
    mocker.patch("carta._launch.Protocol", return_value=protocol)
    mocker.patch.object(Session, "_validate_session")

    token = token_class("token")
    backend = mocker.Mock(spec=Backend)
    session = Session.interact("http://localhost:3000?token=x", session_id, token=token, backend=backend)

    assert session._backend is backend
    assert session.session_id == int(session_id)
    assert session._protocol is protocol


@pytest.mark.parametrize("method", ["start_and_interact", "start_and_create"])
@pytest.mark.parametrize("params_kind", ["tuple", "list", "generator"])
def test_session_startup_accepts_numeric_params_and_zero_waits(method, params_kind, mocker):
    token = BackendToken("token")
    backend = mocker.Mock(
        spec=Backend, frontend_url="http://localhost:3000", last_session_id="123", debug_no_auth=False
    )
    backend.start.return_value = True
    backend_class = mocker.patch("carta._launch.Backend", return_value=backend)
    mocker.patch("carta._launch.Protocol")
    mocker.patch.object(Session, "_validate_session")
    browser = mocker.Mock(spec=Browser)
    start_and_create = mocker.patch("carta._launch.start_and_create", return_value="session")
    params = {"tuple": ("--verbosity", 5), "list": ["--verbosity", 5], "generator": iter(("--verbosity", 5))}[
        params_kind
    ]
    if method == "start_and_interact":
        result = Session.start_and_interact(
            params=params, token=token, frontend_url_timeout=0, session_creation_timeout=0
        )
        backend_class.assert_called_once_with(
            ("--enable_scripting", "--verbosity", 5),
            "carta",
            None,
            token,
            frontend_url_timeout=0,
            session_creation_timeout=0,
        )
        assert result._backend is backend
    else:
        result = Session.start_and_create(browser, params=params, token=token, timeout=0, frontend_url_timeout=0)
        start_and_create.assert_called_once()
        assert tuple(start_and_create.call_args.args[4]) == ("--verbosity", 5)
        assert start_and_create.call_args.args[5:8] == (0, token, 0)
        assert result == "session"


def test_session_creation_rejects_string_token_without_echoing_it(mocker):
    protocol = mocker.patch("carta._launch.Protocol")

    with pytest.raises(CartaValidationFailed) as error:
        Session.interact("http://localhost:3000", 123, token="token-value-123")

    assert "token-value-123" not in str(error.value)
    assert (
        "a value of type str was provided, but an instance of carta.token.BackendToken or carta.token.ControllerToken or None was expected."
        in str(error.value)
    )
    protocol.assert_not_called()


def test_start_and_interact_rejects_single_string_params(mocker):
    backend_class = mocker.patch("carta._launch.Backend")

    with pytest.raises(CartaValidationFailed, match="not a single string"):
        Session.start_and_interact(params="--verbosity 5")

    backend_class.assert_not_called()


def test_start_and_interact_accepts_path_executable(mocker, tmp_path):
    executable = tmp_path / "carta"
    backend = mocker.Mock(
        spec=Backend, frontend_url="http://localhost:3000", last_session_id=123, debug_no_auth=False, errors=[]
    )
    backend.start.return_value = True
    backend_class = mocker.patch("carta._launch.Backend", return_value=backend)
    mocker.patch("carta._launch.Protocol")
    mocker.patch.object(Session, "_validate_session")

    Session.start_and_interact(executable_path=executable)

    assert backend_class.call_args.args[1] == executable


@pytest.mark.parametrize("mode,enabled", [(PanelMode.SINGLE, False), (PanelMode.MULTIPLE, True)])
def test_set_viewer_mode(session, call_action, mode, enabled):
    session.set_viewer_mode(mode)
    call_action.assert_called_once_with("imageViewConfigStore.setSessionPanels", {"isEnabled": enabled})


def test_set_viewer_grid(session, call_action):
    session.set_viewer_grid(2, 3, GridMode.DYNAMIC)
    call_action.assert_called_once_with(
        "imageViewConfigStore.setSessionPanels",
        {"isEnabled": True, "mode": GridMode.DYNAMIC, "columns": 3, "rows": 2},
    )


def test_set_viewer_grid_rejects_contract_only_mode(session, call_action):
    with pytest.raises(CartaValidationFailed) as e:
        session.set_viewer_grid(2, 3, GridMode.NONE)
    assert "NONE" in str(e.value)
    call_action.assert_not_called()


# CLOSING


def test_close_stops_browser_and_backend_once(mocker):
    browser = mocker.Mock()
    backend = mocker.Mock()
    session = Session(1, None, browser=browser, backend=backend)

    session.close()
    session.close()
    session.__del__()

    browser.close.assert_called_once_with()
    backend.stop.assert_called_once_with()


def test_close_without_browser_or_backend(session):
    session.close()
    session.close()


def test_close_stops_backend_when_browser_close_fails(mocker):
    browser = mocker.Mock()
    browser.close.side_effect = RuntimeError("driver is gone")
    backend = mocker.Mock()
    session = Session(1, None, browser=browser, backend=backend)

    with pytest.raises(RuntimeError):
        session.close()

    backend.stop.assert_called_once_with()


def test_close_closes_protocol_when_backend_stop_fails(mocker):
    protocol = mocker.Mock()
    backend = mocker.Mock()
    backend.stop.side_effect = RuntimeError("backend is gone")
    session = Session(1, protocol, backend=backend)

    with pytest.raises(RuntimeError, match="backend is gone"):
        session.close()

    protocol.close.assert_called_once_with()


def test_close_closes_protocol_when_browser_close_fails(mocker):
    protocol = mocker.Mock()
    browser = mocker.Mock()
    browser.close.side_effect = RuntimeError("driver is gone")
    session = Session(1, protocol, browser=browser)

    with pytest.raises(RuntimeError, match="driver is gone"):
        session.close()

    protocol.close.assert_called_once_with()


# CONTEXT MANAGER


def test_with_block_returns_session_and_closes_it(mocker):
    browser = mocker.Mock()
    backend = mocker.Mock()
    session = Session(1, None, browser=browser, backend=backend)

    with session as entered:
        assert entered is session
        browser.close.assert_not_called()
        backend.stop.assert_not_called()

    browser.close.assert_called_once_with()
    backend.stop.assert_called_once_with()


def test_with_block_closes_session_and_propagates_exception(mocker):
    browser = mocker.Mock()
    backend = mocker.Mock()
    session = Session(1, None, browser=browser, backend=backend)

    with pytest.raises(ValueError, match="in the block"):
        with session:
            raise ValueError("in the block")

    browser.close.assert_called_once_with()
    backend.stop.assert_called_once_with()


def test_with_block_keeps_original_exception_when_close_fails(mocker):
    browser = mocker.Mock()
    browser.close.side_effect = RuntimeError("driver is gone")
    backend = mocker.Mock()
    session = Session(1, None, browser=browser, backend=backend)

    with pytest.raises(RuntimeError, match="driver is gone") as e:
        with session:
            raise ValueError("in the block")

    assert isinstance(e.value.__context__, ValueError)
    assert str(e.value.__context__) == "in the block"
    backend.stop.assert_called_once_with()


def test_garbage_collecting_after_failed_init_reports_no_error(monkeypatch):
    gc.collect()
    unraisable = []
    monkeypatch.setattr(sys, "unraisablehook", unraisable.append)

    session = Session.__new__(Session)
    del session
    gc.collect()

    assert unraisable == []


def test_call_action_uses_default_timeout(mocker):
    protocol = mocker.Mock()
    session = Session(1, protocol)

    session.call_action("doSomething", 1)
    protocol.request_scripting_action.assert_called_with(1, "doSomething", 1, timeout=10)

    session.default_timeout = 60
    session.call_action("doSomething", 1)
    protocol.request_scripting_action.assert_called_with(1, "doSomething", 1, timeout=60)


def test_call_action_timeout_overrides_default_timeout(mocker):
    protocol = mocker.Mock()
    session = Session(1, protocol)
    session.default_timeout = 60

    session.call_action("doSomething", timeout=5)
    protocol.request_scripting_action.assert_called_with(1, "doSomething", timeout=5)


def test_default_timeout_accepts_numpy_numbers(session):
    np = pytest.importorskip("numpy")
    session.default_timeout = np.float32(2.5)
    assert session.default_timeout == 2.5


@pytest.mark.parametrize("value", [0, -1, "10", None, True, float("inf"), float("nan")])
def test_default_timeout_rejects_invalid_values(session, value):
    with pytest.raises(CartaValidationFailed, match="default_timeout must be a positive finite number"):
        session.default_timeout = value
    assert session.default_timeout == 10


OPENED = [{"id": 7}, {"status": "done", "result": {"fileId": 5}}, None]
IMAGES_OPEN = {"reason": "images_open", "frontend_message": "2 images are open"}


@pytest.mark.parametrize(
    "method_name,args",
    [
        ("open_image", ["/image.fits"]),
        ("open_complex_image", ["/image.fits"]),
        ("open_lel_image", ["2*image.fits", "/"]),
        ("open_images", [["/a.fits", "/b.fits"]]),
        ("open_hypercube", [{Pol.I: "/a.fits", Pol.Q: "/b.fits"}]),
        ("open_as_color_blending", [["/a.fits", "/b.fits"]]),
    ],
)
@pytest.mark.parametrize("when", ["at once", "while the axes are read"])
def test_open_without_append_in_attached_session_with_open_images_raises(
    session, call_action, method, method_name, args, when
):
    """The frontend refuses it in the step which would close the images, so that the user cannot lose one that was just opened."""
    method("pwd", lambda: "/")
    refusal = CartaActionFailed("no", **IMAGES_OPEN)
    failed = {"status": "failed", "error": "2 images are open", "reason": "images_open"}
    call_action.side_effect = [refusal] if when == "at once" else [{"id": 7}, failed, None]

    with pytest.raises(CartaValidationFailed) as e:
        getattr(session, method_name)(*args)

    assert "2 images are open" in str(e.value)
    assert f"{method_name}(..., append=True)" in str(e.value)
    assert call_action.call_args_list[0].args[0] == "scripting.startOpenImage"
    assert call_action.call_args_list[0].args[1]["append"] is None


@pytest.mark.parametrize("append", [True, False])
def test_open_with_explicit_append_in_attached_session(session, call_action, append):
    call_action.side_effect = OPENED
    assert session.open_image("/image.fits", append=append).image_id == 5
    assert call_action.call_args_list[0].args[1]["append"] is append


def test_open_without_append_in_headless_session_closes_images(session, headless, call_action):
    call_action.side_effect = OPENED
    session.open_image("/image.fits")
    assert call_action.call_args_list[0].args[1]["append"] is False


def test_an_image_on_a_slow_disk_opens(session, call_action, mocker):
    sleep = mocker.patch("carta.jobs.time.sleep")
    call_action.side_effect = [{"id": 7}, *[{"status": "running"}] * 20, *OPENED[1:]]
    assert session.open_image("/image.fits", append=True).image_id == 5
    assert sleep.call_count == 20


def test_an_image_which_cannot_be_opened_is_a_failed_action(session, call_action):
    failed = {"status": "failed", "error": "File not found", "reason": "request_failed", "code": "ERROR_NOT_FOUND"}
    call_action.side_effect = [{"id": 7}, failed, None]
    with pytest.raises(CartaActionFailed, match="could not open image.fits: File not found") as e:
        session.open_image("/image.fits", append=True)
    assert e.value.code == "ERROR_NOT_FOUND"


def test_ctrl_c_opens_no_image_later(session, call_action, mocker):
    mocker.patch("carta.jobs.time.sleep", side_effect=KeyboardInterrupt)
    call_action.side_effect = [{"id": 7}, {"status": "running"}, None]
    with pytest.raises(KeyboardInterrupt):
        session.open_image("/image.fits", append=True)
    assert call_action.call_args.args == ("scripting.cancelJob", 7)


def test_open_no_images_in_attached_session_does_nothing(mocker, session, get_value):
    mock_image_new = mocker.patch.object(Image, "new")
    assert session.open_images([]) == []
    get_value.assert_not_called()
    mock_image_new.assert_not_called()


@pytest.mark.parametrize("path,expected_directory", [(None, "/current"), ("sub", "/current/sub"), ("/data", "/data")])
def test_ls_with_path(session, method, call_action, path, expected_directory):
    method("pwd", lambda: "/current")
    call_action.return_value = {"files": [{"name": "b.fits"}], "subdirectories": [{"name": "a"}]}
    assert session.ls(path) == ["a/", "b.fits"]
    call_action.assert_called_with("backendService.getFileList", expected_directory, 2)


def test_call_action_does_not_match_suggestions_against_parameters_without_a_frontend_message(session, mocker):
    fail_action(
        session,
        mocker,
        CartaActionFailed(
            "CARTA scripting action openFile called with parameters ('Missing action function: x',) failed: "
            "No error message received."
        ),
    )
    with pytest.raises(CartaActionFailed) as error:
        session.call_action("openFile", "Missing action function: x")
    assert "Compatibility suggestions" not in str(error.value)


def test_call_action_matches_suggestions_against_the_frontend_message(session, mocker):
    fail_action(
        session,
        mocker,
        CartaActionFailed(
            "CARTA scripting action openFile called with parameters ('Missing action function: x',) failed: File not found",
            frontend_message="File not found",
        ),
    )
    with pytest.raises(CartaActionFailed) as error:
        session.call_action("openFile", "Missing action function: x")
    assert "Compatibility suggestions" not in str(error.value)


def test_viewer_getters(session, mocker):
    from carta.constants import GridMode, PanelMode

    values = {
        "imageViewConfigStore.imagePanelMode": "fixed",
        "imageViewConfigStore.panelRows": 2,
        "imageViewConfigStore.panelColumns": 3,
        "imageViewConfigStore.multiPanelMode": "fixed",
    }
    mocker.patch.object(session, "get_value", side_effect=lambda path, return_path=None: values[path])
    assert session.viewer_mode is PanelMode.MULTIPLE
    assert session.viewer_grid == (2, 3, GridMode.FIXED)
    values["imageViewConfigStore.imagePanelMode"] = "none"
    assert session.viewer_mode is PanelMode.SINGLE


def test_cursor(session, mocker):
    get_value = mocker.patch.object(session, "get_value", return_value={"x": 3.5, "y": 4})
    assert session.cursor == (3.5, 4)
    get_value.assert_called_with("activeFrame", return_path="cursorInfo.posImageSpace")
    get_value.side_effect = CartaActionFailed(
        "x", frontend_message="Cannot read response path from a non-object response: cursorInfo.posImageSpace"
    )
    assert session.cursor is None


# ALERTS

NOTICE = {
    "id": 4,
    "time": 1764900000000,
    "kind": "alert",
    "level": "error",
    "text": "Cannot open file",
    "isShown": False,
}


def test_alerts(session, call_action):
    from carta.alerts import Alert

    call_action.return_value = {"lastId": 4, "notices": [NOTICE]}
    [alert] = session.alerts()
    call_action.assert_called_once_with("scripting.alerts", {"afterId": 0}, response_expected=True)
    assert isinstance(alert, Alert)
    assert (alert.alert_id, alert.kind, alert.level, alert.text, alert.shown) == (
        4,
        "alert",
        "error",
        "Cannot open file",
        False,
    )
    assert alert.time.year == 2025 and alert.time.utcoffset().total_seconds() == 0


def test_alerts_since_the_previous_call_of_this_object(session, call_action):
    """Another script must not take the alerts away."""
    call_action.return_value = {"lastId": 4, "notices": [NOTICE]}
    session.alerts()
    session.alerts()
    assert call_action.call_args.args[1] == {"afterId": 4}


def test_alerts_after_id(session, call_action):
    call_action.return_value = {"lastId": 4, "notices": []}
    assert session.alerts(after_id=3) == []
    call_action.assert_called_once_with("scripting.alerts", {"afterId": 3}, response_expected=True)


@pytest.mark.parametrize(
    "result", [None, {"lastId": 1}, {"notices": [{"id": 1}]}, {"notices": [{**NOTICE, "time": "x"}]}]
)
def test_alerts_that_cannot_be_read(session, call_action, result):
    call_action.return_value = result
    with pytest.raises(CartaBadResponse, match="cannot be read"):
        session.alerts()


def test_alerts_with_a_time_out_of_range(session, call_action, mocker):
    # On Windows, fromtimestamp raises OSError for a time out of its range.
    mocker.patch("carta.alerts.datetime").datetime.fromtimestamp.side_effect = OSError("out of range")
    call_action.return_value = {"lastId": 4, "notices": [NOTICE]}
    with pytest.raises(CartaBadResponse, match="cannot be read"):
        session.alerts()


def test_alerts_invalid_after_id(session, call_action):
    with pytest.raises(CartaValidationFailed):
        session.alerts(after_id=-1)
    call_action.assert_not_called()


@pytest.fixture
def shown_calls(session, call_action):
    """What was sent to show or hide alerts, without the name of the script."""
    return lambda: [
        entry.args[1:2] + (len(entry.args) > 2,)
        for entry in call_action.call_args_list
        if entry.args[0] == "scripting.setAlertsShown"
    ]


FOR_GOOD = False
WHILE_IT_RUNS = True


@pytest.mark.parametrize(
    "shown,sent",
    [(True, True), (False, False), (with_numpy(lambda np: np.True_), True), (with_numpy(lambda np: np.False_), False)],
)
@pytest.mark.parametrize("headless", [True, False])
def test_set_alerts_shown(session, call_action, mocker, shown_calls, shown, sent, headless):
    # Another person can use a window which is not headless, so its dialogs must come back when this program is gone.
    session._browser = mocker.Mock(headless=headless)
    session.set_alerts_shown(shown)
    assert shown_calls() == [(sent, FOR_GOOD if headless else WHILE_IT_RUNS)]
    assert type(call_action.call_args.args[1]) is bool
    assert session._alerts_shown is sent


def test_alerts_stay_hidden_only_while_the_program_asks_for_it(session, call_action, mocker):
    mocker.patch("carta.alerts._AlertHiding.RENEWAL", 0.01)
    asked = threading.Event()
    call_action.side_effect = lambda action, *args: asked.set() if action == "scripting.keepAlertsHidden" else None
    session.set_alerts_shown(False)
    assert asked.wait(5)
    name = call_action.call_args_list[0].args[2]
    assert call("scripting.keepAlertsHidden", name) in call_action.call_args_list
    session.close()
    assert call("scripting.setAlertsShown", True, name) in call_action.call_args_list
    time.sleep(0.05)
    count = call_action.call_count
    time.sleep(0.05)
    assert call_action.call_count == count


def test_a_stop_of_the_user_ends_the_hiding(session, call_action, mocker):
    mocker.patch("carta.alerts._AlertHiding.RENEWAL", 0.01)
    call_action.side_effect = [None, CartaActionFailed("lost"), CartaStoppedByUser("stopped")]
    others = threading.enumerate()
    session.set_alerts_shown(False)
    for thread in set(threading.enumerate()) - set(others):
        thread.join(5)
        assert not thread.is_alive()
    assert call_action.call_count == 3


@pytest.mark.parametrize("shown", ["no", 1, 0])
def test_set_alerts_shown_invalid(session, call_action, shown):
    with pytest.raises(CartaValidationFailed):
        session.set_alerts_shown(shown)
    call_action.assert_not_called()


@pytest.mark.parametrize("is_headless", [True, False])
def test_hide_alerts_in_headless_browser(session, call_action, mocker, is_headless):
    session._hide_alerts_in_headless_browser(mocker.Mock(headless=is_headless))
    if is_headless:
        call_action.assert_called_once_with("scripting.setAlertsShown", False)
    else:
        call_action.assert_not_called()


def test_hide_alerts_without_browser(session, call_action):
    session._hide_alerts_in_headless_browser(None)
    call_action.assert_not_called()


def test_hide_alerts_in_an_older_frontend(session, call_action, mocker):
    call_action.side_effect = CartaActionFailed("no such action")
    session._hide_alerts_in_headless_browser(mocker.Mock(headless=True))


@pytest.mark.parametrize("fails", [False, True])
def test_alerts_hidden(session, shown_calls, fails):
    with pytest.raises(RuntimeError) if fails else contextlib.nullcontext():
        with session.alerts_hidden():
            assert shown_calls() == [(False, WHILE_IT_RUNS)]
            if fails:
                raise RuntimeError("the script failed")
    assert shown_calls()[-1] == (True, WHILE_IT_RUNS)


def test_alerts_stay_hidden_in_headless_browser(session, shown_calls, mocker):
    session._browser = mocker.Mock(headless=True)
    session._hide_alerts_in_headless_browser(session._browser)
    with session.alerts_hidden():
        pass
    assert shown_calls() == [(False, FOR_GOOD)] * 2


def test_alerts_stay_hidden_after_set_alerts_shown(session, shown_calls):
    session.set_alerts_shown(False)
    with session.alerts_hidden():
        pass
    assert shown_calls() == [(False, WHILE_IT_RUNS)] * 2


def test_nested_alerts_hidden(session, shown_calls):
    with session.alerts_hidden():
        with session.alerts_hidden():
            pass
        assert (True, WHILE_IT_RUNS) not in shown_calls()
    assert shown_calls() == [(False, WHILE_IT_RUNS)] * 2 + [(True, WHILE_IT_RUNS)]


def test_alerts_hidden_after_set_alerts_shown_true(session, shown_calls, mocker):
    session._browser = mocker.Mock(headless=True)
    session._hide_alerts_in_headless_browser(session._browser)
    session.set_alerts_shown(True)
    with session.alerts_hidden():
        pass
    assert shown_calls()[-1] == (True, FOR_GOOD)


@pytest.mark.parametrize("value", [True, False])
def test_read_only(session, get_value, value):
    get_value.return_value = value
    assert session.read_only is value
    get_value.assert_called_once_with("isReadOnly")
