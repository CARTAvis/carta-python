"""This module stores the user's login to a CARTA controller, so that scripts can use the controller without a password.

:obj:`carta.auth.login` opens Chrome with a separate profile, as an ordinary browser rather than under automation, so that Google and other identity providers allow the sign-in. You sign in to the controller with its usual login method (a username and password, Google or another single sign-on provider), and carta-python stores the login cookie that the controller sets. Login finishes on its own when Chrome has saved the cookie or when you quit Chrome, so it also works in a Jupyter notebook. The profile is kept between logins, so that your sign-in with the identity provider is remembered; :obj:`carta.auth.clear_browser_profile` deletes it. A controller which uses an external login service is not supported.

The stored login is kept in the system keyring if the optional ``keyring`` package is installed and a keyring is available (install ``carta-python[keyring]``), and otherwise in a file which only your user account can read. :obj:`carta.session.Session.interact` and :obj:`carta.session.Session.create` use it when no token is given. carta-python exchanges it for short-lived access tokens, renews them when they expire, and stores the updated cookie when the controller sends a new one.

.. note::
   The stored login gives a script the same access as your controller login. Treat it like a password: do not share it, and do not add an exported login to files which other people can read.

The same functions are available on the command line through the ``carta-python`` command::

    carta-python auth login https://carta.example.org/
    carta-python auth status
    carta-python auth export https://carta.example.org/
    carta-python auth import
    carta-python auth logout https://carta.example.org/
    carta-python auth clear-browser

Where Python runs without a display, such as on JupyterHub or a cluster, Chrome cannot be shown to you. Log in on your own computer, export the login with :obj:`carta.auth.export_login` (``carta-python auth export URL``), and import it with :obj:`carta.auth.import_login` (``carta-python auth import``). You can also set the ``CARTA_REFRESH_TOKEN`` environment variable to an exported login, which is used only for its own controller, or use :obj:`carta.auth.login_with_password` on a controller which uses local (PAM or LDAP) authentication. A bare login cookie in the environment variable is sent to every controller URL which is used without a token.

How long a login lasts depends on the controller. With single sign-on (OIDC), a login can end after a period without use, often less than an hour, and the controller replaces the cookie when it renews the login; a stored login is updated, but a login in the environment variable is not.

By default the stored logins are kept in ``carta-python`` in the user's configuration directory (``$XDG_CONFIG_HOME`` or ``~/.config`` on Linux and macOS, ``%APPDATA%`` on Windows). Set ``CARTA_PYTHON_CONFIG_DIR`` to use another directory.
"""

from __future__ import annotations


import base64
import contextlib
import dataclasses
import datetime
import getpass
import json
import os
import selectors
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse

import requests

if sys.platform != "win32":
    import fcntl

from .token import BackendToken, ControllerToken, _url_for_display
from .units import _is_finite, _is_number
from .util import (
    CartaBadResponse,
    CartaBadRequest,
    CartaBadSession,
    CartaBadToken,
    CartaBadUrl,
    CartaConnectionError,
    CartaLoginFailed,
    CartaRequestFailed,
    CartaTimeout,
    CartaValidationFailed,
    _CartaScriptingRefused,
    logger,
)

COOKIE_NAME = "Refresh-Token"
"""The name of the cookie in which the controller keeps the user's login."""

REFRESH_PATH = "/api/auth/refresh"
"""The default path at which the controller exchanges the login cookie for an access token. A controller with another API address gives its own path in its configuration."""

CONFIG_PATH = "/config"
"""The path of the controller's public configuration, which gives the address at which logins are renewed."""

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


def _private_directory(directory):
    """Create a directory which only the owner can use, if it does not exist, and return it."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    if sys.platform != "win32":
        with contextlib.suppress(OSError):
            os.chmod(directory, 0o700)
    return directory


# A process waits this long for another one to finish changing the stored logins, in seconds.
_STORE_LOCK_WAIT = 30


@contextlib.contextmanager
def _store_lock():
    """Hold a lock on the stored logins, so that processes which change them at the same time do not lose a change."""
    directory = _private_directory(_config_dir())
    with open(os.path.join(directory, ".logins.lock"), "a+b") as f:
        deadline = time.monotonic() + _STORE_LOCK_WAIT
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if time.monotonic() > deadline:
                    raise CartaLoginFailed(
                        f"Another process has been changing the stored logins in {directory} for "
                        f"{_STORE_LOCK_WAIT} seconds. Try again."
                    ) from e
                time.sleep(0.05)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _write_store(logins):
    """Write the stored logins to a file which only the owner can read. Call this while holding :obj:`_store_lock`."""
    directory = _private_directory(_config_dir())
    path = _store_path()
    fd, temporary = tempfile.mkstemp(prefix=".logins-", dir=directory)
    try:
        with open(fd, "w") as f:
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), 0o600)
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
    if parsed.scheme.lower() not in ("http", "https"):
        raise CartaBadUrl(
            f"The controller URL must start with http:// or https://, not {parsed.scheme}://. For example https://carta.example.org/."
        )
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
    except (TypeError, ValueError, OverflowError):
        # OverflowError: an infinite expiry time.
        return None
    return expires if expires > 0 else None


def _keyring_error(e):
    """Describe a keyring error. A Windows error is given by its number, because its text is in the system's code page."""
    code = getattr(e, "winerror", None)
    if code is not None:
        return f"{type(e).__name__}, Windows error {code}"
    return str(e) or type(e).__name__


def _save_login(url, cookie, expires=None):
    """Store a login cookie for a controller and return where it was stored."""
    key = _controller_url(url)
    expires = _clean_expires(expires)
    with _store_lock():
        return _save_login_locked(key, cookie, expires)


