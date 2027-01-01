import base64
import contextlib
import http.server
import json
import logging
import threading
import time

import pytest
import requests

from carta import auth
from carta.protocol import Protocol
from carta.token import BackendToken, ControllerToken
from carta.util import (
    CartaActionFailed,
    CartaBadRequest,
    CartaBadResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaConnectionError,
    CartaMissingResponse,
    CartaRequestFailed,
    CartaTimeout,
)

FRONTEND_URL = "http://localhost:3000"


def controller_token(**claims):
    """Make an unsigned JWT. Protocol treats controller tokens as opaque strings."""
    claims = {"exp": int(time.time()) + 3600, "username": "user", **claims}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return ControllerToken(f"header.{payload}.signature")


def access_response(access_token="access-token", expires_in=None, cookie=None, cookie_expires=None, **extra):
    data = {"access_token": access_token, "token_type": "bearer", **extra}
    if expires_in is not None:
        data["expires_in"] = expires_in
    response = json_response(data)
    if cookie is not None:
        response.cookies.set("Refresh-Token", cookie, expires=cookie_expires)
    return response


def json_response(data, status_code=200):
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(data).encode()
    return response


def text_response(text, status_code=200):
    response = requests.Response()
    response.status_code = status_code
    response._content = text.encode()
    return response


@pytest.fixture
def requests_session_class(mocker):
    """A mock of the requests.Session class used by Protocol objects."""
    return mocker.patch("carta.protocol.requests.Session")


@pytest.fixture
def requests_session(requests_session_class):
    """The mock requests.Session created by Protocol objects."""
    return requests_session_class.return_value


@pytest.fixture
def requests_post(mocker):
    """The module-level requests.post, which Protocol instances should not use."""
    return mocker.patch("carta.protocol.requests.post")


def test_requests_go_through_one_session(requests_session_class, requests_session, requests_post):
    scripting_token = controller_token(scripting=True)
    requests_session.post.side_effect = [
        json_response({"access_token": scripting_token.string}),
        json_response({"success": True}),
        json_response({"success": True}),
    ]

    protocol = Protocol(FRONTEND_URL, controller_token(refresh=True))
    protocol.request_scripting_action(1, "first.action")
    protocol.request_scripting_action(1, "second.action", timeout=5)

    requests_session_class.assert_called_once_with()
    requests_post.assert_not_called()
    urls = [c.kwargs["url"] for c in requests_session.post.call_args_list]
    assert urls == [
        FRONTEND_URL + Protocol.SCRIPTING_TOKEN_PATH,
        FRONTEND_URL + Protocol.ACTION_PATH,
        FRONTEND_URL + Protocol.ACTION_PATH,
    ]
    assert [c.kwargs.get("timeout") for c in requests_session.post.call_args_list] == [30, 10, 5]
    action_headers = requests_session.post.call_args_list[1].kwargs["headers"]
    assert action_headers == {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {scripting_token.string}",
    }


def test_close_closes_session(requests_session):
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    protocol.close()

    requests_session.close.assert_called_once_with()


@pytest.mark.parametrize(
    "token",
    [
        "not a token object",
        None,
    ],
    ids=["unrecognised", "missing"],
)
def test_init_failure_closes_session(requests_session, token):
    with pytest.raises(CartaBadToken):
        Protocol(FRONTEND_URL, token)

    requests_session.close.assert_called_once_with()


def test_domain_error_hides_token():
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))
    protocol.frontend_url = "/carta?token=secret"

    with pytest.raises(CartaBadUrl) as e:
        protocol.domain

    assert "secret" not in str(e.value)
    assert "/carta?token=<redacted>" in str(e.value)


def test_close_twice():
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    protocol.close()
    protocol.close()


