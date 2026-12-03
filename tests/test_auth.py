import base64
import json
import os
import stat
import sys
import types

import pytest
import requests

from carta import _cli, auth
from carta.session import Session
from carta.util import (
    CartaBadResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaLoginFailed,
    CartaRequestFailed,
    CartaTimeout,
    CartaValidationFailed,
)

URL = "https://carta.example.org"
# The autouse isolated_logins fixture replaces this function in every test.
REAL_KEYRING_MODULE = auth._keyring_module


def json_response(data, status_code=200, cookie=None, cookie_expires=None):
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(data).encode()
    if cookie is not None:
        response.cookies.set("Refresh-Token", cookie, expires=cookie_expires)
    return response


def file_mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class FakeKeyring:
    def __init__(self, fail_set=False):
        self.passwords = {}
        self.fail_set = fail_set

    def set_password(self, service, key, value):
        if self.fail_set:
            raise RuntimeError("locked")
        self.passwords[(service, key)] = value

    def get_password(self, service, key):
        return self.passwords.get((service, key))

    def delete_password(self, service, key):
        del self.passwords[(service, key)]


@pytest.fixture
def keyring(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr("carta.auth._keyring_module", lambda: fake)
    return fake


@pytest.fixture
def check(mocker):
    """Answer login checks as if the controller accepted every login for user alice."""
    return mocker.patch("carta.auth._check", return_value="alice")


# URLs and storage


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://carta.example.org", URL),
        ("https://carta.example.org/", URL),
        ("HTTPS://CARTA.Example.org/", URL),
        ("https://user:secret@carta.example.org/?token=x#frag", URL),
        ("http://localhost:8000/carta/", "http://localhost:8000/carta"),
    ],
)
def test_controller_url_is_normalised(url, expected):
    assert auth._controller_url(url) == expected


@pytest.mark.parametrize("url", ["carta.example.org", "not a url", ""])
def test_controller_url_must_have_scheme_and_host(url):
    with pytest.raises(CartaBadUrl):
        auth._controller_url(url)


def test_controller_url_must_be_a_string():
    with pytest.raises(CartaValidationFailed):
        auth._controller_url(5)


