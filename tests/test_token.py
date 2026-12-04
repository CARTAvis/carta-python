import base64
import json
import os
import stat

import pytest

from carta.token import BackendToken, ControllerToken, _url_for_display
from carta.util import CartaBadUrl


def make_jwt(payload):
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"header.{encoded}.signature"


def file_mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


@pytest.mark.parametrize(
    "string",
    [
        make_jwt({"username": "bob", "exp": 4102444800, "refresh": True}),
        "eyJhbGciOiJkaXIiLCJlbmMiOiJBMjU2R0NNIn0..iv.ciphertext.tag",
        "not a jwt at all",
    ],
    ids=["signed", "encrypted", "other"],
)
def test_controller_token_is_opaque(string):
    token = ControllerToken(string)

    assert token.string == string
    cookie = {"name": "Refresh-Token", "value": string, "httpOnly": True, "sameSite": "Strict"}
    assert token.as_cookie() == {**cookie, "path": "/", "secure": False}
    assert token.as_cookie("example.org", "/api/auth/refresh", secure=True) == {
        **cookie,
        "domain": "example.org",
        "path": "/api/auth/refresh",
        "secure": True,
    }
    for removed in ("expires", "username", "refresh", "scripting", "valid"):
        assert not hasattr(token, removed)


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
