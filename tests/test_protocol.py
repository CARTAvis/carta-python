import base64
import http.server
import json
import threading
import time

import pytest
import requests

from carta.protocol import Protocol
from carta.token import BackendToken, ControllerToken
from carta.util import CartaBadResponse, CartaBadToken, CartaBadUrl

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
