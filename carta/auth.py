"""This module stores the user's login to a CARTA controller, so that scripts can use the controller without a password.

:obj:`carta.auth.login` opens Chrome with a separate, temporary profile. You sign in to the controller with its usual login method (a username and password, Google or another single sign-on provider), and carta-python stores the login cookie that the controller sets. Login finishes on its own when the cookie appears or when you close Chrome, so it also works in a Jupyter notebook.

The stored login is kept in the system keyring if the optional ``keyring`` package is installed and a keyring is available (install ``carta-python[keyring]``), and otherwise in a file which only your user account can read. :obj:`carta.session.Session.interact` and :obj:`carta.session.Session.create` use it when no token is given. carta-python exchanges it for short-lived access tokens, renews them when they expire, and stores the updated cookie when the controller sends a new one.

.. note::
   The stored login gives a script the same access as your controller login. Treat it like a password: do not share it, and do not add an exported login to files which other people can read.

The same functions are available on the command line through the ``carta-python`` command::

    carta-python auth login https://carta.example.org/
    carta-python auth status
    carta-python auth export https://carta.example.org/
    carta-python auth import
    carta-python auth logout https://carta.example.org/

Where Python runs without a display, such as on JupyterHub or a cluster, Chrome cannot be shown to you. Log in on your own computer, export the login with :obj:`carta.auth.export_login` (``carta-python auth export URL``), and import it with :obj:`carta.auth.import_login` (``carta-python auth import``). You can also set the ``CARTA_REFRESH_TOKEN`` environment variable to an exported login or to a login cookie, or use :obj:`carta.auth.login_with_password` on a controller which uses local (PAM or LDAP) authentication.

By default the stored logins are kept in ``carta-python`` in the user's configuration directory (``$XDG_CONFIG_HOME`` or ``~/.config`` on Linux and macOS, ``%APPDATA%`` on Windows). Set ``CARTA_PYTHON_CONFIG_DIR`` to use another directory.
"""

import base64
import contextlib
import dataclasses
import datetime
import getpass
import json
import os
import sys
import tempfile
import time
import urllib.parse

import requests

from .token import BackendToken, ControllerToken, _url_for_display
from .util import (
    CartaBadResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaConnectionError,
    CartaLoginFailed,
    CartaRequestFailed,
    CartaTimeout,
    CartaValidationFailed,
    logger,
)

COOKIE_NAME = "Refresh-Token"
"""The name of the cookie in which the controller keeps the user's login."""

REFRESH_PATH = "/api/auth/refresh"
"""The path at which the controller exchanges the login cookie for an access token."""

PASSWORD_LOGIN_PATH = "/api/auth/login"
"""The path at which a controller with local authentication accepts a username and password."""

ENVIRONMENT_VARIABLE = "CARTA_REFRESH_TOKEN"
"""The environment variable which can hold a login, for computers where no login is stored."""

CONFIG_DIR_VARIABLE = "CARTA_PYTHON_CONFIG_DIR"
"""The environment variable which can set the directory where logins are stored."""

_KEYRING_SERVICE = "carta-python"
_STORE_FILE = "logins.json"
_EXPORT_PREFIX = "carta-login-v1:"
_POLL_INTERVAL = 0.5
_REQUEST_TIMEOUT = 30


@dataclasses.dataclass(frozen=True)
class LoginStatus:
    """The state of a login to a controller.

    Attributes
    ----------
    url : string
        The URL of the controller.
    storage : string
        Where the login is kept: ``"keyring"``, ``"file"`` or ``"environment"`` (the ``CARTA_REFRESH_TOKEN`` environment variable).
    expires : :obj:`datetime.datetime` or None
        When the login cookie expires, in local time, if the controller gave a date. The controller may end a login earlier.
    username : string or None
        The username returned by the controller, if the login was checked and accepted.
    valid : boolean or None
        Whether the controller accepted the login, or ``None`` if it was not checked.
    """

    url: str
    storage: str
    expires: datetime.datetime | None = None
    username: str | None = None
    valid: bool | None = None


# Storage


def _config_dir():
    """The directory where carta-python keeps its stored logins."""
    configured = os.environ.get(CONFIG_DIR_VARIABLE)
    if configured:
        return os.path.expanduser(configured)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "carta-python")


