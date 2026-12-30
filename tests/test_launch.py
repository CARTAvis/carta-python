from unittest.mock import call

import pytest

from carta import _launch
from carta.backend import Backend
from carta.browser import Browser
from carta.constants import VersionMismatchAction
from carta.protocol import Protocol
from carta.session import Session
from carta.token import BackendToken
from carta.util import CartaBadSession, CartaTimeout


@pytest.fixture
def browser(mocker):
    return mocker.Mock(spec=Browser)


@pytest.fixture
def protocol(mocker):
    protocol = mocker.Mock(spec=Protocol, controller_auth=False, frontend_url="http://localhost:3000")
    mocker.patch("carta._launch.Protocol", return_value=protocol)
    return protocol


@pytest.fixture
def backend(mocker):
    backend = mocker.Mock(
        spec=Backend,
        frontend_url="http://localhost:3000",
        token=BackendToken("token"),
        debug_no_auth=False,
        last_session_id="123",
        errors=["[error] it broke\n"],
    )
    backend.start.return_value = True
    mocker.patch("carta._launch.Backend", return_value=backend)
    return backend


@pytest.fixture
def session_class(mocker):
    return mocker.Mock()


def start_and_create(session_class, browser):
    return _launch.start_and_create(
        session_class, browser, "carta", None, (), 10, None, 10, 10, VersionMismatchAction.ERROR
    )


def start_and_interact(session_class):
    return _launch.start_and_interact(session_class, "carta", None, (), None, 10, 10, 10, VersionMismatchAction.ERROR)


def create(session_class, browser, backend=None):
    return _launch.create(
        session_class, browser, "http://localhost:3000", None, backend, 10, False, 10, VersionMismatchAction.ERROR
    )


def interact(session_class, backend=None):
    return _launch.interact(
        session_class, "http://localhost:3000", 123, None, False, backend, 10, VersionMismatchAction.ERROR
    )


def fail_at(step, error, mocker, backend, browser, session_class):
    """Make one step of starting a session raise an error."""
    if step == "backend start":
        backend.start.side_effect = error
    elif step == "protocol":
        mocker.patch("carta._launch.Protocol", side_effect=error)
    elif step == "navigation":
        browser._open.side_effect = error
    elif step == "session ID":
        browser._wait_for_session_id.side_effect = error
    elif step == "validation":
        session_class.return_value._validate_session.side_effect = error


ERRORS = [RuntimeError("step failed"), KeyboardInterrupt()]


@pytest.mark.parametrize("error", ERRORS, ids=["error", "interrupt"])
@pytest.mark.parametrize(
    "step, protocol_closed",
    [
        ("backend start", False),
        ("protocol", False),
        ("navigation", True),
        ("session ID", True),
        ("validation", True),
    ],
)
def test_start_and_create_cleans_up_after_failed_step(
    mocker, backend, browser, protocol, session_class, step, protocol_closed, error
):
    fail_at(step, error, mocker, backend, browser, session_class)

    with pytest.raises(type(error)) as raised:
        start_and_create(session_class, browser)

    assert raised.value is error
    browser._close_after_error.assert_called_once_with()
    backend.stop.assert_called_once_with()
    assert protocol.close.called is protocol_closed
    session_class.return_value._attach_resources.assert_not_called()


def test_start_and_create_closes_browser_but_does_not_stop_exited_backend(backend, browser, protocol, session_class):
    backend.start.return_value = False

    with pytest.raises(CartaBadSession, match="CARTA backend exited unexpectedly:\n\\[error\\] it broke"):
        start_and_create(session_class, browser)

    browser._close_after_error.assert_called_once_with()
    backend.stop.assert_not_called()


def test_start_and_create_cleans_up_when_frontend_url_is_missing(backend, browser, protocol, session_class):
    backend.frontend_url = None

    with pytest.raises(CartaBadSession, match="Could not parse CARTA frontend URL from backend output."):
        start_and_create(session_class, browser)

    browser._close_after_error.assert_called_once_with()
    backend.stop.assert_called_once_with()
    protocol.close.assert_not_called()


