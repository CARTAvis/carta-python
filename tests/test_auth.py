import base64
import io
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
    CartaBadSession,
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
    return mocker.patch("carta.auth._check", return_value=("alice", None, None))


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


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_existing_config_directory_is_made_owner_only(isolated_logins, monkeypatch):
    directory = isolated_logins / "existing"
    directory.mkdir(mode=0o755)
    os.chmod(directory, 0o755)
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


class FakeWindowsError(Exception):
    """Stands for pywintypes.error, whose text is in the Windows code page."""

    winerror = 1783


def test_keyring_failure_on_windows_shows_the_error_number(monkeypatch, caplog):
    fake = FakeKeyring()

    def fail(service, key, value):
        raise FakeWindowsError(1783, "CredWrite", "\ufffd\ufffd")

    fake.set_password = fail
    monkeypatch.setattr("carta.auth._keyring_module", lambda: fake)

    with caplog.at_level("WARNING", logger="carta_scripting"):
        assert auth._save_login(URL, "login-cookie") == "file"

    assert "FakeWindowsError, Windows error 1783" in caplog.text
    assert "\ufffd" not in caplog.text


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


def test_environment_variable_with_an_exported_login_for_another_controller(monkeypatch, check):
    auth._save_login(URL, "exported-cookie")
    line = auth.export_login(URL)
    auth.logout(URL)
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", line)

    # An exported login is sent only to its own controller.
    assert auth._find_login("https://other.example.org") is None
    assert auth._find_login("http://carta.example.org") is None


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


def test_status_without_url_shows_the_environment_variable(monkeypatch, check):
    auth._save_login("https://b.example.org", "cookie-b")
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", "env-cookie")

    logins = auth.status(check=False)

    assert [(s.url, s.storage) for s in logins] == [
        ("(every controller)", "environment"),
        ("https://b.example.org", "file"),
    ]


def test_status_with_an_exported_login_in_the_environment_variable(monkeypatch, check):
    auth._save_login(URL, "exported-cookie", 4102444800)
    line = auth.export_login(URL)
    auth.logout(URL)
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", line)

    [login] = auth.status()

    assert (login.url, login.storage, login.valid) == (URL, "environment", True)
    assert login.expires.year == 2100
    assert auth.status("https://other.example.org") == []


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
    with pytest.raises(CartaLoginFailed, match="No login is stored"):
        auth.export_login(URL)


# Controller requests


def response_with(status_code, data=None, headers=None):
    response = json_response(data if data is not None else {}, status_code)
    response.headers.update(headers or {})
    return response


def test_exchange_login_asks_for_json_without_redirects(mocker):
    session = mocker.Mock()
    session.post.return_value = json_response({"access_token": "a", "expires_in": 900})

    auth._exchange_login(session, URL, auth.ControllerToken("login"))

    kwargs = session.post.call_args.kwargs
    assert kwargs["headers"]["Accept"] == "application/json"
    assert kwargs["allow_redirects"] is False


@pytest.mark.parametrize(
    "response, error, message",
    [
        # A controller with OIDC login redirects errors to its dashboard unless it is asked for JSON.
        (response_with(302, headers={"Location": URL + "/dashboard?err=x"}), CartaBadToken, "Log in again"),
        (
            response_with(500, {"message": "Error requesting tokens from identity provider"}),
            CartaBadToken,
            "Log in again",
        ),
        (
            response_with(500, {"message": "Scripting access not enabled for this server"}),
            CartaRequestFailed,
            "scripting is not enabled on this controller",
        ),
        (response_with(503, {"message": "refresh_in_progress"}), CartaRequestFailed, "refresh_in_progress"),
    ],
)
def test_exchange_login_errors(mocker, response, error, message):
    session = mocker.Mock()
    session.post.return_value = response

    with pytest.raises(error, match=message):
        auth._exchange_login(session, URL, auth.ControllerToken("login"))


def test_exchange_login_redirect_to_https(mocker):
    session = mocker.Mock()
    session.post.return_value = response_with(301, headers={"Location": URL + "/api/auth/refresh"})

    with pytest.raises(CartaBadUrl, match="Use the https:// URL"):
        auth._exchange_login(session, "http://carta.example.org", auth.ControllerToken("login"))


@pytest.mark.parametrize("value", ["part\nsecret", "part secret", "part;secret", "parté", "", "part\x00secret"])
def test_exchange_login_refuses_an_invalid_cookie_without_showing_it(mocker, value):
    session = mocker.Mock()

    with pytest.raises(CartaBadToken) as e:
        auth._exchange_login(session, URL, auth.ControllerToken(value) if value else mocker.Mock(string=value))

    assert "secret" not in str(e.value)
    session.post.assert_not_called()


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

    assert auth._check(URL + "/", "login") == ("alice", None, None)

    call = session.post.call_args
    assert call.kwargs["url"] == URL + "/api/auth/refresh"
    assert json.loads(call.kwargs["data"]) == {"scripting": False}


