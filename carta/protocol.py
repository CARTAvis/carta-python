"""This module provides classes and functions used to send HTTP requests to a backend or a controller."""

import getpass
import http.cookiejar
import time

import requests
import urllib.parse
import json

from . import auth
from ._refusals import python_parameter, unit_note
from .error_messages import _redact_parameters, _redact_url, status_suggestion
from .token import BackendToken, ControllerToken
from .util import (
    logger,
    CartaBadRequest,
    CartaConnectionError,
    CartaRequestFailed,
    CartaStoppedByUser,
    CartaTimeout,
    CartaActionFailed,
    _CartaScriptingRefused,
    CartaBadResponse,
    CartaValidationFailed,
    CartaMissingResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaEncoder,
    deprecated,
    split_action_path,
    _plain_numbers,
)


def _request_error(description, error, timeout=None):
    """Convert an exception raised by ``requests`` into the matching carta-python exception.

    Parameters
    ----------
    description : string
        A description of the request, used at the start of the error message.
    error : :obj:`requests.exceptions.RequestException`
        The exception raised by ``requests``.
    timeout : number, optional
        The timeout of the request, in seconds, if it had one.

    Returns
    -------
    :obj:`carta.util.CartaScriptingException`
        A :obj:`carta.util.CartaTimeout` if the request timed out, a :obj:`carta.util.CartaConnectionError` if the server could not be reached, and a :obj:`carta.util.CartaBadRequest` otherwise.
    """
    # A connection timeout is both a timeout and a connection error; it is reported as a timeout.
    if isinstance(error, requests.exceptions.Timeout):
        if timeout is None:
            return CartaTimeout(f"{description} did not finish: the server did not answer in time.")
        return CartaTimeout(
            f"{description} did not finish within {timeout} seconds. The frontend may still be working on it. "
            "Use a longer `timeout`, or set `session.default_timeout`, if the action is expected to take longer."
        )
    reason = _redact_parameters(str(error))
    if isinstance(error, requests.exceptions.ConnectionError):
        return CartaConnectionError(f"{description} failed: could not connect to the server: {reason}")
    return CartaBadRequest(f"{description} failed: {reason}")


class AuthType:
    """The type of authentication used to connect to the backend or controller."""

    BACKEND, CONTROLLER, NONE = 0, 1, 2