class _CookieHandler(http.server.BaseHTTPRequestHandler):
    """Answer every request with a cookie, and record the client address and Cookie header of each request."""

    # Keep connections open between requests, so that connection reuse can be checked.
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.server.client_addresses.append(self.client_address)
        self.server.cookie_headers.append(self.headers.get("Cookie"))
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"success": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "server-cookie=1; Path=/")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def cookie_server(monkeypatch):
    # Send the local requests directly, even if a proxy is configured
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _CookieHandler)
    server.client_addresses = []
    server.cookie_headers = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_requests_do_not_send_cookies_from_earlier_responses(cookie_server):
    host, port = cookie_server.server_address
    protocol = Protocol(f"http://{host}:{port}", BackendToken("token"))

    protocol.request_scripting_action(1, "first.action")
    protocol.request_scripting_action(1, "second.action")
    protocol.close()

    assert cookie_server.cookie_headers == [None, None]


def test_requests_after_close_use_a_new_connection(cookie_server):
    host, port = cookie_server.server_address
    protocol = Protocol(f"http://{host}:{port}", BackendToken("token"))

    protocol.request_scripting_action(1, "first.action")
    protocol.request_scripting_action(1, "second.action")
    protocol.close()
    protocol.request_scripting_action(1, "third.action")
    protocol.close()

    first, second, third = cookie_server.client_addresses
    assert first == second
    assert third != first


def test_refresh_token_response_without_cookie(mocker, requests_post):
    mocker.patch("carta.auth.requests.get", return_value=json_response({}, 404))
    mocker.patch("carta.protocol.getpass.getpass", return_value="password")
    requests_post.return_value = text_response("not json")

    with pytest.warns(DeprecationWarning, match="request_refresh_token is deprecated"):
        with pytest.raises(CartaBadResponse) as e:
            Protocol.request_refresh_token(FRONTEND_URL, "user")

    assert "did not receive a response with the expected cookie" in str(e.value)


def test_request_refresh_token_is_deprecated_and_saves_the_login(mocker, requests_post, tmp_path):
    mocker.patch("carta.auth.requests.get", return_value=json_response({}, 404))
    mocker.patch("carta.protocol.getpass.getpass", return_value="password")
    response = json_response({"access_token": "access"})
    response.cookies.set("Refresh-Token", "login-cookie")
    requests_post.return_value = response
    path = tmp_path / "token"

    with pytest.warns(DeprecationWarning):
        token = Protocol.request_refresh_token(FRONTEND_URL + "/", "user", str(path))

    assert token.string == "login-cookie"
    assert path.read_text() == "login-cookie"
    assert requests_post.call_args.kwargs["url"] == FRONTEND_URL + "/api/auth/login"
    assert json.loads(requests_post.call_args.kwargs["data"]) == {"username": "user", "password": "password"}


def test_scripting_token_response_not_json(requests_session):
    requests_session.post.return_value = text_response("not json")

    with pytest.raises(CartaBadResponse) as e:
        Protocol(FRONTEND_URL, controller_token(refresh=True))

    assert "Request for a controller access token received a response which could not be decoded." in str(e.value)
    requests_session.close.assert_called_once_with()


def test_action_response_not_json(requests_session):
    requests_session.post.return_value = text_response("not json")
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaBadResponse) as e:
        protocol.request_scripting_action(1, "some.action")

    assert "CARTA scripting action some.action called with parameters () received a response" in str(e.value)


@pytest.mark.parametrize(
    "error,exception_class,builtin_class",
    [
        (requests.exceptions.ReadTimeout("read timed out"), CartaTimeout, TimeoutError),
        (requests.exceptions.ConnectTimeout("connect timed out"), CartaTimeout, TimeoutError),
        (requests.exceptions.ConnectionError("refused"), CartaConnectionError, ConnectionError),
        (requests.exceptions.InvalidURL("bad url"), CartaBadRequest, None),
    ],
)
def test_action_request_errors_are_classified(requests_session, error, exception_class, builtin_class):
    requests_session.post.side_effect = error
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(exception_class) as e:
        protocol.request_scripting_action(1, "some.action", timeout=3)

    if builtin_class is not None:
        assert isinstance(e.value, builtin_class)
    assert e.value.__cause__ is error


