"""This module provides classes and functions for managing backend and controller tokens."""

import math
import base64
import datetime
import json
import os
import stat
import urllib.parse

from .util import CartaBadToken, CartaBadUrl, logger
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

    def __init__(self, string):
        self.string = string


class BackendToken(Token):
    """An object representing a security token used by the backend. These tokens are strings with no additional meaning, and may be generated automatically or overridden by the user with a fixed value.

    Parameters
    ----------
    string : string
        The token string.
    """

    def __init__(self, string):
        super().__init__(string)

    @staticmethod
    def split_token_from_url(url):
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
    """An object representing a security token used by the controller. These tokens are JWTs (JSON Web Tokens) which encode additional information such as an expiration date. The controller uses multiple types of tokens. This interface makes use of long-lived refresh tokens (used to log into the controller and to obtain scripting tokens) and short-lived scripting tokens (used to make scripting requests).

    Parameters
    ----------
    string : string
        The token string.
    """

    def __init__(self, string):
        super().__init__(string)

    def _decode_jwt(self):
        try:
            payload = self.string.split(".")[1]

            payload = payload.ljust(4 * math.ceil(len(payload) / 4), "=")

            decoded_payload = base64.urlsafe_b64decode(payload)
            decoded_dict = json.loads(decoded_payload.decode("utf-8"))

            expires = datetime.datetime.fromtimestamp(int(decoded_dict["exp"]))
            username = decoded_dict["username"]
            refresh = bool(decoded_dict.get("refresh", False))
            scripting = bool(decoded_dict.get("scripting", False))

        except Exception as e:
            raise CartaBadToken(f"The token string cannot be converted to a controller token: {e}") from e

        # Set the attributes only after the whole payload was read, so that a failed decode sets none of them.
        self._expires = expires
        self._username = username
        self._refresh = refresh
        self._scripting = scripting

    @property
    def expires(self):
        """The expiration date of this token.

        Returns
        -------
        :obj:`datetime.datetime` object
            The expiration date.

        Raises
        ------
        CartaBadToken
            If the token string is not a valid JWT.
        """
        if not hasattr(self, "_expires"):
            self._decode_jwt()
        return self._expires

    @property
    def username(self):
        """The username encoded in this token.

        Returns
        -------
        string
            The username.

        Raises
        ------
        CartaBadToken
            If the token string is not a valid JWT.
        """
        if not hasattr(self, "_username"):
            self._decode_jwt()
        return self._username

    @property
    def refresh(self):
        """Is this a refresh token?

        Returns
        -------
        boolean
            Whether this is a refresh token.

        Raises
        ------
        CartaBadToken
            If the token string is not a valid JWT.
        """
        if not hasattr(self, "_refresh"):
            self._decode_jwt()
        return self._refresh

    @property
    def scripting(self):
        """Is this a scripting token?

        Returns
        -------
        boolean
            Whether this is a scripting token.

        Raises
        ------
        CartaBadToken
            If the token string is not a valid JWT.
        """
        if not hasattr(self, "_scripting"):
            self._decode_jwt()
        return self._scripting

    @classmethod
    def from_file(cls, path):
        """Load a controller token from a file.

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

    def valid(self):
        """Is this token valid?

        Returns
        -------
        boolean
            Whether this token is valid.

        Raises
        ------
        CartaBadToken
            If the token string is not a valid JWT.
        """
        if datetime.datetime.now() > self.expires:
            return False
        return True

    def save(self, path):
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

    def as_cookie(self, domain):
        """Create a refresh token cookie from this token.

        The token string is used as the cookie value as it is. It is not decoded, and its
        type and expiration date are not checked.

        Parameters
        ----------
        domain : string
            The domain to use in the cookie.

        Returns
        -------
        dict
            The cookie as a dictionary of string keys and values.
        """
        return {
            "name": "Refresh-Token",
            "value": self.string,
            "domain": domain,
        }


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