class Protocol:
    """This object manages connections to a backend or controller instance, including any required authentication.

    It should not be instantiated directly; it is created on demand when a :obj:`carta.session.Session` object is created using one of the convenience class methods provided.

    Parameters
    ----------
    frontend_url : string
        The URL of the frontend.
    token : :obj:`carta.token.Token`, optional
        The security token used by the CARTA instance. If it is a backend token, backend authentication is enabled. If it is a controller token, it is used as the user's controller login, and controller authentication is enabled. If it is omitted, a token in the URL is used as a backend token; if the URL contains no token, the login stored for this URL by :obj:`carta.auth.login` is used.
    debug_no_auth : boolean
        Disable authentication. This should be set if the backend has been started with the ``--debug_no_auth`` option. This is provided for debugging purposes only and should not be used under normal circumstances.

    Attributes
    ----------
    frontend_url : string
        The URL of the frontend.
    base_url : string
        The base frontend URL (with the token parameter, if any, removed).
    auth : integer
        The authentication type. One of :obj:`carta.protocol.AuthType.BACKEND`,  :obj:`carta.protocol.AuthType.CONTROLLER` or  :obj:`carta.protocol.AuthType.NONE`.
    refresh_token : :obj:`carta.token.ControllerToken`, optional
        The user's controller login (the controller's login cookie), if controller authentication is enabled. It is exchanged for short-lived access tokens, which are renewed automatically. If the controller sends an updated login, this attribute is updated, and a stored login is updated as well.
    backend_token : :obj:`carta.token.BackendToken`, optional
        The backend token. Will be set to the ``token`` parameter if it is a backend token. If the ``token`` parameter is omitted, and a token string can be parsed from the URL, it will be created from that string.

    Raises
    ------
    CartaBadToken
        If an invalid token was provided, if no token was provided and none was found, or if the controller did not accept the login.
    CartaBadUrl
        If an invalid URL was provided.
    """

    ACTION_PATH = "/api/scripting/action"
    REFRESH_TOKEN_PATH = auth.PASSWORD_LOGIN_PATH
    SCRIPTING_TOKEN_PATH = auth.REFRESH_PATH

    def __init__(self, frontend_url, token=None, debug_no_auth=False):
        self.frontend_url = frontend_url
        self.base_url, token_from_url = BackendToken.split_token_from_url(frontend_url)
        # All requests made by this object share one HTTP session, so that connections to the server are reused.
        # The session does not store cookies, so each request sends only the headers that it sets itself.
        self._requests_session = requests.Session()
        self._requests_session.cookies.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))

        # Close the HTTP session if this object cannot be created, so that no connections are left open.
        try:
            if debug_no_auth:
                self.auth = AuthType.NONE
            else:
                if isinstance(token, ControllerToken):
                    self._use_controller_login(token, stored=False)
                elif isinstance(token, BackendToken):
                    self.auth = AuthType.BACKEND
                    self.backend_token = token
                elif token is None:
                    if token_from_url is not None:
                        self.auth = AuthType.BACKEND
                        self.backend_token = token_from_url
                    else:
                        found = auth._find_login(self.base_url)
                        if found is None:
                            raise CartaBadToken(
                                "No token was provided, no token could be parsed from the frontend URL, and no "
                                "controller login is stored for this URL. To use a CARTA controller, log in first with "
                                "carta.auth.login(URL) or `carta-python auth login URL`. To use a CARTA backend, "
                                "include the token in the URL or pass a BackendToken."
                            )
                        self._use_controller_login(found, stored=True)
                else:
                    raise CartaBadToken("Unrecognised token.")
        except BaseException:
            self._requests_session.close()
            raise

    @classmethod
    @deprecated(
        "Protocol.request_refresh_token is deprecated and will be removed in 3.0. Use carta.auth.login, which works "
        "with every login method, or carta.auth.login_with_password. Both store the login, so that later sessions "
        "can use it without a token."
    )
    def request_refresh_token(cls, frontend_url, username, path=None):
        """Log in to a controller with a username and password, and optionally save the login to a file.

        .. deprecated:: 2.0
           Use :obj:`carta.auth.login`, which works with every login method, or :obj:`carta.auth.login_with_password`. Both store the login, so that later sessions can use it without a token.

        This function must be run interactively. It securely prompts the user to enter a password. It works only with controllers which use local (PAM or LDAP) authentication.

        Parameters
        ----------
        frontend_url : string
            The URL of the frontend.
        username : string
            The username to use to authenticate with the controller.
        path : string, optional
            A path to a file where the login should be saved.

        Returns
        -------
        :obj:`carta.token.ControllerToken` object
            The controller login.

        Raises
        ------
        CartaBadRequest
            If the request was invalid.
        CartaConnectionError
            If the controller could not be reached.
        CartaLoginFailed
            If the controller did not accept the username and password.
        CartaRequestFailed
            If the request failed.
        CartaBadResponse
            If the response did not contain the login.
        """
        password = getpass.getpass(f"Please enter the CARTA password for user {username}: ")
        cookie, _ = auth._password_login(frontend_url, username, password)
        token = ControllerToken(cookie)

        if path:
            token.save(path)

        return token

    @property
    def domain(self):
        """The domain extracted from the frontend URL.

        Returns
        -------
        string
            The domain.
        """
        if not hasattr(self, "_domain"):
            parsed_url = urllib.parse.urlparse(self.frontend_url)
            self._domain = parsed_url.netloc
            if not self._domain:
                raise CartaBadUrl(f"Could not parse domain from URL string '{_redact_url(self.frontend_url)}'")
        return self._domain

    @property
    def controller_auth(self):
        """Is controller authentication enabled?

        Returns
        -------
        boolean
            Whether controller authentication is enabled.
        """
        return self.auth == AuthType.CONTROLLER

    @property
    def backend_auth(self):
        """Is backend authentication enabled?

        Returns
        -------
        boolean
            Whether backend authentication is enabled.
        """
        return self.auth == AuthType.BACKEND

    @property
    def no_auth(self):
        """Is authentication disabled?

        Returns
        -------
        boolean
            Whether authentication is disabled.
        """
        return self.auth == AuthType.NONE

    def close(self):
        """Close the HTTP connections used by this object.

        Calling this method more than once has no further effect.
        """
        self._requests_session.close()

    def cookie(self):
        """The controller login in the form of a cookie for the controller's host, as the controller sets it."""
        refresh_url = auth._refresh_url(self._requests_session, self.base_url)
        return self.refresh_token.as_cookie(
            path=urllib.parse.urlsplit(refresh_url).path or "/",
            secure=self.base_url.startswith("https://"),
        )

    def _use_controller_login(self, token, stored):
        """Enable controller authentication with a login, and request the first access token."""
        self.auth = AuthType.CONTROLLER
        self.refresh_token = token
        self._store_updated_login = stored
        self._scripting_token = None
        self._scripting_token_renew_at = None
        self.request_scripting_token()

    def request_scripting_token(self):
        """Exchange the controller login for a short-lived scripting access token and cache it on this object.

        This is done automatically when the access token is about to expire. If the controller sends an updated login, :obj:`refresh_token` is updated, and so is the stored login, if it was used.

        Raises
        ------
        CartaBadToken
            If the controller did not accept the login.
        CartaBadRequest
            If the request was invalid.
        CartaTimeout
            If the controller did not answer in time.
        CartaConnectionError
            If the controller could not be reached.
        CartaRequestFailed
            If the request failed.
        CartaBadResponse
            If the response could not be decoded.
        """
        result = auth._exchange_login(self._requests_session, self.base_url, self.refresh_token, scripting=True)

        self._scripting_token = ControllerToken(result["access_token"])
        expires_in = result["expires_in"]
        if expires_in is None:
            # Without an expiry time the token is renewed only when the controller refuses it.
            self._scripting_token_renew_at = None
        else:
            self._scripting_token_renew_at = time.monotonic() + expires_in - min(30, expires_in * 0.1)

        cookie = result["cookie"]
        if cookie and cookie != self.refresh_token.string:
            self.refresh_token = ControllerToken(cookie)
            if self._store_updated_login:
                auth._update_login(self.base_url, cookie, result["cookie_expires"])

    def _scripting_token_expired(self):
        if self._scripting_token is None:
            return True
        return self._scripting_token_renew_at is not None and time.monotonic() >= self._scripting_token_renew_at

    def request_scripting_action(self, session_id, path, *args, **kwargs):
        """Call an action on the frontend through the backend's scripting interface.

        Parameters
        ----------
        path : string
            The full dot-separated path to a frontend action.
        *args
            A variable-length list of parameters to pass to the action. :obj:`carta.util.Macro` objects may be used to refer to frontend objects which will be evaluated dynamically. This parameter list will be serialized into a JSON string with :obj:`carta.util.CartaEncoder`.
        **kwargs
            Arbitrary keyword arguments. At present only three are used: *async* (boolean) is passed to indicate that the request should return a response as soon as the action is called, without waiting for the action to complete. *response_expected* (boolean) indicates that the action should return a JSON object. This is set automatically if *return_path* is set. *return_path* specifies a subobject of the action's response which should be returned instead of the whole response. It may be a string path, a list of paths to select from each returned object, or a mapping of output names to paths. *timeout* (number) is the maximum time in seconds to wait for an action request to complete (the default is 10).

        Returns
        -------
        None or an object
            If the action returns a JSON object, this method will return that response deserialized into a Python object.

        Raises
        ------
        CartaBadRequest
            If the request could not be built or sent.
        CartaTimeout
            If the request did not finish before the timeout.
        CartaConnectionError
            If the backend or controller could not be reached.
        CartaRequestFailed
            If the backend could not send the request to the frontend.
        CartaActionFailed
            If the action failed.
        CartaValidationFailed
            If the frontend refused one of the parameters.
        CartaBadResponse
            If a request which was expected to have a JSON response did not have one, if a JSON response could not be decoded, or if the response is not an object with a boolean ``success`` field.
        """
        timeout = kwargs.pop("timeout", 10)
        response_expected = kwargs.pop("response_expected", False)
        path, action = split_action_path(path)
        args = _plain_numbers(args)

        request_kwargs = {
            "session_id": session_id,
            "path": path,
            "action": action,
            "parameters": args,
            "async": kwargs.get("async", False),
        }

        if "return_path" in kwargs:
            request_kwargs["return_path"] = kwargs["return_path"]
            response_expected = True

        request_data = json.dumps(request_kwargs, cls=CartaEncoder)

        action_path = f"{path}.{action}" if path else action
        redacted_parameters = _redact_parameters(args)
        carta_action_description = f"CARTA scripting action {action_path} called with parameters {redacted_parameters}"

        logger.info(f"Calling {action_path} with parameters {redacted_parameters}")
        logger.debug(f"Request options: {kwargs}")

        headers = {
            "Content-Type": "application/json",
        }

        if self.controller_auth and self._scripting_token_expired():
            self.request_scripting_token()

        # With controller authentication, a refused access token is renewed once and the request is sent again.
        for attempt in (1, 2):
            request_headers = dict(headers)
            if self.controller_auth:
                request_headers["Authorization"] = f"Bearer {self._scripting_token.string}"
            elif self.backend_auth:
                request_headers["Authorization"] = f"Bearer {self.backend_token.string}"

            try:
                response = self._requests_session.post(
                    url=self.base_url + self.ACTION_PATH,
                    data=request_data,
                    headers=request_headers,
                    timeout=timeout,
                    # A controller does not redirect these requests, and another host should not get them.
                    allow_redirects=not self.controller_auth,
                )
            except requests.exceptions.RequestException as e:
                raise _request_error(carta_action_description, e, timeout) from e

            error_code = auth._response_code(response) if response.status_code != 200 else None
            refused = auth._scripting_refused_message(error_code, None) if self.controller_auth else None
            if refused:
                raise _CartaScriptingRefused(
                    f"{carta_action_description} failed with status {response.status_code}: {refused}",
                    status_code=response.status_code,
                    backend_message=refused[0].upper() + refused[1:],
                )
            if attempt == 1 and self.controller_auth and response.status_code in (401, 403):
                logger.info("The controller refused the scripting access token; requesting a new one.")
                self.request_scripting_token()
                continue
            break

        known_errors = {
            400: "The backend could not parse the request.",
            401: "Could not authenticate.",
            403: "Could not authenticate.",
            404: f"No session with ID {session_id} could be found.",
            500: "An internal error occurred, or the client cancelled the request.",
            501: "Scripting is not enabled in the backend.",
        }

        if response.status_code != 200:
            backend_message = known_errors.get(response.status_code, "Unknown error.")
            suggestion = status_suggestion(response.status_code, self.controller_auth)
            failure = auth._response_data(response)
            # A newer backend says itself what is wrong, and tells a session that has gone from one that is unknown.
            if error_code is not None and isinstance(failure.get("message"), str):
                backend_message = failure["message"]
                if error_code == "ERROR_CANCELLED":
                    suggestion = None
            message = f"{carta_action_description} failed with status {response.status_code}. {backend_message}"
            if suggestion:
                message += f" {suggestion}"
            raise CartaRequestFailed(
                message,
                status_code=response.status_code,
                backend_message=backend_message,
                code=error_code,
                reason=failure.get("reason") or None,
            )

        try:
            response_data = response.json()
        except requests.exceptions.JSONDecodeError as e:
            raise CartaBadResponse(
                f"{carta_action_description} received a response which could not be decoded.\nError: {e}"
            ) from e

        logger.debug(f"Got response: {response_data}")

        if not isinstance(response_data, dict) or not isinstance(response_data.get("success"), bool):
            raise CartaBadResponse(
                f"{carta_action_description} received a response which is not an object with a boolean success field."
            )

        # What the user should know about a request, also when it worked, such as a value that was changed.
        for note in response_data.get("notes") or ():
            logger.warning(f"{action_path}: {note}")

        if not response_data["success"]:
            frontend_message = response_data.get("message")
            if frontend_message is not None and not isinstance(frontend_message, str):
                frontend_message = str(frontend_message)
            if response_data.get("reason") == "stopped_by_user":
                raise CartaStoppedByUser(
                    "The user stopped scripts in CARTA. Do not try again until the user has allowed scripts again."
                )
            if response_data.get("parameter"):
                name = python_parameter(response_data["parameter"], action_path)
                message = (
                    f"CARTA refused the parameter {name}: {(frontend_message or 'no reason was given').rstrip('.')}."
                )
                raise CartaValidationFailed(
                    f"{message} {unit_note(name, action_path)}".rstrip(),
                    parameter=name,
                    reason=response_data.get("reason") or None,
                    frontend_message=frontend_message,
                )
            raise CartaActionFailed(
                f"{carta_action_description} failed: {frontend_message or 'No error message received.'}",
                path=action_path,
                parameters=redacted_parameters,
                frontend_message=frontend_message,
                code=response_data.get("code"),
                reason=response_data.get("reason") or None,
            )

        if "response" not in response_data:
            if response_expected:
                raise CartaMissingResponse(f"{carta_action_description} expected a response, but did not receive one.")
            return None

        return response_data["response"]