def test_action_timeout_message_names_the_timeout(requests_session):
    requests_session.post.side_effect = requests.exceptions.ReadTimeout("read timed out")
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaTimeout) as e:
        protocol.request_scripting_action(1, "some.action", 5, timeout=3)

    message = str(e.value)
    assert message.startswith(
        "CARTA scripting action some.action called with parameters (5,) did not finish within 3 seconds."
    )
    assert "session.default_timeout" in message


def test_scripting_token_request_timeout(requests_session):
    requests_session.post.side_effect = requests.exceptions.ReadTimeout("read timed out")

    with pytest.raises(CartaTimeout, match="Request for a controller access token did not finish") as e:
        Protocol(FRONTEND_URL, controller_token(refresh=True))
    assert "default_timeout" not in str(e.value)


def test_refresh_token_request_connection_error(mocker, requests_post):
    mocker.patch("carta.protocol.getpass.getpass", return_value="password")
    requests_post.side_effect = requests.exceptions.ConnectionError("refused")

    with pytest.warns(DeprecationWarning):
        with pytest.raises(CartaConnectionError, match="Login with a username and password failed: could not connect"):
            Protocol.request_refresh_token(FRONTEND_URL, "user")


def test_action_failure_has_structured_fields(requests_session):
    requests_session.post.return_value = json_response({"success": False, "message": "Missing target object"})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "activeFrame.setZoom", 2, True)

    assert e.value.path == "activeFrame.setZoom"
    assert e.value.parameters == (2, True)
    assert e.value.frontend_message == "Missing target object"
    assert e.value.code is None
    assert str(e.value) == (
        "CARTA scripting action activeFrame.setZoom called with parameters (2, True) failed: Missing target object"
    )


def test_action_failure_keeps_frontend_code(requests_session):
    requests_session.post.return_value = json_response(
        {"success": False, "message": "Busy", "code": "ERROR_INVALID_REQUEST"}
    )
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert e.value.path == "doSomething"
    assert e.value.code == "ERROR_INVALID_REQUEST"


def test_action_failure_without_message(requests_session):
    requests_session.post.return_value = json_response({"success": False})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert e.value.frontend_message is None
    assert str(e.value).endswith("failed: No error message received.")


def test_action_failure_with_a_message_which_is_not_a_string(requests_session):
    requests_session.post.return_value = json_response({"success": False, "message": {"error": "Busy"}})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert e.value.frontend_message == "{'error': 'Busy'}"


@pytest.mark.parametrize(
    "data",
    [
        [],
        ["success"],
        "success",
        None,
        1,
        {},
        {"message": "Busy"},
        {"success": None},
        {"success": "false"},
        {"success": 0},
    ],
)
def test_action_with_a_malformed_response(requests_session, data):
    requests_session.post.return_value = json_response(data)
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaBadResponse, match="not an object with a boolean success field"):
        protocol.request_scripting_action(1, "doSomething")


def test_action_success_without_response(requests_session):
    requests_session.post.return_value = json_response({"success": True})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    assert protocol.request_scripting_action(1, "doSomething") is None
    with pytest.raises(CartaMissingResponse):
        protocol.request_scripting_action(1, "doSomething", response_expected=True)


@pytest.mark.parametrize("success", [True, False])
def test_action_notes_are_logged(requests_session, caplog, success):
    requests_session.post.return_value = json_response(
        {"success": success, "message": "Busy", "notes": ["The beam is not known.", "The range was cut."]}
    )
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with caplog.at_level("WARNING", logger="carta_scripting"):
        with contextlib.nullcontext() if success else pytest.raises(CartaActionFailed):
            protocol.request_scripting_action(1, "doSomething")

    assert [r.getMessage() for r in caplog.records] == [
        "doSomething: The beam is not known.",
        "doSomething: The range was cut.",
    ]