@pytest.fixture
def no_config(mocker):
    """A controller without /config, as older controllers are."""
    return mocker.patch("carta.auth.requests.get", return_value=json_response({"message": "Not found"}, 404))


def test_login_with_password(mocker, no_config):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    post = mocker.patch("carta.auth.requests.post", return_value=json_response({}, cookie="login-cookie"))

    result = auth.login_with_password(URL + "/", "alice")

    assert result == auth.LoginStatus(URL, "file", None, "alice", True)
    assert post.call_args.kwargs["url"] == URL + "/api/auth/login"
    assert json.loads(post.call_args.kwargs["data"]) == {"username": "alice", "password": "pw"}
    assert post.call_args.kwargs["allow_redirects"] is False
    assert auth._find_login(URL)[0].string == "login-cookie"


def test_login_with_password_uses_the_configured_api_address(mocker):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    mocker.patch(
        "carta.auth.requests.get",
        return_value=json_response({"apiAddress": "/carta/api", "tokenRefreshAddress": "/carta/api/auth/refresh"}),
    )
    post = mocker.patch("carta.auth.requests.post", return_value=json_response({}, cookie="login-cookie"))

    auth.login_with_password(URL, "alice")

    assert post.call_args.kwargs["url"] == URL + "/carta/api/auth/login"


def test_login_with_password_redirected_to_https(mocker, no_config):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    mocker.patch(
        "carta.auth.requests.post",
        return_value=response_with(301, headers={"Location": "https://carta.example.org/api/auth/login"}),
    )

    with pytest.raises(CartaBadUrl, match="Use the https:// URL"):
        auth.login_with_password("http://carta.example.org", "alice")


@pytest.mark.parametrize(
    "status_code, error, message",
    [
        (401, CartaLoginFailed, "did not accept the username or password"),
        (403, CartaLoginFailed, "did not accept the username or password"),
        (404, CartaLoginFailed, "does not accept usernames and passwords"),
        (500, CartaRequestFailed, "status 500: broken"),
        (501, CartaLoginFailed, "external login service"),
    ],
)
def test_login_with_password_errors(mocker, no_config, status_code, error, message):
    mocker.patch("carta.auth.getpass.getpass", return_value="pw")
    mocker.patch("carta.auth.requests.post", return_value=json_response({"message": "broken"}, status_code))

    with pytest.raises(error, match=message):
        auth.login_with_password(URL, "alice")

    assert auth._read_store() == {}


def test_login_with_password_needs_a_username():
    with pytest.raises(CartaValidationFailed):
        auth.login_with_password(URL, "")


# Browser login


class FakeProcess:
    """A Chrome process which runs for a number of polls, or until it is stopped."""

    def __init__(self, runs_for=None):
        self.runs_for = runs_for
        self.polls = 0
        self.terminated = False

    def poll(self):
        self.polls += 1
        if self.terminated or (self.runs_for is not None and self.polls > self.runs_for):
            return 0
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated = True


LOGIN_COOKIE = {
    "name": "Refresh-Token",
    "value": "login-cookie",
    "domain": "carta.example.org",
    "path": "/api/auth/refresh",
    "expires": 4102444800.5,
    "secure": True,
}


@pytest.fixture
def display(monkeypatch):
    monkeypatch.setattr("carta.auth._has_display", lambda: True)
    monkeypatch.setattr("carta.auth.time.sleep", lambda seconds: None)


@pytest.fixture
def chrome(mocker):
    """A Chrome which is found and started, and a profile from which the login cookie can be read."""
    fake = types.SimpleNamespace(process=FakeProcess(), cookie=LOGIN_COOKIE, in_database=[False, False, True])
    mocker.patch("carta.auth._find_chrome", return_value="chrome")
    fake.start = mocker.patch("carta.auth._start_chrome", side_effect=lambda *args: fake.process)
    fake.database = mocker.patch(
        "carta.auth._cookie_database_has_login", side_effect=lambda *args: fake.in_database.pop(0)
    )
    fake.read = mocker.patch("carta.auth._read_profile_cookie", side_effect=lambda *args: fake.cookie)
    fake.remove = mocker.spy(auth, "_remove_profile")
    fake.remove_logins = mocker.patch("carta.auth._remove_profile_logins")
    fake.refresh_url = mocker.patch("carta.auth._refresh_url", return_value=URL + "/api/auth/refresh")
    return fake


