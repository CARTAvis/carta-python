import base64
import datetime
import json
import pytest

from carta.token import ControllerToken


def make_jwt(payload):
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"header.{encoded}.signature"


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