def _save_login_locked(key, cookie, expires):
    logins = _read_store()
    keyring = _keyring_module()
    entry = {"expires": expires}
    if keyring is not None:
        try:
            keyring.set_password(_KEYRING_SERVICE, key, cookie)
        except Exception as e:
            logger.warning(
                f"Could not store the login in the keyring, so it is stored in {_store_path()}: {_keyring_error(e)}"
            )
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
            logger.warning(f"Could not read the login for {key} from the keyring: {_keyring_error(e)}")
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


def _validate_cookie(value):
    """Check that a login cookie can be sent in a request header, without showing it in an error message."""
    if (
        not isinstance(value, str)
        or not value
        or any(c in value for c in ' \t\r\n;,"\\')
        or not value.isascii()
        or not value.isprintable()
    ):
        raise CartaBadToken(
            "The controller login is not a valid cookie value: it is empty, or it contains spaces, line breaks or other "
            "characters which a cookie cannot contain. Copy it again, or log in again."
        )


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
        if not value.startswith(_EXPORT_PREFIX):
            return ControllerToken(value), False
        exported_url, cookie, _ = _parse_exported(value)
        # An exported login is sent only to the controller for which it was exported.
        if _controller_url(exported_url) == _controller_url(url):
            return ControllerToken(cookie), False
        logger.info(
            f"The login in {ENVIRONMENT_VARIABLE} is for {_controller_url(exported_url)}, not for {_controller_url(url)}, so it is not used."
        )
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


def _response_data(response):
    """The JSON object of a response, or an empty dictionary."""
    try:
        data = response.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _response_message(response):
    data = _response_data(response)
    message = data.get("message") or data.get("error")
    return str(message) if message else None


def _response_code(response):
    """The machine-readable error code which newer controllers add to an error response, or ``None``."""
    code = _response_data(response).get("code")
    return code if isinstance(code, str) else None


def _login_cookie(response):
    """Return the value and expiry time of a login cookie set by a response, or ``(None, None)``."""
    for cookie in response.cookies:
        if cookie.name == COOKIE_NAME and cookie.value:
            return cookie.value, cookie.expires
    return None, None


_UNSUPPORTED_LOGIN = (
    "This controller uses an external login service, which carta-python does not support. "
    "Use a backend token instead, or ask the controller's administrator."
)

# The renewal URL of each controller, read from its public configuration once per process.
_refresh_urls = {}


def _origin(url):
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme.lower(), parsed.netloc.lower()


def _refuse_https_redirect(response, base_url):
    """Raise :obj:`carta.util.CartaBadUrl` if an http:// controller URL redirects to HTTPS."""
    if response.status_code not in (301, 302, 303, 307, 308) or not base_url.lower().startswith("http://"):
        return
    if response.headers.get("Location", "").lower().startswith("https://"):
        raise CartaBadUrl(
            f"The controller redirects to HTTPS. Use the https:// URL instead of {_url_for_display(base_url)}."
        )


def _refresh_url(session, base_url):
    """The URL at which a controller renews logins.

    It is read from the controller's public configuration at ``/config``, because the controller's API address can be changed. If the configuration cannot be read, the default path is used.

    Raises
    ------
    CartaLoginFailed
        If the controller uses an external login service, which carta-python does not support.
    CartaBadUrl
        If an http:// controller URL redirects to HTTPS.
    """
    url = _refresh_urls.get(base_url)
    if url is not None:
        return url
    default = base_url + REFRESH_PATH
    try:
        response = session.get(
            url=base_url + CONFIG_PATH,
            headers={"Accept": "application/json"},
            timeout=_REQUEST_TIMEOUT,
            allow_redirects=False,
        )
    except requests.exceptions.RequestException as e:
        # Not cached, so that the configuration is read again on the next request.
        logger.debug(f"Could not read the controller configuration: {e}")
        return default
    _refuse_https_redirect(response, base_url)
    if response.status_code not in (200, 404):
        # Not cached, because the error may be temporary. A controller without /config gives 404.
        logger.debug(f"Could not read the controller configuration (status {response.status_code}).")
        return default
    config = _response_data(response) if response.status_code == 200 else {}
    refresh = config.get("tokenRefreshAddress")
    api = config.get("apiAddress")
    if not isinstance(refresh, str) or not refresh:
        url = default
    else:
        if isinstance(api, str) and refresh != f"{api}/auth/refresh":
            raise CartaLoginFailed(_UNSUPPORTED_LOGIN)
        url = urllib.parse.urljoin(base_url + "/", refresh)
        # The login cookie belongs to the controller's host, so it must not be sent anywhere else.
        if _origin(url) != _origin(base_url):
            raise CartaLoginFailed(_UNSUPPORTED_LOGIN)
    _refresh_urls[base_url] = url
    return url


# A renewal which waits for another renewal of the same OIDC login is retried after these delays, in seconds.
_RENEWAL_RETRY_DELAYS = (1, 2, 4)
_RENEWAL_IN_PROGRESS_MESSAGES = ("Timed out waiting to acquire lock", "Locking error")


def _renewal_in_progress(response):
    if response.status_code == 503 and _response_code(response) == "refresh_in_progress":
        return True
    return response.status_code == 500 and _response_message(response) in _RENEWAL_IN_PROGRESS_MESSAGES