def test_find_chrome_does_not_start_selenium_manager_when_chrome_is_installed(mocker):
    manager = mocker.patch("selenium.webdriver.common.selenium_manager.SeleniumManager.binary_paths")
    mocker.patch(
        "carta.auth.shutil.which",
        side_effect=lambda name: "/usr/bin/google-chrome" if name == "google-chrome" else None,
    )
    mocker.patch("carta.auth.os.path.exists", return_value=False)

    assert auth._find_chrome(None) == "/usr/bin/google-chrome"
    manager.assert_not_called()


def test_find_chrome_falls_back_to_selenium_manager(mocker):
    mocker.patch(
        "selenium.webdriver.common.selenium_manager.SeleniumManager.binary_paths",
        return_value={"browser_path": "/cache/chrome"},
    )
    mocker.patch("carta.auth.shutil.which", return_value=None)
    mocker.patch("carta.auth.os.path.exists", return_value=False)

    assert auth._find_chrome(None) == "/cache/chrome"


def test_find_chrome_looks_in_the_windows_folders(monkeypatch, mocker, tmp_path):
    mocker.patch(
        "selenium.webdriver.common.selenium_manager.SeleniumManager.binary_paths", side_effect=OSError("blocked")
    )
    mocker.patch("carta.auth.shutil.which", return_value=None)
    chrome = tmp_path / "Local" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
    monkeypatch.delenv("PROGRAMFILES(X86)", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    mocker.patch("carta.auth.os.path.exists", side_effect=lambda p: p == str(chrome))

    assert auth._find_chrome(None) == str(chrome)


def test_login_stores_the_cookie_when_it_appears(display, chrome, check, mocker):
    result = auth.login(URL + "/")

    profile_dir, url = chrome.start.call_args.args[1:]
    assert url == URL + "/"
    assert chrome.process.terminated
    # The login is read with the same Chrome in which the user signed in.
    chrome.read.assert_called_once_with(profile_dir, "carta.example.org", "/api/auth/refresh", "chrome")
    assert result.username == "alice" and result.valid and result.storage == "file"
    assert auth._read_store()[URL] == {"storage": "file", "cookie": "login-cookie", "expires": 4102444800}
    check.assert_called_once_with(URL, "login-cookie")
    # The profile is kept for the next login, without the controller's login cookie.
    assert profile_dir == auth._profile_path()
    assert os.path.isdir(profile_dir)
    chrome.remove.assert_not_called()
    assert chrome.remove_logins.call_args_list == [mocker.call(profile_dir, "carta.example.org")] * 2


def test_login_with_a_temporary_profile(display, chrome, check):
    auth.login(URL, temporary_profile=True)

    profile_dir = chrome.start.call_args.args[1]
    assert profile_dir != auth._profile_path()
    chrome.remove.assert_called_once_with(profile_dir)
    assert not os.path.exists(profile_dir)
    chrome.remove_logins.assert_not_called()


def test_login_stores_the_cookie_rotated_by_the_check(display, chrome, mocker):
    mocker.patch("carta.auth._check", return_value=("alice", "renewed-cookie", 4102444900))

    result = auth.login(URL)

    assert auth._read_store()[URL] == {"storage": "file", "cookie": "renewed-cookie", "expires": 4102444900}
    assert result.expires == auth._expires_datetime(4102444900)


def test_login_uses_the_cookie_path_from_the_controller_configuration(display, chrome, check):
    chrome.refresh_url.return_value = URL + "/carta/api/auth/refresh"

    auth.login(URL)

    assert chrome.read.call_args.args[2] == "/carta/api/auth/refresh"


def test_login_refuses_a_profile_in_use(display, chrome, mocker, check):
    mocker.patch("carta.auth._profile_in_use", return_value=True)

    with pytest.raises(CartaLoginFailed, match="in use by another login"):
        auth.login(URL)

    chrome.start.assert_not_called()


def test_login_reads_the_cookie_after_chrome_is_quit(display, chrome, check):
    chrome.process = FakeProcess(runs_for=2)
    chrome.in_database = [False, False]

    assert auth.login(URL).valid

    assert auth._find_login(URL)[0].string == "login-cookie"


def test_login_ends_when_chrome_is_quit_without_a_login(display, chrome, check):
    chrome.process = FakeProcess(runs_for=1)
    chrome.in_database = [False]
    chrome.cookie = None

    with pytest.raises(CartaLoginFailed, match="Chrome was closed before the login finished"):
        auth.login(URL)

    assert auth._read_store() == {}
    check.assert_not_called()
    assert len(chrome.remove_logins.call_args_list) == 2


def test_login_times_out(display, chrome, mocker, check):
    chrome.in_database = [False] * 10
    chrome.cookie = None
    mocker.patch("carta.auth.time.monotonic", side_effect=[0, 1, 2, 11])

    with pytest.raises(CartaTimeout, match="within 10 seconds"):
        auth.login(URL, timeout=10)

    assert chrome.process.terminated
    assert auth._read_store() == {}


def test_login_ends_when_enter_is_pressed(display, chrome, check):
    import threading

    finished = threading.Event()
    finished.set()
    # Chrome saves the cookie a little after Enter is pressed, so it is waited for before Chrome is stopped.
    chrome.in_database = [False, False, False, True]

    result = auth._browser_login(URL, 600, None, finished)

    assert chrome.process.terminated
    assert result.valid
    assert chrome.database.call_count == 4


def test_login_with_enter_pressed_too_early(display, chrome, check, mocker):
    import threading

    finished = threading.Event()
    finished.set()
    chrome.cookie = None
    chrome.in_database = [False] * 10
    mocker.patch("carta.auth.time.monotonic", side_effect=[0, 0, 1, 30, 61])

    with pytest.raises(CartaLoginFailed, match="when Enter was pressed"):
        auth._browser_login(URL, 600, None, finished)

    assert auth._read_store() == {}


def test_login_stores_a_secure_cookie_for_https(display, chrome, check):
    result = auth.login("http://carta.example.org")

    assert result.url == URL
    assert list(auth._read_store()) == [URL]


def test_login_is_not_stored_if_the_controller_refuses_it(display, chrome, mocker):
    mocker.patch("carta.auth._check", side_effect=CartaBadToken("refused"))

    with pytest.raises(CartaBadToken):
        auth.login(URL)

    assert auth._read_store() == {}


def test_login_is_stored_if_the_controller_cannot_be_asked(display, chrome, mocker):
    mocker.patch("carta.auth._check", side_effect=auth.CartaConnectionError("unreachable"))

    result = auth.login(URL)

    assert (result.valid, result.username) == (None, None)
    assert auth._find_login(URL)[0].string == "login-cookie"


def test_login_refuses_an_invalid_cookie(display, chrome, check):
    chrome.cookie = dict(LOGIN_COOKIE, value="part\nsecret")

    with pytest.raises(CartaBadToken) as e:
        auth.login(URL)

    assert "secret" not in str(e.value)
    assert auth._read_store() == {}


def test_login_without_display(monkeypatch, mocker):
    monkeypatch.setattr("carta.auth._has_display", lambda: False)
    started = mocker.patch("carta.auth._start_chrome")

    with pytest.raises(CartaLoginFailed) as e:
        auth.login(URL + "/")

    message = str(e.value)
    assert "carta-python auth export https://carta.example.org" in message
    assert "import_login" in message
    assert "CARTA_REFRESH_TOKEN" in message
    assert "login_with_password('https://carta.example.org', USERNAME)" in message
    started.assert_not_called()


def test_start_chrome_is_not_automated(mocker, monkeypatch):
    monkeypatch.setattr("carta.auth.sys.platform", "darwin")
    popen = mocker.patch("carta.auth.subprocess.Popen")

    auth._start_chrome("chrome", "/tmp/profile", URL + "/")

    args = popen.call_args.args[0]
    assert args[0] == "chrome" and args[-1] == URL + "/"
    assert "--user-data-dir=/tmp/profile" in args
    assert "--use-mock-keychain" in args
    assert not any("automation" in arg or "remote-debugging" in arg for arg in args)


def test_start_chrome_failure(mocker):
    mocker.patch("carta.auth.subprocess.Popen", side_effect=FileNotFoundError("no such file"))

    with pytest.raises(CartaLoginFailed, match="Could not start Chrome"):
        auth._start_chrome("chrome", "/tmp/profile", URL)


@pytest.mark.parametrize(
    "rows, expected",
    [
        ([("Refresh-Token", "carta.example.org")], True),
        ([("Refresh-Token", ".carta.example.org")], True),
        ([("Refresh-Token", "other.example.org")], False),
        ([("g_state", "carta.example.org")], False),
        ([], False),
    ],
)
def test_cookie_database_has_login(tmp_path, rows, expected):
    import sqlite3

    os.makedirs(tmp_path / "Default" / "Network")
    with sqlite3.connect(tmp_path / "Default" / "Network" / "Cookies") as db:
        db.execute("CREATE TABLE cookies (name TEXT, host_key TEXT, encrypted_value BLOB)")
        db.executemany("INSERT INTO cookies (name, host_key) VALUES (?, ?)", rows)

    assert auth._cookie_database_has_login(str(tmp_path), "carta.example.org") is expected


def test_cookie_database_missing_or_unreadable(tmp_path):
    assert auth._cookie_database_has_login(str(tmp_path), "carta.example.org") is False
    os.makedirs(tmp_path / "Default")
    (tmp_path / "Default" / "Cookies").write_text("not a database")
    assert auth._cookie_database_has_login(str(tmp_path), "carta.example.org") is False


class FakeConnection:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.closed = False

    def send(self, message):
        self.sent.append(json.loads(message))

    def recv(self):
        return json.dumps(self.replies.pop(0))

    def close(self):
        self.closed = True


class DevtoolsProcess:
    def __init__(self, ended=False):
        self.ended = ended
        self.killed = False

    def poll(self):
        return 0 if self.ended else None

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def devtools(mocker, tmp_path):
    """A headless Chrome which writes DevToolsActivePort and answers over a fake connection."""
    process = DevtoolsProcess()
    started = []

    def popen(args, **kwargs):
        started.append(args)
        (tmp_path / "DevToolsActivePort").write_text("45678\n/devtools/browser/abc\n")
        return process

    mocker.patch("carta.auth.subprocess.Popen", side_effect=popen)
    fake = types.SimpleNamespace(process=process, started=started, connection=None, address=None, profile=tmp_path)

    def connect(address, **kwargs):
        fake.address = address
        fake.connect_kwargs = kwargs
        return fake.connection

    mocker.patch("websocket.create_connection", side_effect=connect)
    return fake


def test_read_profile_cookie(devtools):
    other = dict(LOGIN_COOKIE, domain="other.example.org", value="other-cookie")
    (devtools.profile / "DevToolsActivePort").write_text("1\n/stale\n")
    devtools.connection = FakeConnection(
        [{"method": "Target.targetCreated"}, {"id": 1, "result": {"cookies": [other, LOGIN_COOKIE]}}]
    )

    cookie = auth._read_profile_cookie(str(devtools.profile), "carta.example.org", "/api/auth/refresh", "chrome")

    assert cookie == LOGIN_COOKIE
    args = devtools.started[0]
    assert args[0] == "chrome"
    assert f"--user-data-dir={devtools.profile}" in args
    assert "--headless=new" in args and "--remote-debugging-port=0" in args
    assert devtools.address == "ws://127.0.0.1:45678/devtools/browser/abc"
    assert devtools.connect_kwargs["suppress_origin"] is True
    assert [m["method"] for m in devtools.connection.sent] == ["Storage.getCookies", "Browser.close"]
    assert devtools.connection.closed


def test_read_profile_cookie_without_a_login(devtools):
    devtools.connection = FakeConnection([{"id": 1, "result": {"cookies": []}}])

    assert auth._read_profile_cookie(str(devtools.profile), "carta.example.org", "/api/auth/refresh", "chrome") is None


def test_read_profile_cookie_reports_a_devtools_error(devtools):
    devtools.connection = FakeConnection([{"id": 1, "error": {"message": "not allowed"}}])

    with pytest.raises(CartaLoginFailed, match="not allowed"):
        auth._read_profile_cookie(str(devtools.profile), "carta.example.org", "/api/auth/refresh", "chrome")
    assert devtools.connection.closed


def test_read_profile_cookie_when_chrome_ends_at_once(mocker, tmp_path):
    mocker.patch("carta.auth.subprocess.Popen", return_value=DevtoolsProcess(ended=True))

    with pytest.raises(CartaLoginFailed, match="Chrome ended before the login could be read"):
        auth._read_profile_cookie(str(tmp_path), "carta.example.org", "/api/auth/refresh", "chrome")


def test_read_profile_cookie_when_chrome_cannot_start(mocker, tmp_path):
    mocker.patch("carta.auth.subprocess.Popen", side_effect=OSError("blocked"))

    with pytest.raises(CartaLoginFailed, match="Could not start Chrome"):
        auth._read_profile_cookie(str(tmp_path), "carta.example.org", "/api/auth/refresh", "chrome")


def test_read_profile_cookie_times_out(mocker, monkeypatch, tmp_path):
    mocker.patch("carta.auth.subprocess.Popen", return_value=DevtoolsProcess())
    monkeypatch.setattr("carta.auth._DEVTOOLS_TIMEOUT", 0.2)

    with pytest.raises(CartaLoginFailed, match="did not start within"):
        auth._read_profile_cookie(str(tmp_path), "carta.example.org", "/api/auth/refresh", "chrome")


def test_remove_profile_warns_if_it_remains(mocker, caplog):
    mocker.patch("carta.auth.shutil.rmtree")
    mocker.patch("carta.auth.os.path.exists", return_value=True)
    mocker.patch("carta.auth.time.sleep")

    auth._remove_profile("/tmp/profile")

    assert "Could not remove the Chrome profile /tmp/profile" in caplog.text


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
        (dict(LOGIN_COOKIE, domain=".carta.example.org"), True),
        # A cookie which another host set for a parent domain is not accepted.
        (dict(LOGIN_COOKIE, domain=".example.org"), False),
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


def test_cli_export_import_and_logout(check, capsys, monkeypatch):
    auth._save_login(URL, "cookie")

    assert _cli.main(["auth", "export", URL]) == 0
    line = capsys.readouterr().out.strip()
    assert _cli.main(["auth", "logout", URL]) == 0
    assert _cli.main(["auth", "logout", URL]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(line + "\n"))
    assert _cli.main(["auth", "import"]) == 0

    assert "logged in as alice" in capsys.readouterr().out
    assert auth._find_login(URL)[0].string == "cookie"


def fake_browser_login(mocker, result=None):
    """Replace the browser login with one which calls on_start, as the real one does before Chrome opens."""

    def login(*args, on_start=None, **kwargs):
        on_start()
        return result or auth.LoginStatus(URL, "keyring", None, "alice", True)

    return mocker.patch("carta.auth._browser_login", side_effect=login)


def test_cli_login_with_browser(mocker, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    login = fake_browser_login(mocker)

    assert _cli.main(["auth", "login", URL, "--timeout", "30", "--browser-path", "/opt/chrome"]) == 0

    assert login.call_args.args == (URL, 30.0, "/opt/chrome", None)
    assert login.call_args.kwargs["temporary_profile"] is False
    out, err = capsys.readouterr()
    assert "logged in as alice" in out
    assert "Chrome closes when the login is stored" in err


def test_cli_login_prints_nothing_if_the_login_cannot_start(monkeypatch, capsys):
    monkeypatch.setattr("carta.auth._has_display", lambda: False)

    assert _cli.main(["auth", "login", URL]) == 1

    err = capsys.readouterr().err
    assert "Sign in to the controller" not in err
    assert "needs a display" in err


def test_cli_enter_is_not_pressed_at_the_end_of_the_input(monkeypatch):
    import threading

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    event = threading.Event()

    _cli._enter_pressed(event)

    assert not event.wait(0.5)


def test_cli_login_waits_for_enter_in_a_terminal(mocker, monkeypatch, capsys):
    stdin = mocker.Mock(isatty=mocker.Mock(return_value=True), readline=mocker.Mock(return_value="\n"))
    monkeypatch.setattr("sys.stdin", stdin)
    login = fake_browser_login(mocker)

    assert _cli.main(["auth", "login", URL]) == 0

    url, timeout, browser_path, finished = login.call_args.args
    assert (url, timeout) == (URL, 600)
    assert finished.wait(5)
    assert "press Enter here" in capsys.readouterr().err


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

    assert capsys.readouterr().err.startswith("Error: carta.auth.login needs a display")


# The controller's configuration and its error codes


def config_session(mocker, response=None, error=None):
    session = mocker.Mock()
    if error is not None:
        session.get.side_effect = error
    else:
        session.get.return_value = response
    return session


@pytest.mark.parametrize(
    "config, expected",
    [
        ({"apiAddress": "/api", "tokenRefreshAddress": "/api/auth/refresh"}, URL + "/api/auth/refresh"),
        (
            {"apiAddress": "/carta/api", "tokenRefreshAddress": "/carta/api/auth/refresh"},
            URL + "/carta/api/auth/refresh",
        ),
        (
            {"apiAddress": URL + "/api", "tokenRefreshAddress": URL + "/api/auth/refresh"},
            URL + "/api/auth/refresh",
        ),
        # Without a renewal address, as in a configuration which cannot be read, the default path is used.
        ({}, URL + "/api/auth/refresh"),
        ([], URL + "/api/auth/refresh"),
    ],
)
def test_refresh_url_from_the_controller_configuration(mocker, config, expected):
    session = config_session(mocker, json_response(config))

    assert auth._refresh_url(session, URL) == expected
    assert session.get.call_args.kwargs["url"] == URL + "/config"
    # It is read once per controller.
    assert auth._refresh_url(session, URL) == expected
    session.get.assert_called_once()


def test_refresh_url_when_the_configuration_is_missing(mocker):
    session = config_session(mocker, json_response({"message": "Not found"}, 404))

    assert auth._refresh_url(session, URL) == URL + "/api/auth/refresh"


def test_refresh_url_is_read_again_after_a_connection_error(mocker):
    session = config_session(mocker, error=requests.exceptions.ConnectionError("refused"))

    assert auth._refresh_url(session, URL) == URL + "/api/auth/refresh"
    auth._refresh_url(session, URL)
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    "config",
    [
        # An external login service renews logins itself.
        {"apiAddress": "/api", "tokenRefreshAddress": "https://login.example.org/refresh"},
        {"apiAddress": "/api", "tokenRefreshAddress": "/sso/refresh"},
        # The login cookie must not be sent to another host.
        {
            "apiAddress": "https://other.example.org/api",
            "tokenRefreshAddress": "https://other.example.org/api/auth/refresh",
        },
    ],
)
def test_refresh_url_refuses_an_external_login_service(mocker, config):
    session = config_session(mocker, json_response(config))

    with pytest.raises(CartaLoginFailed, match="external login service"):
        auth._refresh_url(session, URL)


def test_exchange_login_posts_to_the_configured_address(mocker):
    session = config_session(
        mocker, json_response({"apiAddress": "/carta/api", "tokenRefreshAddress": "/carta/api/auth/refresh"})
    )
    session.post.return_value = json_response({"access_token": "a"})

    auth._exchange_login(session, URL, auth.ControllerToken("login"))

    assert session.post.call_args.kwargs["url"] == URL + "/carta/api/auth/refresh"


@pytest.mark.parametrize(
    "busy",
    [
        response_with(503, {"code": "refresh_in_progress", "message": "Another refresh is in progress"}),
        response_with(500, {"message": "Timed out waiting to acquire lock"}),
        response_with(500, {"message": "Locking error"}),
    ],
)
def test_exchange_login_retries_while_another_renewal_is_in_progress(mocker, busy):
    sleep = mocker.patch("carta.auth.time.sleep")
    session = mocker.Mock()
    session.post.side_effect = [busy, busy, json_response({"access_token": "a"})]

    assert auth._exchange_login(session, URL, auth.ControllerToken("login"))["access_token"] == "a"
    assert [c.args[0] for c in sleep.call_args_list] == [1, 2]


def test_exchange_login_gives_up_while_another_renewal_is_in_progress(mocker):
    mocker.patch("carta.auth.time.sleep")
    session = mocker.Mock()
    session.post.return_value = response_with(503, {"code": "refresh_in_progress", "message": "busy"})

    with pytest.raises(CartaRequestFailed, match="still in progress"):
        auth._exchange_login(session, URL, auth.ControllerToken("login"))
    assert session.post.call_count == 4


@pytest.mark.parametrize(
    "response, error, message",
    [
        (
            response_with(403, {"code": "scripting_disabled", "message": "Scripting access not enabled"}),
            CartaRequestFailed,
            "scripting is not enabled on this controller",
        ),
        (
            response_with(403, {"code": "scripting_not_permitted", "message": "Scripting is not turned on"}),
            CartaRequestFailed,
            "Turn it on in the controller's dashboard",
        ),
        (response_with(501, {"message": "Token refresh not implemented"}), CartaLoginFailed, "external login service"),
        (
            response_with(403, {"message": "Not part of required group"}),
            CartaBadToken,
            "Not part of required group. Ask the controller's administrator",
        ),
        (response_with(403, {"message": "Not authorized"}), CartaBadToken, "Log in again"),
        (
            response_with(500, {"message": "Error requesting tokens from identity provider"}),
            CartaBadToken,
            "identity provider may be unreachable",
        ),
    ],
)
def test_exchange_login_error_codes(mocker, response, error, message):
    session = mocker.Mock()
    session.post.return_value = response

    with pytest.raises(error, match=message):
        auth._exchange_login(session, URL, auth.ControllerToken("login"))


def test_status_stores_a_rotated_cookie(mocker):
    auth._save_login(URL, "old-cookie", 4102444800)
    mocker.patch("carta.auth._check", return_value=("alice", "new-cookie", 4102444900))

    [login] = auth.status(URL)

    assert login.valid and login.expires == auth._expires_datetime(4102444900)
    assert auth._read_store()[URL]["cookie"] == "new-cookie"


def test_status_does_not_store_a_rotated_cookie_from_the_environment(monkeypatch, mocker):
    monkeypatch.setenv("CARTA_REFRESH_TOKEN", "env-cookie")
    mocker.patch("carta.auth._check", return_value=("alice", "new-cookie", 4102444900))

    auth.status(URL)

    assert auth._read_store() == {}


def test_import_stores_a_rotated_cookie(mocker, check):
    auth._save_login(URL, "cookie", 4102444800)
    line = auth.export_login(URL)
    auth.logout(URL)
    check.return_value = ("alice", "renewed", 4102444900)

    auth.import_login(line)

    assert auth._read_store()[URL]["cookie"] == "renewed"


# The kept Chrome profile


def cookie_database(profile_dir, rows):
    import sqlite3

    path = os.path.join(profile_dir, "Default", "Network")
    os.makedirs(path, exist_ok=True)
    with sqlite3.connect(os.path.join(path, "Cookies")) as db:
        db.execute("CREATE TABLE IF NOT EXISTS cookies (name TEXT, host_key TEXT, encrypted_value BLOB)")
        db.executemany("INSERT INTO cookies (name, host_key) VALUES (?, ?)", rows)
    return os.path.join(path, "Cookies")


def test_remove_profile_logins_keeps_other_cookies(tmp_path):
    import sqlite3

    path = cookie_database(
        str(tmp_path),
        [
            ("Refresh-Token", "carta.example.org"),
            ("Refresh-Token", ".carta.example.org"),
            ("Refresh-Token", "other.example.org"),
            ("SID", ".google.com"),
        ],
    )

    auth._remove_profile_logins(str(tmp_path), "carta.example.org")

    with sqlite3.connect(path) as db:
        rows = sorted(db.execute("SELECT name, host_key FROM cookies").fetchall())
    assert rows == [("Refresh-Token", "other.example.org"), ("SID", ".google.com")]


def test_remove_profile_logins_without_a_database(tmp_path):
    auth._remove_profile_logins(str(tmp_path), "carta.example.org")


@pytest.mark.skipif(sys.platform == "win32", reason="Chrome locks profiles with a link on macOS and Linux")
@pytest.mark.parametrize(
    "target, expected",
    [
        (None, False),
        ("{host}-{pid}", True),
        ("{host}-99999999", False),
        ("other-host-{pid}", True),
    ],
)
def test_profile_in_use(tmp_path, target, expected):
    import socket

    if target is not None:
        os.symlink(target.format(host=socket.gethostname(), pid=os.getpid()), tmp_path / "SingletonLock")

    assert auth._profile_in_use(str(tmp_path)) is expected


def test_kept_profile_is_owner_only(isolated_logins):
    profile_dir = auth._open_profile(temporary=False)

    assert profile_dir == str(isolated_logins / "chrome-profile")
    if sys.platform != "win32":
        assert file_mode(profile_dir) == 0o700


def test_clear_browser_profile(isolated_logins):
    assert auth.clear_browser_profile() is False
    profile_dir = auth._open_profile(temporary=False)
    cookie_database(profile_dir, [("SID", ".google.com")])

    assert auth.clear_browser_profile() is True
    assert not os.path.exists(profile_dir)


def test_clear_browser_profile_in_use(mocker):
    auth._open_profile(temporary=False)
    mocker.patch("carta.auth._profile_in_use", return_value=True)

    with pytest.raises(CartaLoginFailed, match="in use"):
        auth.clear_browser_profile()


def test_cli_clear_browser(capsys):
    assert _cli.main(["auth", "clear-browser"]) == 1
    auth._open_profile(temporary=False)
    assert _cli.main(["auth", "clear-browser"]) == 0
    assert "Deleted the Chrome profile" in capsys.readouterr().out


def test_cli_login_with_a_temporary_profile(mocker):
    login = fake_browser_login(mocker)
    mocker.patch("sys.stdin", io.StringIO(""))

    assert _cli.main(["auth", "login", URL, "--temporary-profile"]) == 0

    assert login.call_args.kwargs["temporary_profile"] is True


def test_login_without_selenium_fails_before_chrome_opens(display, chrome, mocker):
    mocker.patch("carta.browser._require_selenium", side_effect=CartaBadSession("needs Selenium"))

    with pytest.raises(CartaBadSession, match="needs Selenium"):
        auth.login(URL)

    chrome.start.assert_not_called()


def test_refresh_url_refuses_a_redirect_to_https(mocker):
    session = config_session(mocker, response_with(301, headers={"Location": "https://carta.example.org/config"}))

    with pytest.raises(CartaBadUrl, match="Use the https:// URL"):
        auth._refresh_url(session, "http://carta.example.org")


def test_refresh_url_is_read_again_after_a_server_error(mocker):
    session = config_session(mocker, json_response({"message": "Bad gateway"}, 502))

    assert auth._refresh_url(session, URL) == URL + "/api/auth/refresh"
    auth._refresh_url(session, URL)
    assert session.get.call_count == 2


def test_refresh_url_compares_hosts_without_case(mocker):
    session = config_session(
        mocker, json_response({"apiAddress": URL + "/api", "tokenRefreshAddress": URL + "/api/auth/refresh"})
    )

    assert auth._refresh_url(session, "https://CARTA.Example.org") == URL + "/api/auth/refresh"


@pytest.mark.parametrize(
    "error",
    [
        auth.CartaBadUrl("redirects to HTTPS"),
        CartaLoginFailed("external login service"),
        auth.CartaBadRequest("invalid"),
    ],
)
def test_status_shows_other_logins_when_one_cannot_be_checked(mocker, error):
    auth._save_login(URL, "a")
    auth._save_login("https://other.example.org", "b")
    mocker.patch(
        "carta.auth._check",
        side_effect=lambda key, cookie: (_ for _ in ()).throw(error) if key == URL else ("bob", None, None),
    )

    logins = auth.status()

    assert [(login.url, login.valid) for login in logins] == [(URL, None), ("https://other.example.org", True)]


def test_login_without_a_username_from_the_controller(display, chrome, mocker):
    mocker.patch("carta.auth._check", return_value=(None, None, None))

    result = auth.login(URL)

    assert result.username is None and result.valid is True