def _store_path():
    return os.path.join(_config_dir(), _STORE_FILE)


def _keyring_module():
    """Return the ``keyring`` module if it is installed and a usable keyring is available, or ``None``."""
    try:
        import keyring
        from keyring.backends import fail
    except Exception:
        return None
    try:
        backend = keyring.get_keyring()
    except Exception:
        return None
    if isinstance(backend, fail.Keyring):
        return None
    try:
        # The chainer backend has no backends of its own when none are usable.
        from keyring.backends import chainer

        if isinstance(backend, chainer.ChainerBackend) and not backend.backends:
            return None
    except Exception:
        pass
    return keyring


def _read_store():
    path = _store_path()
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise CartaLoginFailed(f"Could not read the stored logins in {path}: {e}") from e
    logins = data.get("logins") if isinstance(data, dict) else None
    return logins if isinstance(logins, dict) else {}


def _write_store(logins):
    """Write the stored logins to a file which only the owner can read."""
    directory = _config_dir()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = _store_path()
    fd, temporary = tempfile.mkstemp(prefix=".logins-", dir=directory)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with open(fd, "w") as f:
            json.dump({"version": 1, "logins": logins}, f, indent=2, sort_keys=True)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def _controller_url(url):
    """The normalised controller URL which is used as the key of a stored login.

    The scheme and host are lower case, and user information, the query string, the fragment and a trailing slash are left out.
    """
    if not isinstance(url, str):
        raise CartaValidationFailed(
            f"The controller URL must be a string, but a value of type {type(url).__name__} was provided."
        )
    base_url, _ = BackendToken.split_token_from_url(url)
    display = _url_for_display(base_url)
    if display is None:
        raise CartaBadUrl(
            "Could not parse the controller URL. Expected a URL with a scheme and a host, such as https://carta.example.org/."
        )
    parsed = urllib.parse.urlsplit(display)
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", ""))


def _expires_datetime(expires):
    if expires is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(expires)
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def _clean_expires(expires):
    """An expiry time in seconds since the epoch, or ``None`` for a cookie without one."""
    if expires is None:
        return None
    try:
        expires = int(expires)
    except (TypeError, ValueError):
        return None
    return expires if expires > 0 else None


def _save_login(url, cookie, expires=None):
    """Store a login cookie for a controller and return where it was stored."""
    key = _controller_url(url)
    expires = _clean_expires(expires)
    logins = _read_store()
    keyring = _keyring_module()
    entry = {"expires": expires}
    if keyring is not None:
        try:
            keyring.set_password(_KEYRING_SERVICE, key, cookie)
        except Exception as e:
            logger.warning(f"Could not store the login in the keyring, so it is stored in {_store_path()}: {e}")
            keyring = None
    if keyring is not None:
        entry["storage"] = "keyring"
    else:
        entry["storage"] = "file"
        entry["cookie"] = cookie
    logins[key] = entry
    _write_store(logins)
    return entry["storage"]


def _load_login(key, entry):
    """Return the stored login cookie of an entry in the store, or ``None``."""
    if entry.get("storage") == "keyring":
        keyring = _keyring_module()
        if keyring is None:
            logger.warning(f"The login for {key} is stored in the keyring, but no keyring is available.")
            return None
        try:
            return keyring.get_password(_KEYRING_SERVICE, key)
        except Exception as e:
            logger.warning(f"Could not read the login for {key} from the keyring: {e}")
            return None
    cookie = entry.get("cookie")
    return cookie if isinstance(cookie, str) and cookie else None


def _update_login(url, cookie, expires=None):
    """Store an updated login cookie which the controller sent. Errors are logged, not raised."""
    try:
        _save_login(url, cookie, expires)
    except Exception as e:
        logger.warning(f"Could not store the updated controller login: {e}")