def test_cleanup_closes_browser_then_stops_backend_then_closes_protocol(
    mocker, backend, browser, protocol, session_class
):
    order = mocker.Mock()
    order.attach_mock(browser._close_after_error, "close_browser")
    order.attach_mock(backend.stop, "stop_backend")
    order.attach_mock(protocol.close, "close_protocol")
    session_class.return_value._validate_session.side_effect = RuntimeError("validation failed")

    with pytest.raises(RuntimeError, match="validation failed"):
        start_and_create(session_class, browser)

    assert order.mock_calls == [call.close_browser(), call.stop_backend(), call.close_protocol()]


@pytest.mark.parametrize("cleanup_error", [RuntimeError("cleanup failed"), None])
@pytest.mark.parametrize("failing_cleanup", ["backend", "protocol"])
def test_cleanup_failure_does_not_hide_original_error(
    backend, browser, protocol, session_class, failing_cleanup, cleanup_error
):
    error = RuntimeError("validation failed")
    session_class.return_value._validate_session.side_effect = error
    if failing_cleanup == "backend":
        backend.stop.side_effect = cleanup_error
    else:
        protocol.close.side_effect = cleanup_error

    with pytest.raises(RuntimeError) as raised:
        start_and_create(session_class, browser)

    assert raised.value is error
    protocol.close.assert_called_once_with()


@pytest.mark.parametrize("interrupted", ["browser", "backend"])
def test_interrupted_cleanup_step_still_runs_later_steps(backend, browser, protocol, session_class, interrupted):
    error = RuntimeError("validation failed")
    session_class.return_value._validate_session.side_effect = error
    if interrupted == "browser":
        browser._close_after_error.side_effect = KeyboardInterrupt()
    else:
        backend.stop.side_effect = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt) as raised:
        start_and_create(session_class, browser)

    # The interrupt replaces the error, which is kept as its context.
    assert raised.value.__context__ is error
    backend.stop.assert_called_once_with()
    protocol.close.assert_called_once_with()


def test_start_and_create_assembles_session(mocker, backend, browser, protocol, session_class):
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)
    browser._wait_for_session_id.return_value = 456
    session = session_class.return_value

    result = _launch.start_and_create(
        session_class, browser, "carta", "remote", ("--verbosity", 5), 3, None, 4, 5, VersionMismatchAction.WARN
    )

    assert result is session
    _launch.Backend.assert_called_once_with(
        ("--no_browser", "--enable_scripting", "--verbosity", 5),
        "carta",
        "remote",
        None,
        frontend_url_timeout=4,
        session_creation_timeout=0,
    )
    protocol_class.assert_called_once_with("http://localhost:3000", backend.token, debug_no_auth=False)
    browser._open.assert_called_once_with("http://localhost:3000")
    browser._add_cookie.assert_not_called()
    browser._wait_for_session_id.assert_called_once_with(3)
    session_class.assert_called_once_with(456, protocol)
    session._validate_session.assert_called_once_with(timeout=5, version_mismatch_action=VersionMismatchAction.WARN)
    session._attach_resources.assert_called_once_with(browser=browser, backend=backend)
    browser._close_after_error.assert_not_called()
    backend.stop.assert_not_called()
    protocol.close.assert_not_called()


def test_create_adds_controller_cookie_after_opening_frontend(mocker, browser, protocol, session_class):
    protocol.controller_auth = True
    protocol.cookie.return_value = {"name": "carta-auth-token"}
    order = mocker.Mock()
    order.attach_mock(browser._open, "open")
    order.attach_mock(browser._add_cookie, "add_cookie")

    create(session_class, browser)

    assert order.mock_calls == [
        call.open("http://localhost:3000"),
        call.add_cookie({"name": "carta-auth-token"}, "http://localhost:3000"),
        call.open("http://localhost:3000"),
    ]


@pytest.mark.parametrize("error", ERRORS, ids=["error", "interrupt"])
@pytest.mark.parametrize("step", ["protocol", "navigation", "session ID", "validation"])
def test_create_closes_browser_but_does_not_stop_given_backend(
    mocker, backend, browser, protocol, session_class, step, error
):
    fail_at(step, error, mocker, backend, browser, session_class)

    with pytest.raises(type(error)) as raised:
        create(session_class, browser, backend=backend)

    assert raised.value is error
    browser._close_after_error.assert_called_once_with()
    backend.stop.assert_not_called()


