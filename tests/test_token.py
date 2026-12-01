import base64
import datetime
import json
import os
import stat

import pytest

from carta.token import BackendToken, ControllerToken, _url_for_display
from carta.util import CartaBadToken, CartaBadUrl


def make_jwt(payload):
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"header.{encoded}.signature"


def file_mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.mark.parametrize(
    "username, character",
    [
        ("bob>>", "-"),
        ("bob??", "_"),
    ],
)
def test_controller_token_decodes_base64url_payload(username, character):
    string = make_jwt({"username": username, "exp": 4102444800})
    assert character in string.split(".")[1]

    token = ControllerToken(string)

    assert token.username == username
    assert token.expires == datetime.datetime.fromtimestamp(4102444800)


@pytest.mark.parametrize("username", ["alice", "bob>>", "bob??"])
def test_controller_token_decodes_padded_standard_base64_payload(username):
    payload = {"username": username, "exp": 4102444800}
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    assert encoded.endswith("=")
    assert "-" not in encoded and "_" not in encoded

    token = ControllerToken(f"header.{encoded}.signature")

    assert token.username == username
    assert token.expires == datetime.datetime.fromtimestamp(4102444800)


@pytest.mark.parametrize(
    "claims, refresh, scripting",
    [
        ({}, False, False),
        ({"refresh": True}, True, False),
        ({"scripting": True}, False, True),
        ({"refresh": False, "scripting": False}, False, False),
    ],
)
def test_controller_token_refresh_and_scripting_flags(claims, refresh, scripting):
    token = ControllerToken(make_jwt({"username": "bob", "exp": 4102444800, **claims}))

    assert token.refresh is refresh
    assert token.scripting is scripting


def test_controller_token_failed_decode_sets_no_values():
    token = ControllerToken(make_jwt({"exp": 4102444800}))

    with pytest.raises(CartaBadToken):
        token.username
    # A second property must not return a value left over from the failed decode
    with pytest.raises(CartaBadToken):
        token.expires


def test_controller_token_decode_error_does_not_include_token_string():
    string = "header.not-a-valid-payload.signature"

    with pytest.raises(CartaBadToken) as error:
        ControllerToken(string).username

    assert string not in str(error.value)
    assert "not-a-valid-payload" not in str(error.value)
    message = str(error.value)
    assert message.startswith("The token string cannot be converted to a controller token: ")
    assert error.value.__cause__ is not None
    assert message.endswith(str(error.value.__cause__))
    assert str(error.value.__cause__)


@pytest.mark.parametrize(
    "url",
    [
        "localhost:3000/?token=token-value-123",
        "localhost:3000/#/?token=token-value-123",
        "localhost:3000/?x=1?token=token-value-123",
        "localhost:3000/?a=1&%74oken=token-value-123",
        "user:token-value-123@localhost:3000/",
        "token=token-value-123",
        "http://user:token-value-123\uff0f@localhost:3000/",
        "http://user:token-value-123@[::1/",
    ],
)
def test_backend_token_url_error_does_not_include_url(url):
    with pytest.raises(CartaBadUrl) as error:
        BackendToken.split_token_from_url(url)

    message = str(error.value)
    assert "token-value-123" not in message
    assert "Could not parse the frontend URL" in message
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


@pytest.mark.parametrize(
    "url, expected",
    [
        ("http://localhost:3000", "http://localhost:3000"),
        ("http://localhost:3000/?token=token-value-123", "http://localhost:3000/"),
        ("https://user:token-value-123@example.org:8000/carta/;token=x#/?token=y", "https://example.org:8000/carta/"),
        ("http://[::1]:3000/path?a=1", "http://[::1]:3000/path"),
        ("localhost:3000/?token=token-value-123", None),
        ("http://user:token-value-123\uff0f@localhost:3000/", None),
        ("http://user:token-value-123@/", None),
    ],
)
def test_url_for_display_leaves_out_user_information_and_query(url, expected):
    assert _url_for_display(url) == expected


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_controller_token_save_creates_owner_only_file(tmp_path):
    path = tmp_path / "token"

    ControllerToken(" abc.def.ghi\n").save(str(path))

    assert path.read_text() == "abc.def.ghi"
    assert file_mode(path) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_controller_token_save_restricts_existing_file(tmp_path):
    path = tmp_path / "token"
    path.write_text("an older and longer token string")
    os.chmod(path, 0o644)

    ControllerToken("abc.def.ghi").save(str(path))

    assert path.read_text() == "abc.def.ghi"
    assert file_mode(path) == 0o600


def test_controller_token_save_writes_when_permissions_cannot_be_set(tmp_path, mocker, caplog):
    path = tmp_path / "token"
    path.write_text("an older and longer token string")
    mocker.patch("carta.token.os.fchmod", side_effect=PermissionError("not permitted"), create=True)
    mocker.patch("carta.token.os.chmod", side_effect=PermissionError("not permitted"))

    with caplog.at_level("WARNING", logger="carta_scripting"):
        ControllerToken("abc.def.ghi").save(str(path))

    assert path.read_text() == "abc.def.ghi"
    assert "Could not change the permissions" in caplog.text


@pytest.mark.skipif(not os.path.exists("/dev/null"), reason="needs /dev/null")
def test_controller_token_save_to_device_file(mocker):
    fchmod = mocker.patch("carta.token.os.fchmod", create=True)
    chmod = mocker.patch("carta.token.os.chmod")

    ControllerToken("abc.def.ghi").save("/dev/null")

    fchmod.assert_not_called()
    chmod.assert_not_called()
