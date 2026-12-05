import pytest

from carta.error_messages import _redact_url, format_session_validation_error
from carta.util import CartaRequestFailed


@pytest.mark.parametrize(
    "uri, expected",
    [
        (None, None),
        ("http://localhost:3002/", "http://localhost:3002/"),
        ("http://localhost:3002/?token=abc", "http://localhost:3002/?token=<redacted>"),
        ("http://localhost:3002/?a=1&TOKEN=abc&b=x%20y", "http://localhost:3002/?a=1&TOKEN=<redacted>&b=x%20y"),
        ("http://h/?access_token=abc;token=def", "http://h/?access_token=<redacted>;token=<redacted>"),
        ("http://h/?mytoken=abc", "http://h/?mytoken=abc"),
        ("http://user:secret@h:3002/?token=abc", "http://<redacted>@h:3002/?token=<redacted>"),
        ("http://h/#token=abc", "http://h/#token=<redacted>"),
    ],
)
def test_redact_url(uri, expected):
    assert _redact_url(uri) == expected


def test_session_validation_error_redacts_endpoint():
    error = CartaRequestFailed("failed", status_code=403, backend_message="Forbidden")

    message = format_session_validation_error(session_id=1, uri="http://h:3002/?token=secret", timeout=10, error=error)

    assert "secret" not in message
    assert "Endpoint: 'http://h:3002/?token=<redacted>'" in message


@pytest.mark.parametrize(
    "value,expected",
    [
        ("token=abc", "token=<redacted>"),
        ("?token=abc", "?token=<redacted>"),
        ("x token=abc y", "x token=<redacted> y"),
        ("a=1&access_token=abc", "a=1&access_token=<redacted>"),
        ("mytoken=abc", "mytoken=abc"),
        (["token=abc", {"k": "token=def"}], ["token=<redacted>", {"k": "token=<redacted>"}]),
        (
            {"token": "abc", "Access_Token": "def", "k": 1},
            {"token": "<redacted>", "Access_Token": "<redacted>", "k": 1},
        ),
        ("http://host/ token=abc", "http://host/ token=<redacted>"),
        (5, 5),
    ],
)
def test_redact_parameters(value, expected):
    from carta.error_messages import _redact_parameters

    assert _redact_parameters(value) == expected


@pytest.mark.parametrize(
    "controller,expected,unexpected",
    [
        (False, "--enable_scripting", "administrator"),
        (True, "administrator", "--enable_scripting"),
    ],
)
def test_session_validation_error_501_depends_on_controller(controller, expected, unexpected):
    error = CartaRequestFailed("failed", status_code=501, backend_message="Scripting is not enabled in the backend.")

    message = format_session_validation_error(
        session_id=1, uri="http://h:3002/", timeout=10, error=error, controller=controller
    )

    assert expected in message
    assert unexpected not in message


@pytest.mark.parametrize(
    "value", ["http://[2001:db8::1/data?token=abc", "see://[1] token=abc", "http://example.com／path token=abc"]
)
def test_redact_parameters_with_urls_which_cannot_be_parsed(value):
    from carta.error_messages import _redact_parameters

    redacted = _redact_parameters(value)
    assert "abc" not in redacted
    assert "token=<redacted>" in redacted


def test_redact_parameters_removes_user_information_from_urls_which_cannot_be_parsed():
    from carta.error_messages import _redact_parameters

    redacted = _redact_parameters("http://user:secret@[2001:db8::1/data")
    assert "secret" not in redacted
    assert redacted == "http://<redacted>@[2001:db8::1/data"
    assert _redact_parameters("http://user:p@ss@[2001:db8::1/data") == "http://<redacted>@[2001:db8::1/data"


def test_redact_parameters_removes_user_information_from_urls_inside_text():
    from carta.error_messages import _redact_parameters

    assert _redact_parameters("see http://user:secret@example.org/x") == "see http://<redacted>@example.org/x"
    assert _redact_parameters("see http://u:p@[::1/x") == "see http://<redacted>@[::1/x"
    assert _redact_parameters("http://example.org/a@b?x=@y") == "http://example.org/a@b?x=@y"


@pytest.mark.parametrize(
    "code, advice",
    [
        ("scripting_not_permitted", "Turn it on in the controller's dashboard"),
        ("scripting_disabled", "If the controller's dashboard has a setting to allow scripting"),
    ],
)
def test_session_validation_error_keeps_the_controller_refusal(requests_session_factory, code, advice):
    # The first request of Session.interact and Session.create is the session check, so its error must keep the advice.
    from carta.protocol import Protocol
    from carta.token import ControllerToken

    session = requests_session_factory(code)
    protocol = Protocol("https://carta.example.org/frontend", ControllerToken("login"))
    with pytest.raises(CartaRequestFailed) as e:
        protocol.request_scripting_action(1, "fetchParameter", response_expected=True)

    message = format_session_validation_error(
        session_id=1, uri="https://carta.example.org/frontend", timeout=10, error=e.value, controller=True
    )

    assert "Reason: Scripting is not" in message
    assert advice in message
    assert "Check the CARTA token" not in message
    assert session.post.call_count == 2


@pytest.fixture
def requests_session_factory(mocker):
    def make(code):
        def response(status, data):
            r = mocker.Mock(status_code=status, headers={}, cookies=[])
            r.json.return_value = data
            r.text = str(data)
            return r

        session = mocker.Mock()
        session.post.side_effect = [
            response(200, {"access_token": "access", "expires_in": 900}),
            response(403, {"status": "error", "code": code, "message": "Scripting is off"}),
        ]
        session.get.return_value = response(404, {})
        mocker.patch("carta.protocol.requests.Session", return_value=session)
        return session

    return make


@pytest.mark.parametrize("status_code", [401, 403])
def test_session_validation_error_suggests_checking_the_token(status_code):
    error = CartaRequestFailed("failed", status_code=status_code, backend_message="Could not authenticate.")

    message = format_session_validation_error(session_id=1, uri="http://h:3002/", timeout=10, error=error)

    assert "Check the CARTA token and authentication settings." in message