def test_config_dir_defaults(monkeypatch, tmp_path):
    monkeypatch.delenv("CARTA_PYTHON_CONFIG_DIR")
    monkeypatch.setattr("carta.auth.sys.platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert auth._config_dir() == str(tmp_path / "carta-python")
    monkeypatch.setattr("carta.auth.sys.platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert auth._config_dir() == str(tmp_path / "appdata" / "carta-python")


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_file_storage_is_owner_only(isolated_logins):
    assert auth._save_login(URL + "/", "login-cookie", 4102444800) == "file"

    path = isolated_logins / "logins.json"
    assert file_mode(path) == 0o600
    data = json.loads(path.read_text())
    assert data == {"version": 1, "logins": {URL: {"storage": "file", "cookie": "login-cookie", "expires": 4102444800}}}
    token, stored = auth._find_login(URL)
    assert (token.string, stored) == ("login-cookie", True)


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_new_config_directory_is_owner_only(isolated_logins, monkeypatch):
    directory = isolated_logins / "new"
    monkeypatch.setenv("CARTA_PYTHON_CONFIG_DIR", str(directory))

    auth._save_login(URL, "login-cookie")

    assert file_mode(directory) == 0o700


def test_keyring_storage_keeps_the_login_out_of_the_file(isolated_logins, keyring):
    assert auth._save_login(URL, "login-cookie") == "keyring"

    assert keyring.passwords == {("carta-python", URL): "login-cookie"}
    assert "login-cookie" not in (isolated_logins / "logins.json").read_text()
    assert auth._find_login(URL)[0].string == "login-cookie"


def test_keyring_failure_falls_back_to_file(monkeypatch, caplog):
    monkeypatch.setattr("carta.auth._keyring_module", lambda: FakeKeyring(fail_set=True))

    with caplog.at_level("WARNING", logger="carta_scripting"):
        assert auth._save_login(URL, "login-cookie") == "file"

    assert "Could not store the login in the keyring" in caplog.text
    assert auth._read_store()[URL]["cookie"] == "login-cookie"


def test_keyring_login_without_keyring_is_not_found(keyring, monkeypatch):
    auth._save_login(URL, "login-cookie")
    monkeypatch.setattr("carta.auth._keyring_module", lambda: None)

    assert auth._find_login(URL) is None


def test_unreadable_store_raises(isolated_logins):
    (isolated_logins / "logins.json").write_text("{not json")

    with pytest.raises(CartaLoginFailed, match="Could not read the stored logins"):
        auth.status()


def test_unreadable_store_is_ignored_when_connecting(isolated_logins, caplog):
    (isolated_logins / "logins.json").write_text("{not json")

    with caplog.at_level("WARNING", logger="carta_scripting"):
        assert auth._find_login(URL) is None

    assert "Could not look up a stored controller login" in caplog.text


def test_update_login_logs_errors(mocker, caplog):
    mocker.patch("carta.auth._save_login", side_effect=OSError("read-only"))

    with caplog.at_level("WARNING", logger="carta_scripting"):
        auth._update_login(URL, "new")

    assert "Could not store the updated controller login: read-only" in caplog.text


def fake_keyring_package(monkeypatch, backend_factory):
    keyring = types.ModuleType("keyring")
    backends = types.ModuleType("keyring.backends")
    fail = types.ModuleType("keyring.backends.fail")
    chainer = types.ModuleType("keyring.backends.chainer")

    class FailKeyring:
        pass

    class ChainerBackend:
        def __init__(self, backends):
            self.backends = backends

    fail.Keyring = FailKeyring
    chainer.ChainerBackend = ChainerBackend
    backends.fail = fail
    backends.chainer = chainer
    keyring.backends = backends
    keyring.get_keyring = lambda: backend_factory(fail, chainer)
    for name, module in [
        ("keyring", keyring),
        ("keyring.backends", backends),
        ("keyring.backends.fail", fail),
        ("keyring.backends.chainer", chainer),
    ]:
        monkeypatch.setitem(sys.modules, name, module)
    return keyring


@pytest.mark.parametrize(
    "backend_factory, usable",
    [
        (lambda fail, chainer: fail.Keyring(), False),
        (lambda fail, chainer: chainer.ChainerBackend([]), False),
        (lambda fail, chainer: chainer.ChainerBackend([object()]), True),
        (lambda fail, chainer: object(), True),
    ],
    ids=["fail", "empty-chainer", "chainer", "other"],
)
def test_keyring_module_needs_a_usable_backend(monkeypatch, backend_factory, usable):
    keyring = fake_keyring_package(monkeypatch, backend_factory)

    assert REAL_KEYRING_MODULE() is (keyring if usable else None)


def test_keyring_module_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)

    assert REAL_KEYRING_MODULE() is None


# Environment variable


def test_environment_variable_with_a_cookie(monkeypatch):
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", " env-cookie \n")

    token, stored = auth._find_login("https://any.example.org")
    assert (token.string, stored) == ("env-cookie", False)


def test_environment_variable_with_an_exported_login(monkeypatch, check):
    auth._save_login(URL, "exported-cookie")
    line = auth.export_login(URL)
    auth.logout(URL)
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", line)

    assert auth._find_login(URL)[0].string == "exported-cookie"


# Status, logout, export and import


def test_status_without_logins():
    assert auth.status() == []
    assert auth.status(URL) == []


def test_status_checks_logins(check):
    auth._save_login(URL, "cookie-a", 4102444800)
    auth._save_login("https://b.example.org", "cookie-b")

    logins = auth.status()

    assert [(s.url, s.storage, s.username, s.valid) for s in logins] == [
        ("https://b.example.org", "file", "alice", True),
        (URL, "file", "alice", True),
    ]
    assert logins[1].expires is not None and logins[1].expires.year == 2100
    assert [c.args for c in check.call_args_list] == [("https://b.example.org", "cookie-b"), (URL, "cookie-a")]


def test_status_without_check(check):
    auth._save_login(URL, "cookie")

    assert auth.status(URL + "/", check=False) == [auth.LoginStatus(URL, "file")]
    check.assert_not_called()


def test_status_of_a_refused_login(mocker):
    mocker.patch("carta.auth._check", side_effect=CartaBadToken("refused"))
    auth._save_login(URL, "cookie")

    [login] = auth.status(URL)

    assert login.valid is False


def test_status_when_the_controller_cannot_be_reached(mocker, caplog):
    mocker.patch("carta.auth._check", side_effect=CartaTimeout("slow"))
    auth._save_login(URL, "cookie")

    with caplog.at_level("WARNING", logger="carta_scripting"):
        [login] = auth.status(URL)

    assert login.valid is None
    assert "Could not check the login" in caplog.text


def test_status_with_environment_variable(monkeypatch, check):
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", "env-cookie")

    [login] = auth.status(URL)

    assert login.storage == "environment"
    check.assert_called_once_with(URL, "env-cookie")


def test_logout(keyring):
    auth._save_login(URL, "cookie")

    assert auth.logout(URL + "/") is True
    assert auth.logout(URL) is False
    assert keyring.passwords == {}
    assert auth._read_store() == {}


def test_export_and_import(check):
    auth._save_login(URL, "login-cookie", 4102444800)
    line = auth.export_login(URL)
    auth.logout(URL)

    assert line.startswith("carta-login-v1:")
    assert "\n" not in line and "=" not in line

    result = auth.import_login(line + "\n")

    assert result == auth.LoginStatus(URL, "file", result.expires, "alice", True)
    assert auth._read_store()[URL] == {"storage": "file", "cookie": "login-cookie", "expires": 4102444800}
    check.assert_called_once_with(URL, "login-cookie")


def test_import_asks_for_the_line(mocker, check):
    auth._save_login(URL, "login-cookie")
    line = auth.export_login(URL)
    auth.logout(URL)
    getpass = mocker.patch("carta.auth.getpass.getpass", return_value=line)

    auth.import_login()

    getpass.assert_called_once()
    assert auth._find_login(URL)[0].string == "login-cookie"


def test_import_without_check(check):
    auth._save_login(URL, "login-cookie")
    line = auth.export_login(URL)

    assert auth.import_login(line, check=False).valid is None
    check.assert_not_called()


def test_import_refused_login_is_not_stored(mocker):
    auth._save_login(URL, "login-cookie")
    line = auth.export_login(URL)
    auth.logout(URL)
    mocker.patch("carta.auth._check", side_effect=CartaBadToken("refused"))

    with pytest.raises(CartaBadToken):
        auth.import_login(line)

    assert auth._read_store() == {}


@pytest.mark.parametrize(
    "line",
    [
        "login-cookie",
        "carta-login-v1:!!!",
        "carta-login-v1:" + base64.urlsafe_b64encode(b'{"url": "x"}').decode(),
        "carta-login-v1:" + base64.urlsafe_b64encode(b'{"url": "https://h", "cookie": "secret-cookie", "x": ').decode(),
    ],
)
def test_import_invalid_line(line):
    with pytest.raises(CartaBadToken) as e:
        auth.import_login(line)

    assert "secret-cookie" not in str(e.value)


def test_export_without_login():
    with pytest.raises(CartaBadToken, match="No login is stored"):
        auth.export_login(URL)


# Controller requests


def test_exchange_login_reads_the_response():
    session = requests.Session()
    response = json_response(
        {"access_token": "access", "expires_in": 300, "username": "alice"},
        cookie="new-login",
        cookie_expires=4102444800,
    )
    session.post = lambda **kwargs: response

    result = auth._exchange_login(session, URL, auth.ControllerToken("login"))

    assert result == {
        "access_token": "access",
        "expires_in": 300,
        "username": "alice",
        "cookie": "new-login",
        "cookie_expires": 4102444800,
    }


def test_exchange_login_ignores_a_cleared_cookie():
    session = requests.Session()
    session.post = lambda **kwargs: json_response({"access_token": "access", "expires_in": True}, cookie="")

    result = auth._exchange_login(session, URL, auth.ControllerToken("login"))

    assert result["cookie"] is None
    assert result["expires_in"] is None


@pytest.mark.parametrize("data", [{}, {"access_token": ""}, ["access"]])
def test_exchange_login_bad_response(data):
    session = requests.Session()
    session.post = lambda **kwargs: json_response(data)

    with pytest.raises(CartaBadResponse):
        auth._exchange_login(session, URL, auth.ControllerToken("login"))


def test_check_requests_an_ordinary_access_token(mocker):
    session = mocker.patch("carta.auth.requests.Session").return_value.__enter__.return_value
    session.post.return_value = json_response({"access_token": "access", "username": "alice"})

    assert auth._check(URL + "/", "login") == "alice"

    call = session.post.call_args
    assert call.kwargs["url"] == URL + "/api/auth/refresh"
    assert json.loads(call.kwargs["data"]) == {"scripting": False}


def test_login_with_password(mocker):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    post = mocker.patch("carta.auth.requests.post", return_value=json_response({}, cookie="login-cookie"))

    result = auth.login_with_password(URL + "/", "alice")

    assert result == auth.LoginStatus(URL, "file", None, "alice", True)
    assert post.call_args.kwargs["url"] == URL + "/api/auth/login"
    assert json.loads(post.call_args.kwargs["data"]) == {"username": "alice", "password": "pw"}
    assert auth._find_login(URL)[0].string == "login-cookie"


@pytest.mark.parametrize(
    "status_code, error, message",
    [
        (401, CartaLoginFailed, "did not accept the username or password"),
        (403, CartaLoginFailed, "did not accept the username or password"),
        (404, CartaLoginFailed, "does not accept usernames and passwords"),
        (500, CartaRequestFailed, "status 500: broken"),
    ],
)
def test_login_with_password_errors(mocker, status_code, error, message):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    mocker.patch("carta.auth.requests.post", return_value=json_response({"message": "broken"}, status_code))

    with pytest.raises(error, match=message):
        auth.login_with_password(URL, "alice")

    assert auth._read_store() == {}


def test_login_with_password_needs_a_username():
    with pytest.raises(CartaValidationFailed):
        auth.login_with_password(URL, "")


# Browser login


class FakeDriver:
    def __init__(self, cookie_rounds, cookies=(), closed_after=None, storage_fails=False):
        self.cookie_rounds = cookie_rounds
        self.cookies = list(cookies)
        self.closed_after = closed_after
        self.storage_fails = storage_fails
        self.calls = 0
        self.commands = []

    def execute_cdp_cmd(self, command, parameters):
        self.commands.append(command)
        if self.storage_fails and command == "Storage.getCookies":
            raise RuntimeError("unknown command")
        self.calls += 1
        if self.closed_after is not None and self.calls > self.closed_after:
            raise RuntimeError("browser has gone away")
        return {"cookies": self.cookies if self.calls > self.cookie_rounds else []}

    @property
    def window_handles(self):
        if self.closed_after is not None and self.calls > self.closed_after:
            raise RuntimeError("browser has gone away")
        return ["window"]


class FakeBrowser:
    def __init__(self, driver):
        self.driver = driver
        self.opened = []
        self.closed = False

    def _open(self, url):
        self.opened.append(url)

    def _close_after_error(self):
        self.closed = True


LOGIN_COOKIE = {
    "name": "Refresh-Token",
    "value": "login-cookie",
    "domain": "carta.example.org",
    "path": "/api/auth/refresh",
    "expires": 4102444800.5,
}


@pytest.fixture
def display(monkeypatch):
    monkeypatch.setattr("carta.auth._has_display", lambda: True)
    monkeypatch.setattr("carta.auth.time.sleep", lambda seconds: None)


@pytest.fixture
def open_browser(mocker):
    def func(driver):
        browser = FakeBrowser(driver)
        mocker.patch("carta.auth._open_login_browser", return_value=browser)
        return browser

    return func


def test_login_stores_the_cookie_when_it_appears(display, open_browser, check, mocker):
    other = dict(LOGIN_COOKIE, domain="other.example.org", value="other-cookie")
    browser = open_browser(FakeDriver(cookie_rounds=2, cookies=[other, LOGIN_COOKIE]))
    spy = mocker.spy(auth, "_open_login_browser")

    result = auth.login(URL + "/")

    assert browser.opened == [URL + "/"]
    assert browser.closed
    assert result.username == "alice" and result.valid and result.storage == "file"
    assert auth._read_store()[URL] == {"storage": "file", "cookie": "login-cookie", "expires": 4102444800}
    check.assert_called_once_with(URL, "login-cookie")
    profile_dir = spy.call_args.args[0]
    assert not os.path.exists(profile_dir)


def test_login_falls_back_to_network_cookies(display, open_browser, check):
    driver = FakeDriver(cookie_rounds=0, cookies=[LOGIN_COOKIE], storage_fails=True)
    open_browser(driver)

    auth.login(URL)

    assert driver.commands == ["Storage.getCookies", "Network.getAllCookies"]


def test_login_ends_when_chrome_is_closed(display, open_browser, check):
    browser = open_browser(FakeDriver(cookie_rounds=100, closed_after=3))

    with pytest.raises(CartaLoginFailed, match="Chrome was closed"):
        auth.login(URL)

    assert browser.closed
    assert auth._read_store() == {}
    check.assert_not_called()


def test_login_times_out(display, open_browser, mocker):
    browser = open_browser(FakeDriver(cookie_rounds=100))
    mocker.patch("carta.auth.time.monotonic", side_effect=[0, 1, 2, 11])

    with pytest.raises(CartaTimeout, match="within 10 seconds"):
        auth.login(URL, timeout=10)

    assert browser.closed
    assert auth._read_store() == {}


def test_login_without_display(monkeypatch, mocker):
    monkeypatch.setattr("carta.auth._has_display", lambda: False)
    opened = mocker.patch("carta.auth._open_login_browser")

    with pytest.raises(CartaLoginFailed) as e:
        auth.login(URL + "/")

    message = str(e.value)
    assert "carta-python auth export https://carta.example.org" in message
    assert "import_login" in message
    assert "CARTA_REFRESH_TOKEN" in message
    assert "login_with_password('https://carta.example.org', USERNAME)" in message
    opened.assert_not_called()


@pytest.mark.parametrize("timeout", [0, -1, True, "10"])
def test_login_timeout_must_be_positive(timeout):
    with pytest.raises(CartaValidationFailed):
        auth.login(URL, timeout=timeout)


@pytest.mark.parametrize(
    "platform, environment, expected",
    [
        ("linux", {}, False),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
        ("darwin", {}, True),
        ("darwin", {"SSH_CONNECTION": "1 2 3 4"}, False),
        ("darwin", {"SSH_CONNECTION": "1 2 3 4", "DISPLAY": "localhost:10"}, True),
        ("win32", {}, True),
    ],
)
def test_has_display(monkeypatch, platform, environment, expected):
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "SSH_TTY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("carta.auth.sys.platform", platform)

    assert auth._has_display() is expected


@pytest.mark.parametrize(
    "cookie, expected",
    [
        (LOGIN_COOKIE, True),
        (dict(LOGIN_COOKIE, domain=".example.org"), True),
        (dict(LOGIN_COOKIE, path="/"), True),
        (dict(LOGIN_COOKIE, domain="example.com"), False),
        (dict(LOGIN_COOKIE, domain="notcarta.example.org"), False),
        (dict(LOGIN_COOKIE, path="/other"), False),
        (dict(LOGIN_COOKIE, name="Logout-Token"), False),
        (dict(LOGIN_COOKIE, value=""), False),
    ],
)
def test_cookie_matches(cookie, expected):
    assert auth._cookie_matches(cookie, "carta.example.org", "/api/auth/refresh") is expected


# Sessions


def test_session_interact_uses_the_stored_login(mocker):
    requests_session = mocker.patch("carta.protocol.requests.Session").return_value
    requests_session.post.return_value = json_response({"access_token": "access", "expires_in": 300})
    mocker.patch.object(Session, "_validate_session")
    auth._save_login(URL, "stored-login")

    session = Session.interact(URL + "/", 123)

    assert session._protocol.controller_auth
    assert session._protocol.refresh_token.string == "stored-login"


def test_session_interact_without_any_login(mocker):
    mocker.patch("carta.protocol.requests.Session")

    with pytest.raises(CartaBadToken, match="carta-python auth login URL"):
        Session.interact(URL, 123)


# Command line


def test_cli_status_without_logins(capsys):
    assert _cli.main(["auth", "status"]) == 1
    assert "No login is stored." in capsys.readouterr().out


def test_cli_status(check, capsys):
    auth._save_login(URL, "cookie", 4102444800)

    assert _cli.main(["auth", "status", URL]) == 0

    out = capsys.readouterr().out
    assert "https://carta.example.org, stored in: file, logged in as alice, cookie expires 2100-01-01" in out
    assert "cookie" not in out.replace("cookie expires", "")


def test_cli_status_no_check(check, capsys):
    auth._save_login(URL, "cookie")

    assert _cli.main(["auth", "status", "--no-check"]) == 0

    assert "not checked" in capsys.readouterr().out
    check.assert_not_called()


def test_cli_export_import_and_logout(check, capsys):
    auth._save_login(URL, "cookie")

    assert _cli.main(["auth", "export", URL]) == 0
    line = capsys.readouterr().out.strip()
    assert _cli.main(["auth", "logout", URL]) == 0
    assert _cli.main(["auth", "logout", URL]) == 1
    assert _cli.main(["auth", "import", line]) == 0

    assert "logged in as alice" in capsys.readouterr().out
    assert auth._find_login(URL)[0].string == "cookie"


def test_cli_login_with_browser(mocker, capsys):
    login = mocker.patch("carta.auth.login", return_value=auth.LoginStatus(URL, "keyring", None, "alice", True))

    assert _cli.main(["auth", "login", URL, "--timeout", "30"]) == 0

    login.assert_called_once_with(URL, timeout=30.0)
    assert "logged in as alice" in capsys.readouterr().out


def test_cli_login_with_password(mocker):
    login = mocker.patch(
        "carta.auth.login_with_password", return_value=auth.LoginStatus(URL, "file", None, "alice", True)
    )
    mocker.patch("builtins.input", return_value="alice ")

    assert _cli.main(["auth", "login", URL, "--password"]) == 0
    assert _cli.main(["auth", "login", URL, "--password", "--username", "bob"]) == 0

    assert [c.args for c in login.call_args_list] == [(URL, "alice"), (URL, "bob")]


def test_cli_reports_errors(monkeypatch, capsys):
    monkeypatch.setattr("carta.auth._has_display", lambda: False)

    assert _cli.main(["auth", "login", URL]) == 1

    assert "\nError: carta.auth.login needs a display" in capsys.readouterr().err