def _parse_exported(line):
    """Return the URL, cookie and expiry time in an exported login line."""
    if not isinstance(line, str):
        raise CartaValidationFailed(
            f"The exported login must be a string, but a value of type {type(line).__name__} was provided."
        )
    line = line.strip()
    if not line.startswith(_EXPORT_PREFIX):
        raise CartaBadToken(
            f"This is not an exported carta-python login. An exported login starts with {_EXPORT_PREFIX!r}."
        )
    encoded = line[len(_EXPORT_PREFIX) :]
    try:
        data = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8"))
        url = data["url"]
        cookie = data["cookie"]
        if not (isinstance(url, str) and isinstance(cookie, str) and cookie):
            raise ValueError("the URL or the login is missing")
    except Exception as e:
        raise CartaBadToken(
            f"The exported login could not be read. Copy the whole line again. Error: {type(e).__name__}"
        ) from None
    return url, cookie, _clean_expires(data.get("expires"))


def _find_login(url):
    """Find the login to use for a controller URL.

    The ``CARTA_REFRESH_TOKEN`` environment variable takes precedence over a stored login.

    Returns
    -------
    tuple of :obj:`carta.token.ControllerToken` and boolean, or None
        The login, and whether it is stored on this computer (so that an updated cookie should be stored), or ``None`` if there is no login.
    """
    value = os.environ.get(ENVIRONMENT_VARIABLE, "").strip()
    if value:
        if value.startswith(_EXPORT_PREFIX):
            _, value, _ = _parse_exported(value)
        return ControllerToken(value), False
    try:
        key = _controller_url(url)
        entry = _read_store().get(key)
    except (CartaBadUrl, CartaLoginFailed) as e:
        logger.warning(f"Could not look up a stored controller login: {e}")
        return None
    if not isinstance(entry, dict):
        return None
    cookie = _load_login(key, entry)
    if cookie is None:
        return None
    return ControllerToken(cookie), True


# Controller requests


def _response_message(response):
    try:
        data = response.json()
    except ValueError:
        return None
    if isinstance(data, dict):
        message = data.get("message") or data.get("error")
        return str(message) if message else None
    return None


def _login_cookie(response):
    """Return the value and expiry time of a login cookie set by a response, or ``(None, None)``."""
    for cookie in response.cookies:
        if cookie.name == COOKIE_NAME and cookie.value:
            return cookie.value, cookie.expires
    return None, None