def test_create_attaches_given_backend(backend, browser, protocol, session_class):
    session = create(session_class, browser, backend=backend)

    session._attach_resources.assert_called_once_with(browser=browser, backend=backend)


@pytest.mark.parametrize("launch", [create, start_and_create], ids=["create", "start_and_create"])
def test_session_creation_hides_alerts_before_attaching_the_browser(backend, browser, protocol, session_class, launch):
    session = launch(session_class, browser)

    assert [c[0] for c in session.mock_calls if c[0] in ("_attach_resources", "_hide_alerts_in_headless_browser")] == [
        "_hide_alerts_in_headless_browser",
        "_attach_resources",
    ]
    session._hide_alerts_in_headless_browser.assert_called_once_with(browser)


def test_create_does_not_attach_given_backend_when_hiding_alerts_fails(backend, browser, protocol, session_class):
    session = session_class.return_value
    session._hide_alerts_in_headless_browser.side_effect = CartaTimeout("timeout")

    with pytest.raises(CartaTimeout):
        create(session_class, browser, backend=backend)

    # The session does not own the backend, so closing it later does not stop the backend.
    session._attach_resources.assert_not_called()
    browser._close_after_error.assert_called_once_with()
    backend.stop.assert_not_called()


def test_start_and_create_stops_backend_once_when_hiding_alerts_fails(backend, browser, protocol, session_class):
    session = session_class.return_value
    session._hide_alerts_in_headless_browser.side_effect = CartaTimeout("timeout")

    with pytest.raises(CartaTimeout):
        start_and_create(session_class, browser)

    session._attach_resources.assert_not_called()
    backend.stop.assert_called_once_with()


@pytest.mark.parametrize("launch", [create, start_and_create])
def test_missing_selenium_is_reported_before_anything_starts(mocker, browser, protocol, backend, session_class, launch):
    error = CartaBadSession("selenium is missing")
    browser._require_selenium.side_effect = error

    with pytest.raises(CartaBadSession) as raised:
        launch(session_class, browser)

    assert raised.value is error
    _launch.Backend.assert_not_called()
    _launch.Protocol.assert_not_called()
    browser._close_after_error.assert_not_called()


@pytest.mark.parametrize("error", ERRORS, ids=["error", "interrupt"])
@pytest.mark.parametrize("step, protocol_closed", [("backend start", False), ("protocol", False), ("validation", True)])
def test_start_and_interact_cleans_up_after_failed_step(
    mocker, backend, protocol, session_class, step, protocol_closed, error
):
    fail_at(step, error, mocker, backend, None, session_class)

    with pytest.raises(type(error)) as raised:
        start_and_interact(session_class)

    assert raised.value is error
    backend.stop.assert_called_once_with()
    assert protocol.close.called is protocol_closed
    session_class.return_value._attach_resources.assert_not_called()


@pytest.mark.parametrize(
    "attribute, expected, match",
    [
        ("frontend_url", CartaBadSession, "Could not parse CARTA frontend URL from backend output."),
        ("last_session_id", CartaBadSession, "Could not parse default CARTA session ID from backend output."),
    ],
)
def test_start_and_interact_stops_backend_when_output_cannot_be_parsed(
    backend, protocol, session_class, attribute, expected, match
):
    setattr(backend, attribute, None)

    with pytest.raises(expected, match=match):
        start_and_interact(session_class)

    backend.stop.assert_called_once_with()
    session_class.assert_not_called()


def test_start_and_interact_does_not_stop_exited_backend(backend, protocol, session_class):
    backend.start.return_value = False

    with pytest.raises(CartaBadSession, match="CARTA backend exited unexpectedly"):
        start_and_interact(session_class)

    backend.stop.assert_not_called()


def test_start_and_interact_assembles_session(mocker, backend, protocol, session_class):
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)
    token = BackendToken("user-token")

    result = _launch.start_and_interact(
        session_class, "carta", None, ("--verbosity", 5), token, 3, 4, 5, VersionMismatchAction.WARN
    )

    assert result is session_class.return_value
    _launch.Backend.assert_called_once_with(
        ("--enable_scripting", "--verbosity", 5),
        "carta",
        None,
        token,
        frontend_url_timeout=3,
        session_creation_timeout=4,
    )
    # The token given by the user is passed on, not the one parsed by the backend.
    protocol_class.assert_called_once_with("http://localhost:3000", token, debug_no_auth=False)
    session_class.assert_called_once_with(123, protocol)
    result._validate_session.assert_called_once_with(timeout=5, version_mismatch_action=VersionMismatchAction.WARN)
    result._attach_resources.assert_called_once_with(backend=backend)
    backend.stop.assert_not_called()