def test_scripting_disabled_suggests_option_for_backend(requests_session):
    requests_session.post.return_value = text_response("", status_code=501)
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaRequestFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert e.value.status_code == 501
    assert "Scripting is not enabled in the backend." in str(e.value)
    assert "--enable_scripting" in str(e.value)


def test_scripting_disabled_suggests_administrator_for_controller(requests_session):
    scripting_token = controller_token(scripting=True)
    requests_session.post.side_effect = [
        json_response({"access_token": scripting_token.string}),
        text_response("", status_code=501),
    ]
    protocol = Protocol(FRONTEND_URL, controller_token(refresh=True))

    with pytest.raises(CartaRequestFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert "Ask the administrator of the CARTA controller to enable scripting" in str(e.value)
    assert "--enable_scripting" not in str(e.value)


def test_action_calls_are_logged_at_info_without_tokens(requests_session, caplog):
    requests_session.post.return_value = json_response({"success": True})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with caplog.at_level(logging.INFO, logger="carta_scripting"):
        protocol.request_scripting_action(1, "openFile", "http://host/?token=secret", "token=other")

    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert messages == ["Calling openFile with parameters ('http://host/?token=<redacted>', 'token=<redacted>')"]


def test_action_failure_parameters_have_tokens_removed(requests_session):
    requests_session.post.return_value = json_response({"success": False, "message": "failed"})
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "openFile", "http://host/?token=secret", "x token=other")

    assert e.value.parameters == ("http://host/?token=<redacted>", "x token=<redacted>")
    assert "secret" not in str(e.value) and "other" not in str(e.value)


# Controller logins


def test_controller_login_is_sent_as_cookie(requests_session):
    requests_session.post.return_value = access_response()

    Protocol(FRONTEND_URL, ControllerToken("opaque-login"))

    call = requests_session.post.call_args
    assert call.kwargs["url"] == FRONTEND_URL + "/api/auth/refresh"
    assert call.kwargs["headers"]["Cookie"] == "Refresh-Token=opaque-login"
    assert json.loads(call.kwargs["data"]) == {"scripting": True}


@pytest.mark.parametrize(
    "url, secure",
    [("http://localhost:8001", False), ("https://carta.example.org:8443/carta", True)],
)
def test_controller_login_cookie_for_the_browser(requests_session, url, secure):
    requests_session.post.return_value = access_response()
    requests_session.get.return_value = json_response(
        {"apiAddress": "/carta/api", "tokenRefreshAddress": "/carta/api/auth/refresh"}
    )

    cookie = Protocol(url, ControllerToken("opaque-login")).cookie()

    # Without a domain the cookie belongs to the page's host; a domain with a port would be refused by the browser.
    assert "domain" not in cookie
    assert cookie["path"] == "/carta/api/auth/refresh"
    assert cookie["secure"] is secure
    assert cookie["value"] == "opaque-login"


def test_stored_login_is_used_without_a_token(requests_session):
    auth._save_login(FRONTEND_URL, "stored-login")
    requests_session.post.side_effect = [access_response("access"), json_response({"success": True})]

    protocol = Protocol(FRONTEND_URL + "/")
    protocol.request_scripting_action(1, "some.action")

    assert protocol.controller_auth
    assert protocol.refresh_token.string == "stored-login"
    first, second = requests_session.post.call_args_list
    assert first.kwargs["headers"]["Cookie"] == "Refresh-Token=stored-login"
    assert second.kwargs["headers"]["Authorization"] == "Bearer access"


def test_stored_login_for_another_controller_is_not_used(requests_session):
    auth._save_login("https://other.example.org", "stored-login")

    with pytest.raises(CartaBadToken, match="carta.auth.login"):
        Protocol(FRONTEND_URL)

    requests_session.post.assert_not_called()