def _exchange_login(session, base_url, token, scripting=True):
    """Exchange a login cookie for an access token.

    Parameters
    ----------
    session : :obj:`requests.Session`
        The HTTP session used for the request.
    base_url : string
        The controller URL, without a trailing slash.
    token : :obj:`carta.token.ControllerToken`
        The login cookie.
    scripting : boolean
        Request an access token for the scripting interface.

    Returns
    -------
    dict
        ``access_token`` (string), ``expires_in`` (number of seconds, or ``None`` if the controller did not give one), ``username`` (string or ``None``), and ``cookie`` and ``cookie_expires``: an updated login cookie, if the controller sent one, and its expiry time in seconds since the epoch.

    Raises
    ------
    CartaBadToken
        If the controller did not accept the login.
    CartaTimeout
        If the controller did not answer in time.
    CartaConnectionError
        If the controller could not be reached.
    CartaBadRequest
        If the request could not be sent.
    CartaRequestFailed
        If the controller returned another error.
    CartaBadResponse
        If the response could not be decoded.
    """
    from .protocol import _request_error

    description = "Request for a controller access token"
    try:
        response = session.post(
            url=base_url + REFRESH_PATH,
            headers={"Content-Type": "application/json", "Cookie": f"{COOKIE_NAME}={token.string}"},
            data=json.dumps({"scripting": bool(scripting)}),
            timeout=_REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as e:
        raise _request_error(description, e) from e

    if response.status_code in (400, 401, 403):
        raise CartaBadToken(
            f"The controller did not accept the login (status {response.status_code}). "
            f"It may have expired or ended. Log in again with carta.auth.login({_url_for_display(base_url)!r}) "
            "or `carta-python auth login URL`."
        )
    if response.status_code != 200:
        message = _response_message(response) or "Unknown error."
        raise CartaRequestFailed(
            f"{description} failed with status {response.status_code}: {message}",
            status_code=response.status_code,
            backend_message=message,
        )
    try:
        data = response.json()
        access_token = data["access_token"]
        if not isinstance(access_token, str) or not access_token:
            raise ValueError("the access token is empty")
    except (ValueError, KeyError, TypeError) as e:
        raise CartaBadResponse(f"{description} received a response which could not be decoded.\nError: {e}") from e

    expires_in = data.get("expires_in")
    if not isinstance(expires_in, int | float) or isinstance(expires_in, bool):
        expires_in = None
    username = data.get("username")
    cookie, cookie_expires = _login_cookie(response)
    return {
        "access_token": access_token,
        "expires_in": expires_in,
        "username": username if isinstance(username, str) else None,
        "cookie": cookie,
        "cookie_expires": cookie_expires,
    }


def _password_login(url, username, password):
    """Sign in with a username and password and return the login cookie and its expiry time."""
    from .protocol import _request_error

    base_url, _ = BackendToken.split_token_from_url(url)
    description = "Login with a username and password"
    try:
        response = requests.post(
            url=base_url.rstrip("/") + PASSWORD_LOGIN_PATH,
            headers={"Content-Type": "application/json"},
            data=json.dumps({"username": username, "password": password}),
            timeout=_REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException as e:
        raise _request_error(description, e) from e

    if response.status_code in (401, 403):
        raise CartaLoginFailed(f"{description} failed: the controller did not accept the username or password.")
    if response.status_code == 404:
        raise CartaLoginFailed(
            f"{description} failed: this controller does not accept usernames and passwords (status 404). "
            "Use carta.auth.login, which signs in with the controller's own login page."
        )
    if response.status_code != 200:
        message = _response_message(response) or "Unknown error."
        raise CartaRequestFailed(
            f"{description} failed with status {response.status_code}: {message}",
            status_code=response.status_code,
            backend_message=message,
        )
    cookie, expires = _login_cookie(response)
    if not cookie:
        raise CartaBadResponse(f"{description} did not receive a response with the expected cookie.")
    return cookie, expires


def _check(url, cookie):
    """Ask the controller whether it accepts a login. Return the username, or ``None`` if the login is not accepted."""
    with requests.Session() as session:
        result = _exchange_login(session, _controller_url(url), ControllerToken(cookie), scripting=False)
    return result["username"] or ""


# Browser login


def _has_display():
    """Whether a browser window opened by this process can be shown to the user."""
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return True
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    return sys.platform in ("darwin", "win32")


def _no_display_message(url):
    return (
        "carta.auth.login needs a display to show Chrome, and this Python process has none "
        "(for example on JupyterHub, on a cluster or in an SSH session). Instead:\n"
        f"  - Log in on your own computer with `carta-python auth login {url}`, run `carta-python auth export {url}`, "
        "and import the line that it prints here with carta.auth.import_login(LINE) or `carta-python auth import`.\n"
        f"  - Or set the {ENVIRONMENT_VARIABLE} environment variable to an exported login.\n"
        "  - Or, if the controller uses local (PAM or LDAP) authentication, use "
        f"carta.auth.login_with_password({url!r}, USERNAME)."
    )


def _cookie_matches(cookie, host, path):
    """Whether a browser cookie is the controller's login cookie for this host and path."""
    if cookie.get("name") != COOKIE_NAME or not cookie.get("value"):
        return False
    domain = (cookie.get("domain") or "").lstrip(".").lower()
    if domain != host and not host.endswith("." + domain):
        return False
    cookie_path = cookie.get("path") or "/"
    return path.startswith(cookie_path.rstrip("/") + "/") or path == cookie_path


def _browser_cookies(driver):
    """Return all cookies in the browser, including those which the page cannot read."""
    try:
        return driver.execute_cdp_cmd("Storage.getCookies", {})["cookies"]
    except Exception:
        return driver.execute_cdp_cmd("Network.getAllCookies", {})["cookies"]


def _browser_is_open(driver):
    try:
        return bool(driver.window_handles)
    except Exception:
        return False


def _wait_for_cookie(driver, url, timeout):
    """Wait until the browser has the controller's login cookie, the browser is closed or the timeout ends."""
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/") + REFRESH_PATH
    deadline = time.monotonic() + timeout
    while True:
        try:
            cookies = _browser_cookies(driver)
        except Exception:
            cookies = None
        if cookies is None:
            if not _browser_is_open(driver):
                raise CartaLoginFailed("Chrome was closed before the login finished. Nothing was stored.")
        else:
            for cookie in cookies:
                if _cookie_matches(cookie, host, path):
                    return cookie["value"], cookie.get("expires")
            if not _browser_is_open(driver):
                raise CartaLoginFailed("Chrome was closed before the login finished. Nothing was stored.")
        if time.monotonic() > deadline:
            raise CartaTimeout(f"The login did not finish within {timeout} seconds. Nothing was stored.")
        time.sleep(_POLL_INTERVAL)


def _open_login_browser(profile_dir, browser_path, driver_path):
    from .browser import Chrome

    return Chrome(
        headless=False,
        browser_path=browser_path,
        driver_path=driver_path,
        options=[f"--user-data-dir={profile_dir}", "--no-first-run", "--no-default-browser-check"],
    )


def _validate_timeout(timeout):
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise CartaValidationFailed(f"timeout must be a positive number of seconds, but {timeout!r} was provided.")


def login(url, timeout=600, browser_path=None, driver_path=None):
    """Log in to a controller in Chrome and store the login on this computer.

    Chrome opens the controller with a separate, temporary profile, which is deleted afterwards. Sign in with the controller's usual login method. The function returns as soon as the controller has set its login cookie, and Chrome is closed. If you close Chrome first, nothing is stored. No key press is needed, so this also works in a Jupyter notebook.

    This needs the optional Selenium dependency (``carta-python[browser]``), Chrome, and a display. Where Python runs without a display, an error explains the alternatives: :obj:`carta.auth.import_login`, the ``CARTA_REFRESH_TOKEN`` environment variable, or :obj:`carta.auth.login_with_password`.

    The stored login gives scripts the same access as your controller login; treat it like a password.

    Parameters
    ----------
    url : string
        The URL of the controller, such as ``"https://carta.example.org/"``.
    timeout : number, optional
        How many seconds to wait for the login to finish. The default is 600.
    browser_path : string or path object, optional
        A path to a custom Chrome or Chromium executable.
    driver_path : string or path object, optional
        A path to a custom chromedriver executable.

    Returns
    -------
    :obj:`carta.auth.LoginStatus`
        The stored login, checked with the controller.

    Raises
    ------
    CartaValidationFailed
        If a parameter is invalid.
    CartaBadUrl
        If the URL cannot be parsed.
    CartaLoginFailed
        If there is no display, or Chrome was closed before the login finished.
    CartaTimeout
        If the login did not finish in time.
    CartaBadSession
        If Selenium is not installed.
    CartaBadToken
        If the controller does not accept the new login.
    """
    key = _controller_url(url)
    _validate_timeout(timeout)
    if not _has_display():
        raise CartaLoginFailed(_no_display_message(key))

    with tempfile.TemporaryDirectory(prefix="carta-python-login-") as profile_dir:
        browser = _open_login_browser(profile_dir, browser_path, driver_path)
        try:
            browser._open(key + "/")
            cookie, expires = _wait_for_cookie(browser.driver, key, timeout)
        finally:
            browser._close_after_error()

    username = _check(key, cookie)
    storage = _save_login(key, cookie, expires)
    return LoginStatus(key, storage, _expires_datetime(_clean_expires(expires)), username, True)


def login_with_password(url, username):
    """Log in to a controller with a username and password and store the login on this computer.

    This works only with controllers which use local (PAM or LDAP) authentication. You are asked for the password; it is not stored.

    Parameters
    ----------
    url : string
        The URL of the controller.
    username : string
        The username.

    Returns
    -------
    :obj:`carta.auth.LoginStatus`
        The stored login.

    Raises
    ------
    CartaValidationFailed
        If a parameter is invalid.
    CartaBadUrl
        If the URL cannot be parsed.
    CartaLoginFailed
        If the controller did not accept the username and password, or does not accept passwords.
    CartaTimeout
        If the controller did not answer in time.
    CartaConnectionError
        If the controller could not be reached.
    CartaRequestFailed
        If the controller returned another error.
    CartaBadResponse
        If the response did not contain a login cookie.
    """
    key = _controller_url(url)
    if not isinstance(username, str) or not username:
        raise CartaValidationFailed("username must be a non-empty string.")
    password = getpass.getpass(f"CARTA password for {username} at {key}: ")
    cookie, expires = _password_login(key, username, password)
    storage = _save_login(key, cookie, expires)
    return LoginStatus(key, storage, _expires_datetime(_clean_expires(expires)), username, True)


def status(url=None, check=True):
    """Show the logins stored on this computer.

    A login in the ``CARTA_REFRESH_TOKEN`` environment variable is included when ``url`` is given, because it is used for every controller.

    Parameters
    ----------
    url : string, optional
        Show only the login for this controller.
    check : boolean, optional
        Ask each controller whether it still accepts the login. The default is ``True``.

    Returns
    -------
    list of :obj:`carta.auth.LoginStatus`
        The logins. The list is empty if no login is stored.
    """
    key = _controller_url(url) if url is not None else None
    results = []
    if key is not None and os.environ.get(ENVIRONMENT_VARIABLE, "").strip():
        token, _ = _find_login(key)
        results.append(_status_for(key, "environment", None, token.string, check))
        return results
    for stored_key, entry in sorted(_read_store().items()):
        if key is not None and stored_key != key:
            continue
        if not isinstance(entry, dict):
            continue
        cookie = _load_login(stored_key, entry)
        expires = _expires_datetime(_clean_expires(entry.get("expires")))
        results.append(_status_for(stored_key, entry.get("storage", "file"), expires, cookie, check))
    return results


def _status_for(key, storage, expires, cookie, check):
    if cookie is None:
        return LoginStatus(key, storage, expires, None, False)
    if not check:
        return LoginStatus(key, storage, expires)
    try:
        username = _check(key, cookie)
    except CartaBadToken:
        return LoginStatus(key, storage, expires, None, False)
    except (CartaConnectionError, CartaTimeout, CartaRequestFailed, CartaBadResponse) as e:
        logger.warning(f"Could not check the login for {key}: {e}")
        return LoginStatus(key, storage, expires)
    return LoginStatus(key, storage, expires, username, True)


def logout(url):
    """Remove the login for a controller from this computer.

    This removes only the copy stored by carta-python. It does not change the ``CARTA_REFRESH_TOKEN`` environment variable or logins in your own browser.

    Parameters
    ----------
    url : string
        The URL of the controller.

    Returns
    -------
    boolean
        Whether a stored login was removed.
    """
    key = _controller_url(url)
    logins = _read_store()
    entry = logins.pop(key, None)
    if entry is None:
        return False
    if isinstance(entry, dict) and entry.get("storage") == "keyring":
        keyring = _keyring_module()
        if keyring is not None:
            try:
                keyring.delete_password(_KEYRING_SERVICE, key)
            except Exception as e:
                logger.warning(f"Could not remove the login for {key} from the keyring: {e}")
    _write_store(logins)
    return True


def export_login(url):
    """Export the stored login for a controller as one line of text, to import it on another computer.

    The line contains the login itself, so treat it like a password: paste it only where you would type your password, and do not save it in a notebook or in a file which other people can read.

    Parameters
    ----------
    url : string
        The URL of the controller.

    Returns
    -------
    string
        The exported login.

    Raises
    ------
    CartaBadToken
        If no login is stored for the controller.
    """
    key = _controller_url(url)
    entry = _read_store().get(key)
    cookie = _load_login(key, entry) if isinstance(entry, dict) else None
    if cookie is None:
        raise CartaBadToken(f"No login is stored for {key}. Log in first with carta.auth.login({key!r}).")
    data = {"url": key, "cookie": cookie, "expires": _clean_expires(entry.get("expires"))}
    encoded = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return _EXPORT_PREFIX + encoded.rstrip("=")


def import_login(line=None, check=True):
    """Store a login which was exported with :obj:`carta.auth.export_login`.

    Parameters
    ----------
    line : string, optional
        The exported login. If it is omitted, you are asked to paste it, and it is not shown while you type.
    check : boolean, optional
        Ask the controller whether it accepts the login before it is stored. The default is ``True``.

    Returns
    -------
    :obj:`carta.auth.LoginStatus`
        The stored login.

    Raises
    ------
    CartaBadToken
        If the line is not an exported login, or the controller does not accept it.
    """
    if line is None:
        line = getpass.getpass("Paste the exported carta-python login: ")
    url, cookie, expires = _parse_exported(line)
    key = _controller_url(url)
    username = _check(key, cookie) if check else None
    storage = _save_login(key, cookie, expires)
    return LoginStatus(key, storage, _expires_datetime(expires), username, True if check else None)
