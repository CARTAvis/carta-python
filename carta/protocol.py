"""This module provides classes and functions used to send HTTP requests to a backend or a controller."""

import getpass
import http.cookiejar

import requests
import urllib.parse
import json

from .error_messages import _redact_parameters, _redact_url, status_suggestion
from .token import BackendToken, ControllerToken
from .util import (
    logger,
    CartaBadRequest,
    CartaConnectionError,
    CartaRequestFailed,
    CartaTimeout,
    CartaActionFailed,
    CartaBadResponse,
    CartaMissingResponse,
    CartaBadToken,
    CartaBadUrl,
    CartaEncoder,
    split_action_path,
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
        The security token used by the CARTA instance. May be omitted if the URL contains a token. If this is a controller token, it will be assumed to be a refresh token, and controller authentication will be enabled. If it's a backend token, backend authentication will be enabled.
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
        The controller refresh token. Will be set to the ``token`` parameter if it is a controller token.
    backend_token : :obj:`carta.token.BackendToken`, optional
        The backend token. Will be set to the ``token`` parameter if it is a backend token. If the ``token`` parameter is omitted, and a token string can be parsed from the URL, it will be created from that string.

    Raises
    ------
    CartaBadToken
        If an invalid token was provided.
    CartaBadUrl
        If an invalid URL was provided.
    """

    ACTION_PATH = "/api/scripting/action"
    REFRESH_TOKEN_PATH = "/api/auth/login"
    SCRIPTING_TOKEN_PATH = "/api/auth/refresh"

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
                    if not token.refresh:
                        raise CartaBadToken(
                            "A long-lived controller refresh token was expected, but a different controller token was provided."
                        )
                    self.auth = AuthType.CONTROLLER
                    self.refresh_token = token
                    self.check_refresh_token()
                    self.request_scripting_token()
                elif isinstance(token, BackendToken):
                    self.auth = AuthType.BACKEND
                    self.backend_token = token
                elif token is None:
                    if token_from_url is None:
                        raise CartaBadToken(
                            "No token was provided, and no token could be parsed from the frontend URL."
                        )
                    self.auth = AuthType.BACKEND
                    self.backend_token = token_from_url
                else:
                    raise CartaBadToken("Unrecognised token.")
        except BaseException:
            self._requests_session.close()
            raise

    @classmethod
    def request_refresh_token(cls, frontend_url, username, path=None):
        """Request a refresh token from a controller and optionally save it to a file.

        This function must be run interactively. It securely prompts the user to enter a password.

        Parameters
        ----------
        frontend_url : string
            The URL of the frontend.
        username : string
            The username to use to authenticate with the controller.
        path : string, optional
            A path to a file where the refresh token should be saved.

        Returns
        -------
        :obj:`carta.token.ControllerToken` object
            The token object created using the returned refresh token.

        Raises
        ------
        CartaBadRequest
            If the request was invalid.
        CartaConnectionError
            If the controller could not be reached.
        CartaRequestFailed
            If the request failed.
        CartaBadResponse
            If the response could not be decoded.
        """
        password = getpass.getpass(f"Please enter the CARTA password for user {username}: ")

        payload = json.dumps({"username": username, "password": password})
        headers = {
            "Content-Type": "application/json",
        }

        try:
            response = requests.post(
                url=frontend_url.rstrip("/") + cls.REFRESH_TOKEN_PATH, headers=headers, data=payload
            )
        except requests.exceptions.RequestException as e:
            raise _request_error("Request for refresh token", e) from e

        try:
            response_data = response.json()
        except requests.exceptions.JSONDecodeError as e:
            raise CartaBadResponse(
                f"Request for refresh token received a response which could not be decoded.\nError: {e}"
            ) from e

        if response.status_code != 200:
            raise CartaRequestFailed(
                f"Request for refresh token failed with status code {response.status_code}: {response_data['message']}."
            )

        token_string = None

        for c in response.cookies:
            if c.name == "Refresh-Token":
                token_string = c.value
                break

        if not token_string:
            raise CartaBadResponse("Request for refresh token did not receive a response with the expected cookie.")

        token = ControllerToken(token_string)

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
        """The refresh token in the form of a cookie."""
        return self.refresh_token.as_cookie(self.domain)

    def check_refresh_token(self):
        """Check whether the refresh token has expired.

        Raises
        ------
        CartaBadToken
            If the refresh token has expired.
        """
        if not self.refresh_token.valid():
            raise CartaBadToken(
                "Long-lived controller token has expired. Please use `Protocol.request_refresh_token` to log in and save a new token."
            )

    def request_scripting_token(self):
        """Request a scripting token from the controller and cache it on this object.

        Raises
        ------
        CartaBadRequest
            If the request was invalid.
        CartaConnectionError
            If the controller could not be reached.
        CartaRequestFailed
            If the request failed.
        CartaBadResponse
            If the response could not be decoded.
        """
        self.check_refresh_token()

        payload = json.dumps({"scripting": True})

        headers = {
            "Content-Type": "application/json",
            "Cookie": f"Refresh-Token={self.refresh_token.string}",
        }

        try:
            response = self._requests_session.post(
                url=self.base_url + self.SCRIPTING_TOKEN_PATH, headers=headers, data=payload
            )
        except requests.exceptions.RequestException as e:
            raise _request_error("Request for scripting token", e) from e

        try:
            response_data = response.json()
        except requests.exceptions.JSONDecodeError as e:
            raise CartaBadResponse(
                f"Request for scripting token received a response which could not be decoded.\nError: {e}"
            ) from e

        if response.status_code != 200:
            raise CartaRequestFailed(
                f"Request for scripting token failed with status code {response.status_code}: {response_data['message']}."
            )

        self._scripting_token = ControllerToken(response_data["access_token"])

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
        CartaBadResponse
            If a request which was expected to have a JSON response did not have one, or if a JSON response could not be decoded.
        """
        timeout = kwargs.pop("timeout", 10)
        response_expected = kwargs.pop("response_expected", False)
        path, action = split_action_path(path)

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

        if self.controller_auth:
            if not self._scripting_token.valid():
                self.check_refresh_token()
                self.request_scripting_token()
            headers["Authorization"] = f"Bearer {self._scripting_token.string}"
        elif self.backend_auth:
            headers["Authorization"] = f"Bearer {self.backend_token.string}"

        try:
            response = self._requests_session.post(
                url=self.base_url + self.ACTION_PATH, data=request_data, headers=headers, timeout=timeout
            )
        except requests.exceptions.RequestException as e:
            raise _request_error(carta_action_description, e, timeout) from e

        known_errors = {
            400: "The backend could not parse the request.",
            403: "Could not authenticate.",
            404: f"No session with ID {session_id} could be found.",
            500: "An internal error occurred, or the client cancelled the request.",
            501: "Scripting is not enabled in the backend.",
        }

        if response.status_code != 200:
            backend_message = known_errors.get(response.status_code, "Unknown error.")
            suggestion = status_suggestion(response.status_code, self.controller_auth)
            message = f"{carta_action_description} failed with status {response.status_code}. {backend_message}"
            if suggestion:
                message += f" {suggestion}"
            raise CartaRequestFailed(
                message,
                status_code=response.status_code,
                backend_message=backend_message,
            )

        try:
            response_data = response.json()
        except requests.exceptions.JSONDecodeError as e:
            raise CartaBadResponse(
                f"{carta_action_description} received a response which could not be decoded.\nError: {e}"
            ) from e

        logger.debug(f"Got response: {response_data}")

        if not response_data["success"]:
            frontend_message = response_data.get("message")
            if frontend_message is not None and not isinstance(frontend_message, str):
                frontend_message = str(frontend_message)
            raise CartaActionFailed(
                f"{carta_action_description} failed: {frontend_message or 'No error message received.'}",
                path=action_path,
                parameters=redacted_parameters,
                frontend_message=frontend_message,
                code=response_data.get("code"),
            )

        if "response" not in response_data:
            if response_expected:
                raise CartaMissingResponse(f"{carta_action_description} expected a response, but did not receive one.")
            return None

        return response_data["response"]