def test_login_in_the_environment_is_not_used(requests_session, monkeypatch):
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", "environment-login")

    with pytest.raises(CartaBadToken, match="carta.auth.login"):
        Protocol(FRONTEND_URL)

    requests_session.post.assert_not_called()


def test_token_in_url_takes_precedence_over_stored_login(requests_session):
    auth._save_login(FRONTEND_URL, "stored-login")

    protocol = Protocol(FRONTEND_URL + "/?token=backend")

    assert protocol.backend_auth
    assert protocol.backend_token.string == "backend"


def test_updated_cookie_replaces_the_stored_login(requests_session):
    auth._save_login(FRONTEND_URL, "stored-login")
    requests_session.post.return_value = access_response(cookie="updated-login", cookie_expires=4102444800)

    protocol = Protocol(FRONTEND_URL)

    assert protocol.refresh_token.string == "updated-login"
    assert auth._find_login(FRONTEND_URL).string == "updated-login"
    assert auth._read_store()[FRONTEND_URL]["expires"] == 4102444800


def test_updated_cookie_for_an_explicit_token_is_not_stored(requests_session):
    requests_session.post.return_value = access_response(cookie="updated-login")

    protocol = Protocol(FRONTEND_URL, ControllerToken("explicit-login"))

    assert protocol.refresh_token.string == "updated-login"
    assert auth._read_store() == {}


def test_access_token_is_renewed_before_it_expires(requests_session, mocker):
    clock = mocker.patch("carta.protocol.time.monotonic", return_value=1000.0)
    requests_session.post.side_effect = [
        access_response("first", expires_in=300),
        json_response({"success": True}),
        access_response("second", expires_in=300),
        json_response({"success": True}),
    ]
    protocol = Protocol(FRONTEND_URL, ControllerToken("login"))

    clock.return_value = 1200.0
    protocol.request_scripting_action(1, "first.action")
    clock.return_value = 1271.0
    protocol.request_scripting_action(1, "second.action")

    calls = requests_session.post.call_args_list
    assert [c.kwargs["url"] for c in calls] == [
        FRONTEND_URL + Protocol.SCRIPTING_TOKEN_PATH,
        FRONTEND_URL + Protocol.ACTION_PATH,
        FRONTEND_URL + Protocol.SCRIPTING_TOKEN_PATH,
        FRONTEND_URL + Protocol.ACTION_PATH,
    ]
    assert calls[1].kwargs["headers"]["Authorization"] == "Bearer first"
    assert calls[3].kwargs["headers"]["Authorization"] == "Bearer second"


@pytest.mark.parametrize("status_code", [401, 403])
def test_refused_access_token_is_renewed_once(requests_session, status_code):
    requests_session.post.side_effect = [
        access_response("first"),
        text_response("", status_code=status_code),
        access_response("second"),
        json_response({"success": True, "response": 5}),
    ]
    protocol = Protocol(FRONTEND_URL, ControllerToken("login"))

    assert protocol.request_scripting_action(1, "some.action", response_expected=True) == 5

    calls = requests_session.post.call_args_list
    assert calls[1].kwargs["headers"]["Authorization"] == "Bearer first"
    assert calls[3].kwargs["headers"]["Authorization"] == "Bearer second"


@pytest.mark.parametrize(
    "code, message",
    [
        ("scripting_disabled", "scripting is not enabled on this controller"),
        ("scripting_not_permitted", "Turn it on in the controller's dashboard"),
    ],
)
def test_scripting_refused_by_the_controller_is_not_renewed(requests_session, code, message):
    requests_session.post.side_effect = [
        access_response("first"),
        json_response({"status": "error", "code": code, "message": "Scripting is off"}, 403),
    ]
    protocol = Protocol(FRONTEND_URL, ControllerToken("login"))

    with pytest.raises(CartaRequestFailed, match=message) as e:
        protocol.request_scripting_action(1, "some.action")

    assert e.value.status_code == 403
    assert requests_session.post.call_count == 2


