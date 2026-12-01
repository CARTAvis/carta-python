import base64
import datetime
import json
import os
import stat

import pytest

from carta.token import BackendToken, ControllerToken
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


@pytest.mark.parametrize(
    "claims, refresh, scripting",
    [
        ({}, False, False),
        ({"refresh": True}, True, False),
        ({"scripting": True}, False, True),
    ],
)
def test_controller_token_refresh_and_scripting_flags(claims, refresh, scripting):
    token = ControllerToken(make_jwt({"username": "bob", "exp": 4102444800, **claims}))

    assert token.refresh is refresh
    assert token.scripting is scripting


def test_controller_token_decode_error_does_not_include_token_string():
    string = "header.not-a-valid-payload.signature"

    with pytest.raises(CartaBadToken) as error:
        ControllerToken(string).username

    assert string not in str(error.value)
    assert "not-a-valid-payload" not in str(error.value)
    assert "cannot be converted to a controller token" in str(error.value)
    assert error.value.__cause__ is not None


def test_backend_token_url_error_does_not_include_token_string():
    with pytest.raises(CartaBadUrl) as error:
        BackendToken.split_token_from_url("localhost:3000/?token=secret-token-value")

    assert "secret-token-value" not in str(error.value)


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


def test_controller_token_save_keeps_old_file_when_permissions_cannot_be_set(tmp_path, mocker):
    path = tmp_path / "token"
    path.write_text("old.token.string")
    mocker.patch("carta.token.os.fchmod", side_effect=PermissionError("not permitted"), create=True)
    mocker.patch("carta.token.os.chmod", side_effect=PermissionError("not permitted"))

    with pytest.raises(PermissionError):
        ControllerToken("abc.def.ghi").save(str(path))

    assert path.read_text() == "old.token.string"
