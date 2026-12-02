import base64
import http.server
import json
import logging
import threading
import time

import pytest
import requests

from carta.protocol import Protocol
from carta.token import BackendToken, ControllerToken
from carta.util import (
    CartaActionFailed,
    CartaBadRequest,
    CartaBadResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaConnectionError,
    CartaRequestFailed,
    CartaTimeout,
)

FRONTEND_URL = "http://localhost:3000"


def controller_token(**claims):
    """Make an unsigned JWT that ControllerToken can decode."""
    claims = {"exp": int(time.time()) + 3600, "username": "user", **claims}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return ControllerToken(f"header.{payload}.signature")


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
    assert [c.kwargs.get("timeout") for c in requests_session.post.call_args_list] == [None, 10, 5]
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
        controller_token(refresh=True, exp=int(time.time()) - 3600),
    ],
    ids=["unrecognised", "missing", "expired"],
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


def test_refresh_token_response_not_json(mocker, requests_post):
    mocker.patch("carta.protocol.getpass.getpass", return_value="password")
    requests_post.return_value = text_response("not json")

    with pytest.raises(CartaBadResponse) as e:
        Protocol.request_refresh_token(FRONTEND_URL, "user")

    assert "Request for refresh token received a response which could not be decoded." in str(e.value)


def test_scripting_token_response_not_json(requests_session):
    requests_session.post.return_value = text_response("not json")

    with pytest.raises(CartaBadResponse) as e:
        Protocol(FRONTEND_URL, controller_token(refresh=True))

    assert "Request for scripting token received a response which could not be decoded." in str(e.value)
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

    with pytest.raises(CartaTimeout, match="Request for scripting token did not finish") as e:
        Protocol(FRONTEND_URL, controller_token(refresh=True))
    assert "default_timeout" not in str(e.value)


def test_refresh_token_request_connection_error(mocker, requests_post):
    mocker.patch("carta.protocol.getpass.getpass", return_value="password")
    requests_post.side_effect = requests.exceptions.ConnectionError("refused")

    with pytest.raises(CartaConnectionError, match="Request for refresh token failed: could not connect"):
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
        {"success": False, "message": "Busy", "code": "ANIMATION_RUNNING"}
    )
    protocol = Protocol(FRONTEND_URL, BackendToken("token"))

    with pytest.raises(CartaActionFailed) as e:
        protocol.request_scripting_action(1, "doSomething")

    assert e.value.path == "doSomething"
    assert e.value.code == "ANIMATION_RUNNING"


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