@pytest.mark.parametrize("code", ["token_expired", "token_invalid"])
def test_expired_access_token_code_is_renewed(requests_session, code):
    requests_session.post.side_effect = [
        access_response("first"),
        json_response({"status": "error", "code": code, "message": "Token has expired"}, 401),
        access_response("second"),
        json_response({"success": True, "response": 5}),
    ]
    protocol = Protocol(FRONTEND_URL, ControllerToken("login"))

    assert protocol.request_scripting_action(1, "some.action", response_expected=True) == 5


def test_access_token_refused_twice_raises(requests_session):
    requests_session.post.side_effect = [
        access_response("first"),
        text_response("", status_code=403),
        access_response("second"),
        text_response("", status_code=403),
    ]
    protocol = Protocol(FRONTEND_URL, ControllerToken("login"))

    with pytest.raises(CartaRequestFailed) as e:
        protocol.request_scripting_action(1, "some.action")

    assert e.value.status_code == 403
    assert requests_session.post.call_count == 4


def test_backend_403_is_not_retried(requests_session):
    requests_session.post.return_value = text_response("", status_code=403)
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaRequestFailed):
        protocol.request_scripting_action(1, "some.action")

    assert requests_session.post.call_count == 1


@pytest.mark.parametrize("status_code", [400, 401, 403])
def test_refused_login_raises_bad_token_without_the_login(requests_session, status_code):
    requests_session.post.return_value = json_response({"message": "Invalid refresh token"}, status_code)

    with pytest.raises(CartaBadToken) as e:
        Protocol(FRONTEND_URL, ControllerToken("secret-login"))

    assert "secret-login" not in str(e.value)
    assert "carta.auth.login('http://localhost:3000')" in str(e.value)
    requests_session.close.assert_called_once_with()


def test_scripting_disabled_on_controller(requests_session):
    requests_session.post.return_value = json_response(
        {"statusCode": 500, "message": "Scripting access not enabled for this server"}, 500
    )

    with pytest.raises(CartaRequestFailed) as e:
        Protocol(FRONTEND_URL, ControllerToken("login"))

    assert e.value.status_code == 500
    # The message says what to do, because the session check shows it as the reason.
    assert e.value.backend_message.startswith("Scripting is not enabled on this controller")
    assert "scripting is not enabled on this controller" in str(e.value)


@pytest.mark.parametrize("token, follows", [(BackendToken("abc"), True), (controller_token(), False)])
def test_a_controller_request_is_not_sent_to_another_host(requests_session, token, follows):
    requests_session.post.side_effect = [
        *([] if follows else [access_response()]),
        json_response({"success": True}),
    ]
    protocol = Protocol(FRONTEND_URL, token)
    protocol.request_scripting_action(1, "path.action")
    assert requests_session.post.call_args.kwargs["allow_redirects"] is follows


@pytest.mark.parametrize(
    "status_code, code, reason, message",
    [
        (404, "ERROR_CANCELLED", None, "The frontend of session 1 has gone without an answer."),
        (503, "ERROR_INTERNAL", "too_many_requests", "The request is refused."),
    ],
)
def test_the_reason_of_the_backend_is_kept(requests_session, status_code, code, reason, message):
    answer = {"success": False, "message": message, "code": code, **({"reason": reason} if reason else {})}
    requests_session.post.return_value = json_response(answer, status_code=status_code)
    with pytest.raises(CartaRequestFailed) as e:
        Protocol(FRONTEND_URL, BackendToken("token")).request_scripting_action(1, "doSomething")
    assert (e.value.status_code, e.value.code, e.value.reason) == (status_code, code, reason)
    assert message in str(e.value) and "No session with ID" not in str(e.value) and "Verify" not in str(e.value)