def _scripting_refused_message(code, message):
    """What to tell the user when the controller does not allow scripting, or ``None`` if it allows it."""
    if code == "scripting_not_permitted":
        return "scripting is not turned on for your account. Turn it on in the controller's dashboard."
    if code == "scripting_disabled" or (message and "Scripting access not enabled" in message):
        # Controllers where users turn scripting on themselves also give this code, so the dashboard is mentioned first.
        return (
            "scripting is not enabled on this controller or for your account. If the controller's dashboard has a "
            "setting to allow scripting, turn it on there; otherwise ask the controller's administrator."
        )
    return None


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
    CartaBadUrl
        If the controller redirects an http:// URL to HTTPS.
    CartaLoginFailed
        If the controller uses an external login service, which carta-python does not support.
    CartaTimeout
        If the controller did not answer in time.
    CartaConnectionError
        If the controller could not be reached.
    CartaBadRequest
        If the request could not be sent.
    CartaRequestFailed
        If the controller does not allow scripting, or returned another error.
    CartaBadResponse
        If the response could not be decoded.
    """
    from .protocol import _request_error

    _validate_cookie(token.string)
    description = "Request for a controller access token"
    url = _refresh_url(session, base_url)
    for delay in (*_RENEWAL_RETRY_DELAYS, None):
        try:
            response = session.post(
                url=url,
                # Without exactly this Accept header, a controller with OIDC login answers errors with a redirect.
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Cookie": f"{COOKIE_NAME}={token.string}",
                },
                data=json.dumps({"scripting": bool(scripting)}),
                timeout=_REQUEST_TIMEOUT,
                allow_redirects=False,
            )
        except requests.exceptions.RequestException as e:
            raise _request_error(description, e) from e
        if delay is None or not _renewal_in_progress(response):
            break
        # Another script is renewing the same login, and the controller lets only one renewal run at a time.
        logger.info(f"Another renewal of this login is in progress; trying again in {delay} seconds.")
        time.sleep(delay)

    message = _response_message(response)
    code = _response_code(response)
    log_in_again = (
        f"Log in again with carta.auth.login({_url_for_display(base_url)!r}) or `carta-python auth login URL`."
    )
    _refuse_https_redirect(response, base_url)
    refused = _scripting_refused_message(code, message) if response.status_code in (403, 500) else None
    if refused:
        raise _CartaScriptingRefused(
            f"{description} failed: {refused}",
            status_code=response.status_code,
            backend_message=refused[0].upper() + refused[1:],
        )
    if response.status_code == 501:
        raise CartaLoginFailed(_UNSUPPORTED_LOGIN)
    if _renewal_in_progress(response):
        raise CartaRequestFailed(
            f"{description} failed: another renewal of this login is still in progress. Try again shortly.",
            status_code=response.status_code,
            backend_message=message,
        )
    if response.status_code == 403 and message and "group" in message:
        # An OIDC login of a user who is not in the group which the controller requires. Logging in again does not help.
        raise CartaBadToken(f"The controller did not accept the login: {message}. Ask the controller's administrator.")
    if response.status_code in (400, 401, 403) or 300 <= response.status_code < 400:
        raise CartaBadToken(
            f"The controller did not accept the login (status {response.status_code}). It may have expired or ended. "
            + log_in_again
        )
    if response.status_code == 500 and message and "identity provider" in message:
        # The identity provider ended the login, for example after a period without use, or could not be reached.
        raise CartaBadToken(
            f"The controller could not renew the login: {message}. The login may have ended, or the identity "
            "provider may be unreachable. " + log_in_again
        )
    if response.status_code != 200:
        message = message or "Unknown error."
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
    # NaN or infinity would stop the renewal before expiry, and 0 or less would renew on every request. Without
    # an expiry time the token is renewed when the controller refuses it.
    if not (_is_number(expires_in) and _is_finite(expires_in) and expires_in > 0):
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
    base_url = base_url.rstrip("/")
    description = "Login with a username and password"
    # The login address is next to the renewal address, under the controller's API address.
    login_url = _refresh_url(requests, base_url).removesuffix("/refresh") + "/login"
    try:
        response = requests.post(
            url=login_url,
            headers={"Content-Type": "application/json"},
            data=json.dumps({"username": username, "password": password}),
            timeout=_REQUEST_TIMEOUT,
            allow_redirects=False,
        )
    except requests.exceptions.RequestException as e:
        raise _request_error(description, e) from e

    _refuse_https_redirect(response, base_url)
    if response.status_code == 501:
        raise CartaLoginFailed(_UNSUPPORTED_LOGIN)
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
    """Ask the controller whether it accepts a login.

    Returns
    -------
    tuple
        The username (``None`` if the controller did not give one), and the updated login cookie and its expiry time if the controller replaced the cookie, as a controller with OIDC login does when it renews a login, or ``None`` and ``None``.
    """
    with requests.Session() as session:
        result = _exchange_login(session, _controller_url(url), ControllerToken(cookie), scripting=False)
    return result["username"], result["cookie"], result["cookie_expires"]


# Browser login
#
# Chrome is started as an ordinary program, not through chromedriver, because identity providers such as Google refuse
# to sign in in a browser which is controlled by automation. carta-python only asks Chrome for its cookies through the
# DevTools protocol, and does not attach to the page. chromedriver is not used, so that the login also works where it
# cannot run, for example on Windows with Smart App Control.
#
# On macOS and Linux, the DevTools connection is a pipe which only this process holds. On Windows, Python cannot pass
# the pipe to Chrome, so Chrome listens on a port of 127.0.0.1 until the login ends.

_DEVTOOLS_TIMEOUT = 30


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
        "and import the line that it prints here with carta.auth.import_login() or `carta-python auth import`.\n"
        f"  - Or set the {ENVIRONMENT_VARIABLE} environment variable to an exported login.\n"
        "  - Or, if the controller uses local (PAM or LDAP) authentication, use "
        f"carta.auth.login_with_password({url!r}, USERNAME)."
    )


def _cookie_matches(cookie, host, path):
    """Whether a browser cookie is the controller's login cookie for this host and path.

    Only a cookie of the host itself is accepted, not one which another host set for a parent domain.
    """
    if cookie.get("name") != COOKIE_NAME or not cookie.get("value"):
        return False
    domain = (cookie.get("domain") or "").lower()
    if domain.lstrip(".") != host:
        return False
    cookie_path = cookie.get("path") or "/"
    return path.startswith(cookie_path.rstrip("/") + "/") or path == cookie_path


def _home_is_the_users():
    """Whether ``HOME`` is not set, or is the home directory of the user who runs Python.

    If this cannot be told, for example because ``HOME`` is empty or relative or the user cannot be looked up, the answer is ``False``.
    """
    home = os.environ.get("HOME")
    if home is None:
        return True
    if not os.path.isabs(home):
        return False
    try:
        import pwd

        users = pwd.getpwuid(os.getuid()).pw_dir
        # samefile also matches paths which differ only in case, on a file system which ignores case.
        return bool(users) and os.path.samefile(home, users)
    except (ImportError, KeyError, OSError):
        return False


def _chrome_cookie_flags():
    """Chrome options for the key with which Chrome encrypts the cookies in the profile.

    Both Chrome processes get the same options, so that the headless Chrome which reads the login can decrypt the cookies written by the Chrome in which the user signed in. On macOS and Windows, Chrome uses the system's key (the Keychain, or the Windows data protection API). On Linux, it uses its basic store, whose key is fixed, so the profile is protected only by the permissions of its directory.

    On macOS, if ``HOME`` is set to another directory, Chrome cannot find the Keychain and macOS asks the user what to do, so Chrome uses a fixed key instead.
    """
    if sys.platform.startswith("linux"):
        return ["--password-store=basic"]
    if sys.platform == "darwin" and not _home_is_the_users():
        return ["--use-mock-keychain"]
    return []


def _find_chrome(browser_path):
    """The path of the Chrome executable."""
    if browser_path is not None:
        try:
            path = os.fspath(browser_path)
        except TypeError:
            path = None
        if not isinstance(path, str) or not path:
            raise CartaValidationFailed(
                f"browser_path must be a path as a string or a path object, but {browser_path!r} was provided."
            )
        return path
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
    ]
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if os.environ.get(variable):
            candidates.append(os.path.join(os.environ[variable], "Google", "Chrome", "Application", "chrome.exe"))
    for candidate in candidates:
        found = candidate if os.path.isabs(candidate) and os.path.exists(candidate) else shutil.which(candidate)
        if found:
            return found
    # Selenium Manager finds Chrome elsewhere, or downloads Chrome for Testing. It is tried last because application
    # control, such as Smart App Control on Windows, can block it.
    try:
        from selenium.webdriver.common.selenium_manager import SeleniumManager
    except ImportError:
        raise CartaLoginFailed(
            "Could not find Chrome. Install Chrome, or give its path with browser_path. With the browser extra "
            '(pip install "carta-python[browser]"), Selenium Manager can also find Chrome or download it.'
        ) from None
    try:
        path = SeleniumManager().binary_paths(["--browser", "chrome"]).get("browser_path")
        if path:
            return path
    except Exception as e:
        logger.debug(f"Selenium Manager could not find Chrome: {e}")
    raise CartaLoginFailed("Could not find Chrome. Install Chrome, or give its path with browser_path.")


def _websocket_module():
    """The websocket-client module, which reads the login from Chrome on Windows."""
    try:
        import websocket
    except ImportError as e:
        raise CartaBadSession(
            "Logging in on Windows needs websocket-client, which the browser extra installs: "
            'pip install --upgrade "carta-python[browser]"'
        ) from e
    return websocket


class _DevToolsUnavailable(Exception):
    """Chrome cannot be asked through DevTools yet, or any more."""


def _devtools_message(data):
    """Decode a DevTools message, which must be a JSON object."""
    try:
        message = json.loads(data)
    except ValueError as e:
        raise _DevToolsUnavailable(f"Chrome sent a message which could not be read: {e}") from e
    if not isinstance(message, dict):
        raise _DevToolsUnavailable(f"Chrome sent a message which is not a JSON object: {message!r}")
    return message


class _DevTools:
    """A connection to the DevTools protocol of a Chrome started by :obj:`carta.auth._start_chrome`."""

    def __init__(self, process, pipe=None, profile_dir=None):
        self.process = process
        self._pipe = pipe  # (read_fd, write_fd) on macOS and Linux
        self._profile_dir = profile_dir  # for the port file on Windows
        self._socket = None
        self._buffer = b""
        self._next_id = 0

    def _connect(self):
        if self._pipe is not None or self._socket is not None:
            return
        websocket = _websocket_module()
        try:
            with open(os.path.join(self._profile_dir, "DevToolsActivePort")) as f:
                port, path = f.read().split()[:2]
            address = f"ws://127.0.0.1:{int(port)}{path}"
        except (OSError, ValueError) as e:
            raise _DevToolsUnavailable("Chrome is not listening yet") from e
        try:
            self._socket = websocket.create_connection(address, timeout=_DEVTOOLS_TIMEOUT, suppress_origin=True)
        except Exception as e:
            raise _DevToolsUnavailable(str(e)) from e

    def _drop_socket(self):
        """Close the WebSocket after an error, so that the next call connects again."""
        if self._socket is not None:
            with contextlib.suppress(Exception):
                self._socket.close()
            self._socket = None

    def _send(self, message):
        data = json.dumps(message)
        try:
            if self._pipe is not None:
                os.write(self._pipe[1], data.encode() + b"\0")
            else:
                self._socket.send(data)
        except Exception as e:
            self._drop_socket()
            raise _DevToolsUnavailable(str(e)) from e

    def _receive(self, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _DevToolsUnavailable("Chrome did not answer in time")
        if self._pipe is None:
            try:
                self._socket.settimeout(remaining)
                return _devtools_message(self._socket.recv())
            except Exception as e:
                # A reply which comes after a timeout would be read as the reply to the next command.
                self._drop_socket()
                raise _DevToolsUnavailable(str(e)) from e
        with selectors.DefaultSelector() as selector:
            selector.register(self._pipe[0], selectors.EVENT_READ)
            while b"\0" not in self._buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _DevToolsUnavailable("Chrome did not answer in time")
                if selector.select(remaining):
                    try:
                        chunk = os.read(self._pipe[0], 65536)
                    except OSError as e:
                        raise _DevToolsUnavailable(str(e)) from e
                    if not chunk:
                        raise _DevToolsUnavailable("Chrome closed the connection")
                    self._buffer += chunk
        message, _, self._buffer = self._buffer.partition(b"\0")
        return _devtools_message(message)

    def call(self, method, timeout=_DEVTOOLS_TIMEOUT):
        """Send a command without parameters to the browser and return its result."""
        self._connect()
        self._next_id += 1
        command_id = self._next_id
        self._send({"id": command_id, "method": method})
        deadline = time.monotonic() + timeout
        while True:
            reply = self._receive(deadline)
            if reply.get("id") == command_id:
                break
        if "error" in reply:
            raise CartaLoginFailed(f"Chrome refused {method}: {reply['error'].get('message')}")
        return reply.get("result", {})

    def find_cookie(self, host, path, timeout=_DEVTOOLS_TIMEOUT):
        """The login cookie for the host and path in Chrome, or ``None``."""
        for cookie in self.call("Storage.getCookies", timeout)["cookies"]:
            if _cookie_matches(cookie, host, path):
                return cookie
        return None

    def close(self):
        self._drop_socket()
        if self._pipe is not None:
            for fd in self._pipe:
                with contextlib.suppress(OSError):
                    os.close(fd)
            self._pipe = None


def _start_chrome(chrome, profile_dir, url, headless=False, cookie_flags=None):
    """Start Chrome with DevTools enabled, and return a :obj:`carta.auth._DevTools` connection to it.

    *cookie_flags* are the options from :obj:`carta.auth._chrome_cookie_flags`. A login passes the same ones to both of its Chrome processes; by default they are computed here.
    """
    if cookie_flags is None:
        cookie_flags = _chrome_cookie_flags()
    args = [
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        *cookie_flags,
    ]
    args += ["--headless=new"] if headless else ["--hide-crash-restore-bubble", "--new-window"]
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            os.remove(os.path.join(profile_dir, "DevToolsActivePort"))
        try:
            process = subprocess.Popen(
                [chrome, *args, "--remote-debugging-port=0", url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            raise CartaLoginFailed(f"Could not start Chrome ({chrome}): {e}") from e
        return _DevTools(process, profile_dir=profile_dir)

    # Chrome reads commands from file descriptor 3 and writes replies to 4. Python, which is sure to be there, puts
    # the pipe ends there and then runs Chrome in the same process. A shell is not used: the shell of many Linux systems
    # does not accept descriptors above 9. The ends are first moved above 4, so that one is not overwritten by the other.
    executable = shutil.which(chrome)
    if executable is None or not sys.executable:
        raise CartaLoginFailed(f"Could not start Chrome ({chrome}): it is not an executable file.")
    to_chrome, from_chrome = os.pipe(), os.pipe()
    child_read = fcntl.fcntl(to_chrome[0], fcntl.F_DUPFD_CLOEXEC, 5)
    child_write = fcntl.fcntl(from_chrome[1], fcntl.F_DUPFD_CLOEXEC, 5)
    for fd in (to_chrome[0], from_chrome[1]):
        os.close(fd)
    launcher = (
        f"import os, sys; os.dup2({child_read}, 3); os.dup2({child_write}, 4); "
        f"os.close({child_read}); os.close({child_write}); os.execv(sys.argv[1], sys.argv[1:])"
    )
    try:
        process = subprocess.Popen(
            [sys.executable, "-I", "-c", launcher, executable, *args, "--remote-debugging-pipe", url],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(child_read, child_write),
        )
    except OSError as e:
        for fd in (child_read, child_write, to_chrome[1], from_chrome[0]):
            os.close(fd)
        raise CartaLoginFailed(f"Could not start Chrome ({chrome}): {e}") from e
    os.close(child_read)
    os.close(child_write)
    return _DevTools(process, pipe=(from_chrome[0], to_chrome[1]))


def _stop_chrome(devtools, timeout=20):
    """Close Chrome normally, so that it writes its cookies to the profile."""
    process = devtools.process
    try:
        if process.poll() is None:
            try:
                devtools.call("Browser.close", timeout=5)
            except (_DevToolsUnavailable, CartaLoginFailed):
                # On macOS and Linux, Chrome also closes normally when it is asked to end.
                process.terminate()
            try:
                process.wait(timeout)
            except subprocess.TimeoutExpired:
                logger.warning("Chrome did not close in time, so it was stopped.")
                process.kill()
                process.wait()
    finally:
        devtools.close()


def _wait_for_login(devtools, host, path, timeout, finished=None):
    """Wait until Chrome has the login cookie, Chrome is closed, *finished* is set or the timeout ends.

    Parameters
    ----------
    finished : :obj:`threading.Event`, optional
        Set when the user says that the login is finished, for example by pressing Enter in a terminal.

    Returns
    -------
    tuple
        How the wait ended (``"cookie"``, ``"closed"``, ``"finished"`` or ``"timeout"``) and the login cookie, or ``None``.
    """
    deadline = time.monotonic() + timeout
    while devtools.process.poll() is None:
        ended_by = None
        if finished is not None and finished.is_set():
            ended_by = "finished"
        elif time.monotonic() > deadline:
            ended_by = "timeout"
        try:
            cookie = devtools.find_cookie(host, path, timeout=5)
        except _DevToolsUnavailable:
            cookie = None
        if cookie is not None:
            return "cookie", cookie
        if ended_by is not None:
            return ended_by, None
        time.sleep(_POLL_INTERVAL)
    return "closed", None


def _read_profile_cookie(profile_dir, host, path, chrome, cookie_flags=None):
    """Read the login cookie from the profile with a headless Chrome, or return ``None``."""
    devtools = _start_chrome(chrome, profile_dir, "about:blank", headless=True, cookie_flags=cookie_flags)
    try:
        deadline = time.monotonic() + _DEVTOOLS_TIMEOUT
        while True:
            if devtools.process.poll() is not None:
                raise CartaLoginFailed("Chrome ended before the login could be read from its profile.")
            try:
                return devtools.find_cookie(host, path)
            except _DevToolsUnavailable:
                if time.monotonic() > deadline:
                    raise CartaLoginFailed(
                        f"Chrome did not start within {_DEVTOOLS_TIMEOUT} seconds, so the login could not be read."
                    ) from None
                time.sleep(0.1)
    finally:
        _stop_chrome(devtools)


# On Windows, files in a profile can stay locked for some seconds after Chrome has closed.
_REMOVE_WAIT = 20


def _remove_profile(profile_dir, warn=True):
    """Remove a Chrome profile, which may contain a login, and return whether it is gone."""
    deadline = time.monotonic() + _REMOVE_WAIT
    while True:
        shutil.rmtree(profile_dir, ignore_errors=True)
        if not os.path.exists(profile_dir):
            return True
        if time.monotonic() > deadline:
            break
        time.sleep(0.5)
    if warn:
        logger.warning(f"Could not remove the Chrome profile {profile_dir}. It may contain a login; delete it.")
    return False


_PROFILE_DIR = "chrome-profile"


def _profile_path():
    """The Chrome profile which :obj:`carta.auth.login` keeps between logins."""
    return os.path.join(_config_dir(), _PROFILE_DIR)


def _profile_in_use(profile_dir):
    """Whether a running Chrome uses the profile, judged by the lock which Chrome keeps in it."""
    if sys.platform == "win32":
        lock = os.path.join(profile_dir, "lockfile")
        if not os.path.exists(lock):
            return False
        try:
            # Chrome keeps the file open while it runs, so it can be removed only if Chrome has ended.
            os.remove(lock)
        except OSError:
            return True
        return False
    try:
        target = os.readlink(os.path.join(profile_dir, "SingletonLock"))
    except OSError:
        return False
    # The lock is a link to "HOSTNAME-PID". A lock left by a Chrome which has ended is replaced by the next Chrome.
    hostname, _, pid = target.rpartition("-")
    if hostname != socket.gethostname() or not pid.isdigit():
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _open_profile(temporary):
    """Create the temporary profile, or open the kept profile and make sure that no other Chrome uses it."""
    if temporary:
        return tempfile.mkdtemp(prefix="carta-python-login-")
    _private_directory(_config_dir())
    profile_dir = _private_directory(_profile_path())
    if _profile_in_use(profile_dir):
        raise CartaLoginFailed(
            f"The Chrome profile of carta-python ({profile_dir}) is in use by another login. Finish or close that "
            "login first. If no login is running, delete the profile folder."
        )
    return profile_dir


def _cookie_databases(profile_dir):
    for parts in (("Default", "Network", "Cookies"), ("Default", "Cookies")):
        path = os.path.join(profile_dir, *parts)
        if os.path.exists(path):
            yield path


def _remove_profile_logins(profile_dir, host):
    """Remove the controller's login cookies from the kept profile, while Chrome is not running.

    This is done before Chrome starts, so that the login finishes only when the controller sets a new cookie, and afterwards, so that the login is kept only in the store. The sign-in with Google or another identity provider stays in the profile.
    """
    for path in _cookie_databases(profile_dir):
        for attempt in range(5):
            try:
                with contextlib.closing(sqlite3.connect(path, timeout=5)) as db, db:
                    db.execute(
                        "DELETE FROM cookies WHERE name = ? AND host_key IN (?, ?)", (COOKIE_NAME, host, "." + host)
                    )
                break
            except sqlite3.Error as e:
                if attempt == 4:
                    logger.warning(f"Could not remove the controller login from the Chrome profile {profile_dir}: {e}")
                else:
                    time.sleep(1)


def clear_browser_profile() -> bool:
    """Delete the Chrome profile which :obj:`carta.auth.login` keeps between logins.

    The profile keeps your sign-in with Google or another identity provider, so that the next login needs only a click. Delete it to sign out of the identity provider on this computer, for example on a shared computer. Stored controller logins are not affected.

    Returns
    -------
    boolean
        Whether there was a profile to delete.

    Raises
    ------
    CartaLoginFailed
        If a login is using the profile, or if the profile could not be deleted.
    """
    profile_dir = _profile_path()
    if not os.path.exists(profile_dir):
        return False
    if _profile_in_use(profile_dir):
        raise CartaLoginFailed(
            f"The Chrome profile of carta-python ({profile_dir}) is in use by a login. Finish or close it first. "
            "If no login is running, delete the profile folder."
        )
    if not _remove_profile(profile_dir, warn=False):
        raise CartaLoginFailed(
            f"Could not delete the Chrome profile of carta-python ({profile_dir}). Close any Chrome which uses it, "
            "and try again, or delete the folder."
        )
    return True


def _validate_timeout(timeout):
    if not (_is_number(timeout) and _is_finite(timeout) and timeout > 0):
        raise CartaValidationFailed(f"timeout must be a positive number of seconds, but {timeout!r} was provided.")


def login(
    url: str, timeout: float = 600, browser_path: str | os.PathLike[str] | None = None, temporary_profile: bool = False
) -> LoginStatus:
    """Log in to a controller in Chrome and store the login on this computer.

    Chrome opens the controller in a separate profile, which carta-python keeps in its configuration directory. Sign in with the controller's usual login method. Chrome is started as an ordinary program, not under automation, so that sign-in with Google and other identity providers works. carta-python asks Chrome for its cookies through Chrome's DevTools protocol, and the function returns as soon as Chrome has the controller's login cookie, usually when you see CARTA, or when you quit Chrome (on macOS, with Chrome ▸ Quit). Chrome is then closed, the login is stored, and the controller's cookie is removed from the profile. No key press is needed, so this also works in a Jupyter notebook.

    The profile keeps your sign-in with Google or another identity provider, so the next login needs only a click on your account. On macOS and Windows, Chrome encrypts the cookies in it with a key kept by the system; on Linux, and on macOS when ``HOME`` is set to another directory, Chrome uses a fixed key, so the profile is protected only by the permissions of the configuration directory. Delete it with :obj:`carta.auth.clear_browser_profile` (``carta-python auth clear-browser``), or use ``temporary_profile=True`` on a shared computer.

    This needs Chrome and a display. On Windows it also needs the browser extra (``carta-python[browser]``), which installs websocket-client; elsewhere the browser extra is needed only if Chrome is not in its usual place, so that Selenium Manager can find Chrome or download Chrome for Testing. Where Python runs without a display, an error explains the alternatives: :obj:`carta.auth.import_login`, the ``CARTA_REFRESH_TOKEN`` environment variable, or :obj:`carta.auth.login_with_password`.

    The stored login gives scripts the same access as your controller login; treat it like a password.

    Parameters
    ----------
    url : string
        The URL of the controller, such as ``"https://carta.example.org/"``.
    timeout : number, optional
        How many seconds to wait for the login to finish. The default is 600.
    browser_path : string or path object, optional
        A path to a custom Chrome or Chromium executable.
    temporary_profile : boolean, optional
        Use a new profile which is deleted afterwards, so that no sign-in is kept. The default is ``False``.

    Returns
    -------
    :obj:`carta.auth.LoginStatus`
        The stored login. ``valid`` is ``None`` if the controller could not be asked whether it accepts the login.

    Raises
    ------
    CartaValidationFailed
        If a parameter is invalid.
    CartaBadUrl
        If the URL cannot be parsed.
    CartaLoginFailed
        If there is no display, Chrome could not be found or started, the profile is in use by another login, the controller uses an external login service, or no login was found after Chrome was closed.
    CartaTimeout
        If the login did not finish in time.
    CartaBadSession
        On Windows, if websocket-client is not installed.
    CartaBadToken
        If the controller does not accept the new login. It is then not stored.
    """
    return _browser_login(url, timeout, browser_path, temporary_profile=temporary_profile)


def _browser_login(url, timeout, browser_path, finished=None, temporary_profile=False, on_start=None):
    """Log in as :obj:`carta.auth.login` does.

    *finished* is an event which ends the wait when it is set. *on_start* is called just before Chrome opens, after everything which can be checked beforehand has been checked.
    """
    key = _controller_url(url)
    _validate_timeout(timeout)
    if not _has_display():
        raise CartaLoginFailed(_no_display_message(key))
    if sys.platform == "win32":
        # The login is read with websocket-client, so check for it before the user signs in.
        _websocket_module()
    chrome = _find_chrome(browser_path)
    parsed = urllib.parse.urlsplit(key)
    host = (parsed.hostname or "").lower()
    # The controller sets the login cookie for the path of its renewal address. This also refuses an external login.
    with requests.Session() as session:
        path = urllib.parse.urlsplit(_refresh_url(session, key)).path

    profile_dir = _open_profile(temporary_profile)
    try:
        if not temporary_profile:
            _remove_profile_logins(profile_dir, host)
        if on_start is not None:
            on_start()
        # Both Chrome processes must encrypt and decrypt the profile's cookies with the same key.
        cookie_flags = _chrome_cookie_flags()
        devtools = _start_chrome(chrome, profile_dir, key + "/", cookie_flags=cookie_flags)
        try:
            ended_by, cookie = _wait_for_login(devtools, host, path, timeout, finished)
        finally:
            _stop_chrome(devtools)
        if cookie is None and ended_by in ("closed", "finished"):
            # Chrome has closed and written its cookies to the profile, which has the login if DevTools missed it.
            cookie = _read_profile_cookie(profile_dir, host, path, chrome, cookie_flags=cookie_flags)
    finally:
        if temporary_profile:
            _remove_profile(profile_dir)
        else:
            _remove_profile_logins(profile_dir, host)

    if cookie is None:
        if ended_by == "timeout":
            raise CartaTimeout(f"The login did not finish within {timeout} seconds. Nothing was stored.")
        if ended_by == "finished":
            raise CartaLoginFailed(
                "No login was found when Enter was pressed, so nothing was stored. "
                "Log in again, and press Enter only after you can see CARTA."
            )
        raise CartaLoginFailed(
            "Chrome was closed before the login finished, so no login was found. Nothing was stored. "
            "Log in again, and close Chrome only after you can see CARTA."
        )

    if cookie.get("secure") and parsed.scheme == "http":
        # The controller set the cookie over HTTPS, so it must not be sent over HTTP.
        netloc = parsed.netloc
        if parsed.port == 80:
            netloc = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
        key = urllib.parse.urlunsplit(("https", netloc, parsed.path, "", ""))
        logger.warning(
            f"The controller redirected to HTTPS, so the login is stored for {key}. Use this URL in scripts."
        )
    value = cookie["value"]
    _validate_cookie(value)
    return _check_and_store(key, value, cookie.get("expires"))


def _check_and_store(key, cookie, expires, check=True):
    """Ask the controller whether it accepts a new login, and store it.

    If the controller replaces the cookie when it is asked, the new cookie is stored. A refused login raises :obj:`carta.util.CartaBadToken` and is not stored. If the controller cannot be asked, a warning is logged and the login is stored, so that a login which the user has just completed is not lost.
    """
    username = valid = None
    if check:
        try:
            username, updated, updated_expires = _check(key, cookie)
        except (CartaBadToken, CartaBadUrl, CartaLoginFailed):
            raise
        except (CartaConnectionError, CartaTimeout, CartaRequestFailed, CartaBadResponse, CartaBadRequest) as e:
            logger.warning(f"The login is stored, but the controller could not be asked whether it accepts it: {e}")
        else:
            valid = True
            if updated:
                cookie, expires = updated, updated_expires
    storage = _save_login(key, cookie, expires)
    return LoginStatus(key, storage, _expires_datetime(_clean_expires(expires)), username, valid)


def login_with_password(url: str, username: str) -> LoginStatus:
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
    # This refuses a controller with an external login service, or one which redirects to HTTPS, before the password
    # is typed.
    _refresh_url(requests, key)
    password = getpass.getpass(f"CARTA password for {username} at {key}: ")
    cookie, expires = _password_login(key, username, password)
    _validate_cookie(cookie)
    storage = _save_login(key, cookie, expires)
    return LoginStatus(key, storage, _expires_datetime(_clean_expires(expires)), username, True)


def status(url: str | None = None, check: bool = True) -> list[LoginStatus]:
    """Show the logins stored on this computer.

    A login in the ``CARTA_REFRESH_TOKEN`` environment variable is included too. An exported login is shown with its controller URL, and a bare login cookie, which is used for every controller, is shown as ``"(every controller)"`` and is checked only when ``url`` is given.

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
    value = os.environ.get(ENVIRONMENT_VARIABLE, "").strip()
    if value:
        exported = None
        if value.startswith(_EXPORT_PREFIX):
            try:
                exported_url, cookie, expires = _parse_exported(value)
                exported = _controller_url(exported_url), cookie, expires
            except (CartaBadToken, CartaBadUrl) as e:
                # The stored logins are still listed; a session which would use this login reports the error.
                logger.warning(f"The login in {ENVIRONMENT_VARIABLE} cannot be read, so it is not shown: {e}")
        if exported is not None:
            exported_key, cookie, expires = exported
            if key is None or key == exported_key:
                results.append(_status_for(exported_key, "environment", _expires_datetime(expires), cookie, check))
                if key is not None:
                    return results
        elif not value.startswith(_EXPORT_PREFIX):
            if key is not None:
                results.append(_status_for(key, "environment", None, value, check))
                return results
            # A login cookie without a URL is used for every controller, so it cannot be checked here.
            results.append(LoginStatus("(every controller)", "environment"))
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
        username, updated, updated_expires = _check(key, cookie)
    except CartaBadToken:
        return LoginStatus(key, storage, expires, None, False)
    except (
        CartaConnectionError,
        CartaTimeout,
        CartaRequestFailed,
        CartaBadResponse,
        CartaBadRequest,
        CartaBadUrl,
        CartaLoginFailed,
    ) as e:
        # One controller which cannot be checked must not hide the other logins.
        logger.warning(f"Could not check the login for {key}: {e}")
        return LoginStatus(key, storage, expires)
    if updated and storage != "environment":
        # The controller replaced the cookie when it renewed the login, so keep the new one.
        _update_login(key, updated, updated_expires)
        expires = _expires_datetime(_clean_expires(updated_expires))
    return LoginStatus(key, storage, expires, username, True)