@pytest.mark.parametrize("error", ERRORS, ids=["error", "interrupt"])
def test_interact_closes_protocol_but_does_not_stop_given_backend(backend, protocol, session_class, error):
    session_class.return_value._validate_session.side_effect = error

    with pytest.raises(type(error)) as raised:
        interact(session_class, backend=backend)

    assert raised.value is error
    protocol.close.assert_called_once_with()
    backend.stop.assert_not_called()
    session_class.return_value._attach_resources.assert_not_called()


def test_interact_attaches_given_backend(backend, protocol, session_class):
    session = interact(session_class, backend=backend)

    session_class.assert_called_once_with(123, protocol)
    session._attach_resources.assert_called_once_with(backend=backend)


def test_document_parameters_fills_placeholders_with_indentation():
    def function():
        pass

    # Python 3.13 removes the common indentation of docstrings, so set one with indentation explicitly.
    function.__doc__ = (
        "Summary.\n\n    Parameters\n    ----------\n    <<remote_host>>\n    other : string\n        Not shared.\n"
    )
    description = _launch._PARAMETER_DOCS["remote_host"].splitlines()[1].strip()

    _launch._document_parameters(function)

    assert function.__doc__.splitlines()[4:8] == [
        "    remote_host : string, optional",
        "        " + description,
        "    other : string",
        "        Not shared.",
    ]


def test_document_parameters_rejects_unknown_placeholder():
    def function():
        """<<unknown>>"""

    with pytest.raises(KeyError):
        _launch._document_parameters(function)


@pytest.fixture
def environment(monkeypatch):
    def environment(**values):
        monkeypatch.setenv("CARTA_AUTH_TOKEN", "token of the server")
        for name in ("CARTA_PYTHON_URL", "CARTA_PYTHON_SESSION_ID", "CARTA_PYTHON_TOKEN"):
            monkeypatch.delenv(name, raising=False)
        for name, value in values.items():
            monkeypatch.setenv(f"CARTA_PYTHON_{name}", value)

    return environment


def test_from_env(mocker, environment):
    interact = mocker.patch("carta._launch.interact")
    environment(URL="http://localhost:3000 ", SESSION_ID="123", TOKEN="abc")
    assert Session.from_env(connection_check_timeout=4, version_mismatch_action="warn") is interact.return_value
    cls, url, session_id, token, debug_no_auth, backend, timeout, action = interact.call_args.args
    assert (cls, url, session_id, token.string) == (Session, "http://localhost:3000", 123, "abc")
    assert (debug_no_auth, backend, timeout, action) == (False, None, 4, "warn")


@pytest.mark.parametrize("values", [{}, {"TOKEN": " "}])
def test_from_env_leaves_the_token_to_the_url_or_the_login(mocker, environment, values):
    interact = mocker.patch("carta._launch.interact")
    environment(URL="http://localhost:3000/?token=abc", SESSION_ID="123", **values)
    Session.from_env()
    assert interact.call_args.args[3] is None


@pytest.mark.parametrize(
    "values, match",
    [
        ({}, "CARTA_PYTHON_URL and CARTA_PYTHON_SESSION_ID are not set"),
        ({"URL": "http://localhost:3000", "SESSION_ID": ""}, "connect: CARTA_PYTHON_SESSION_ID is not set"),
        ({"SESSION_ID": "123"}, "connect: CARTA_PYTHON_URL is not set"),
        ({"URL": "http://localhost:3000", "SESSION_ID": "abc"}, "CARTA_PYTHON_SESSION_ID must be a session ID"),
    ],
)
def test_from_env_without_a_session(environment, values, match):
    environment(TOKEN="secret", **values)
    with pytest.raises(CartaBadSession, match=match) as e:
        Session.from_env()
    assert "secret" not in str(e.value)
