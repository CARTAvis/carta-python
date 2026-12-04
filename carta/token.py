"""This module provides classes and functions for managing backend and controller tokens."""

from __future__ import annotations

from typing import Any

import os
import stat
import urllib.parse

from .util import CartaBadUrl, logger
from .validation import InstanceOf, Parameter


_URL_PARSE_ERROR = (
    "Could not parse the frontend URL. Expected a URL with a scheme and a host, such as http://localhost:3000/."
)


def _url_for_display(url):
    """Return the scheme, host, port and path of a URL.

    User information, parameters, the query string and the fragment are left out. Returns
    ``None`` if the URL cannot be parsed.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if not (parsed.scheme and parsed.netloc):
        return None
    host = parsed.netloc.rpartition("@")[2]
    if not host:
        return None
    path = parsed.path.split(";", 1)[0]
    return f"{parsed.scheme}://{host}{path}"


class Token:
    """The parent token class. This should not be instantiated directly.

    Parameters
    ----------
    string : string
        The token string.

    Attributes
    ----------
    string : string
        The token string.
    """

    def __init__(self, string: str) -> None:
        self.string = string


class BackendToken(Token):
    """An object representing a security token used by the backend. These tokens are strings with no additional meaning, and may be generated automatically or overridden by the user with a fixed value.

    Parameters
    ----------
    string : string
        The token string.
    """

    def __init__(self, string: str) -> None:
        super().__init__(string)

    @staticmethod
    def split_token_from_url(url: str) -> tuple[str, BackendToken | None]:
        """Extract a backend token from a frontend URL.

        Parameters
        ----------
        url : string
            The URL of the frontend.

        Returns
        -------
        string
            The URL with the backend token removed.
        :obj:`carta.token.BackendToken` object or None
            The object representing the backend token.

        Raises
        ------
        CartaBadUrl
            If an invalid URL was provided.
        """
        try:
            parsed_url = urllib.parse.urlparse(url)
        except ValueError:
            parsed_url = None

        if not (parsed_url and parsed_url.scheme and parsed_url.netloc):
            raise CartaBadUrl(_URL_PARSE_ERROR) from None

        parsed_query = urllib.parse.parse_qs(parsed_url.query)

        base_url = parsed_url._replace(query="").geturl().rstrip("/")

        if "token" not in parsed_query:
            token = None
        else:
            token = BackendToken(parsed_query["token"][0])

        return base_url, token


class ControllerToken(Token):
    """The user's login to a CARTA controller.

    This is the value of the controller's login cookie (``Refresh-Token``). carta-python treats it as an opaque string: it does not decode it, so it works with every login method of the controller, including logins with Google or another single sign-on provider, whose cookies cannot be decoded. The controller decides how long the login is valid.

    carta-python exchanges the login for short-lived access tokens when it makes requests. Usually you do not need to create this object: :obj:`carta.auth.login` stores the login, and the session creation methods use it when no token is given.

    The login gives the same access as the user's controller login; treat it like a password.

    Parameters
    ----------
    string : string
        The login cookie value.
    """

    def __init__(self, string: str) -> None:
        super().__init__(string)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> ControllerToken:
        """Load a controller login from a file.

        Parameters
        ----------
        path : string
            The path to the file.

        Returns
        -------
        :obj:`carta.token.ControllerToken`
            The controller token.
        """
        with open(path) as f:
            string = f.read().strip()

        return cls(string)

    def save(self, path: str | os.PathLike[str]) -> None:
        """Save this token to a file.

        Parameters
        ----------
        path : string
            The path to the file where the token should be saved. On POSIX systems a new file
            is created with owner-only (``0600``) permissions, and an existing regular file is
            changed to them before it is overwritten. If the permissions cannot be changed, for
            example because the file belongs to another user, a warning is logged and the
            token is still written.
        """
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        with open(fd, "w") as f:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                try:
                    if hasattr(os, "fchmod"):
                        os.fchmod(fd, 0o600)
                    else:
                        os.chmod(path, 0o600)
                except OSError as e:
                    logger.warning(f"Could not change the permissions of {path} to 0600: {e}")
                f.truncate()
            f.write(self.string.strip())

    def as_cookie(self, domain: str | None = None, path: str = "/", secure: bool = False) -> dict[str, Any]:
        """Create the controller's login cookie from this token, in the form which Selenium accepts.

        The token string is used as the cookie value as it is. Like the cookie which the controller sets, the cookie cannot be read by scripts and is not sent with requests from other sites.

        Parameters
        ----------
        domain : string, optional
            The domain of the cookie, without a port. By default the cookie belongs only to the host of the page which is open, as the controller's cookie does.
        path : string, optional
            The path of the cookie. The controller uses the path of its login renewal address.
        secure : boolean, optional
            Send the cookie only over HTTPS.

        Returns
        -------
        dict
            The cookie as a dictionary.
        """
        cookie = {
            "name": "Refresh-Token",
            "value": self.string,
            "path": path,
            "httpOnly": True,
            "secure": bool(secure),
            "sameSite": "Strict",
        }
        if domain is not None:
            cookie["domain"] = domain
        return cookie


class _OptionalToken(Parameter):
    """Validate an optional token without including its value in error messages."""

    def __init__(self, types):
        self._instance_of = InstanceOf(types)

    def validate(self, value, parent):
        """Check the token type, reporting only the type of an invalid value."""
        if value is not None and not isinstance(value, self._instance_of.types):
            raise TypeError(
                f"a value of type {type(value).__name__} was provided, but {self.description} was expected."
            )

    @property
    def description(self):
        """Describe the accepted token types."""
        return f"{self._instance_of.description} or ``None``"


_BACKEND_TOKEN = _OptionalToken(BackendToken)
_ANY_TOKEN = _OptionalToken((BackendToken, ControllerToken))