def logout(url: str) -> bool:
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
    with _store_lock():
        return _logout_locked(key)


def _logout_locked(key):
    logins = _read_store()
    entry = logins.pop(key, None)
    if entry is None:
        return False
    stored_in_keyring = isinstance(entry, dict) and entry.get("storage") == "keyring"
    keyring = _keyring_module()
    if keyring is not None:
        # A login in the file may have an older copy in the keyring, from before the keyring failed.
        try:
            keyring.delete_password(_KEYRING_SERVICE, key)
        except Exception as e:
            if stored_in_keyring:
                logger.warning(f"Could not remove the login for {key} from the keyring: {_keyring_error(e)}")
    _write_store(logins)
    return True


def export_login(url: str) -> str:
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
    CartaLoginFailed
        If no login is stored for the controller.
    """
    key = _controller_url(url)
    entry = _read_store().get(key)
    cookie = _load_login(key, entry) if isinstance(entry, dict) else None
    if cookie is None:
        raise CartaLoginFailed(f"No login is stored for {key}. Log in first with carta.auth.login({key!r}).")
    data = {"url": key, "cookie": cookie, "expires": _clean_expires(entry.get("expires"))}
    encoded = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return _EXPORT_PREFIX + encoded.rstrip("=")


def import_login(line: str | None = None, check: bool = True) -> LoginStatus:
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
        If the line is not an exported login, or the controller does not accept it. If the controller cannot be asked, the login is stored with a warning, and ``valid`` is ``None``.
    """
    if line is None:
        line = getpass.getpass("Paste the exported carta-python login: ")
    url, cookie, expires = _parse_exported(line)
    _validate_cookie(cookie)
    key = _controller_url(url)
    return _check_and_store(key, cookie, expires, check)
