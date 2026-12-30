"""Internal module which starts new sessions and cleans up if starting one fails.

All the session constructors of :obj:`carta.session.Session` and the session methods of :obj:`carta.browser.Browser` use the functions in this module. This module imports neither of those modules: the callers pass in the session class, and the browser is used only through its own methods.

This module also holds the descriptions of the parameters which these constructors share, so that each description is written only once.
"""

import os
import re
import textwrap

from . import local
from .backend import Backend, _stop_after_error
from .protocol import Protocol
from .token import BackendToken
from .util import CartaBadSession, _F

# The prefix keeps them apart from the variables of the server, such as CARTA_AUTH_TOKEN, which are never read here.
_ENV_URL = "CARTA_PYTHON_URL"
_ENV_SESSION_ID = "CARTA_PYTHON_SESSION_ID"
_ENV_TOKEN = "CARTA_PYTHON_TOKEN"

# These descriptions are inserted before validate formats the docstring, so write any literal { or } as {{ or }}.
_PARAMETER_DOCS = {
    "executable_path": """\
executable_path : string or path object, optional
    A custom path to the CARTA backend executable. The default is ``"carta"``. On macOS, the default uses the CARTA desktop app in /Applications if it is installed; see :obj:`carta.backend.Backend`.""",
    "remote_host": """\
remote_host : string, optional
    A remote host where the backend process should be launched, which must be accessible through passwordless ssh. By default the backend process is launched on the local host.""",
    "headless_params": """\
params : iterable, optional
    Additional parameters to be passed to the backend process. By default scripting is enabled and the automatic browser is disabled. The parameters are appended to the end of the command, so a positional parameter for a data directory can be included. Example: ``["--verbosity", 5, "--port", 3010]``""",
    "backend_token": """\
token : :obj:`carta.token.BackendToken`, optional
    The security token to use. Parsed from the backend output by default.""",
    "frontend_url_timeout": """\
frontend_url_timeout : number, optional
    How long to keep checking the backend output for the frontend URL. Default: 10 seconds.""",
    "token": """\
token : :obj:`carta.token.Token`, optional
    The security token used by the CARTA instance. You may omit this if the URL contains a token. For a CARTA controller, you may also omit it if you have logged in with :obj:`carta.auth.login` or ``carta-python auth login URL``: the stored login for this URL is used.""",
    "timeout": """\
timeout : number, optional
    The number of seconds to spend parsing the frontend for connection information. 10 seconds by default.""",
    "debug_no_auth": """\
debug_no_auth : boolean, optional
    Disable authentication. Set this if the backend has been started with the ``--debug_no_auth`` option. This is provided for debugging purposes only and should not be used under normal circumstances.""",
    "connection_check_timeout": """\
connection_check_timeout : number, optional
    Maximum time in seconds to wait for the startup validation action.
    Default: 10 seconds.""",
    "version_mismatch_action": """\
version_mismatch_action : :obj:`carta.constants.VersionMismatchAction`, optional
    Whether a version mismatch should produce a warning or raise an
    exception. ``VersionMismatchAction.ERROR`` is the default.""",
}

_PLACEHOLDER = re.compile(r"^([ \t]*)<<(\w+)>>[ \t]*$", re.MULTILINE)


def _document_parameters(function: _F) -> _F:
    """Replace each ``<<name>>`` line in the docstring with the shared description of that parameter.

    Apply this decorator before :obj:`carta.validation.validate`, which formats the docstring again.
    """

    def describe(match):
        indent, name = match.groups()
        return textwrap.indent(_PARAMETER_DOCS[name], indent)

    # Docstrings are removed when Python runs with -OO.
    if function.__doc__ is not None:
        function.__doc__ = _PLACEHOLDER.sub(describe, function.__doc__)
    return function


class _Startup:
    """The resources used while a new session starts.

    Use this object as a context manager. If the ``with`` block raises any exception, including :obj:`KeyboardInterrupt`, the browser is closed, a backend started by this object is stopped, and the HTTP connections of the protocol are closed. Errors from these steps are not raised, so that the original exception propagates.

    Parameters
    ----------
    browser : :obj:`carta.browser.Browser`, optional
        The browser in which the frontend is opened, if any.
    """

    def __init__(self, browser=None):
        self.browser = browser
        self.backend = None
        self.protocol = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is not None:
            self._clean_up()

    def _clean_up(self):
        # Each step runs even if an earlier step is interrupted.
        try:
            if self.browser is not None:
                self.browser._close_after_error()
        finally:
            try:
                if self.backend is not None:
                    _stop_after_error(self.backend)
            finally:
                if self.protocol is not None:
                    try:
                        self.protocol.close()
                    except Exception:
                        pass

    def start_backend(
        self, params, executable_path, remote_host, token, frontend_url_timeout, session_creation_timeout
    ):
        """Start a backend process, which is stopped if starting the session fails."""
        backend = Backend(
            params,
            executable_path,
            remote_host,
            token,
            frontend_url_timeout=frontend_url_timeout,
            session_creation_timeout=session_creation_timeout,
        )
        # Set this before starting, so that a process is stopped if start() is interrupted.
        self.backend = backend
        if not backend.start():
            # The process has already exited, so there is nothing to stop.
            self.backend = None
            raise CartaBadSession(f"CARTA backend exited unexpectedly:\n{''.join(backend.errors)}")
        return backend

    def connect(
        self,
        session_class,
        frontend_url,
        token,
        debug_no_auth,
        connection_check_timeout,
        version_mismatch_action,
        session_id=None,
        timeout=None,
    ):
        """Create and validate a session object.

        With a browser, the frontend is opened in the browser and the session ID is read from it. Otherwise the given session ID is used.
        """
        self.protocol = Protocol(frontend_url, token, debug_no_auth=debug_no_auth)

        if self.browser is not None:
            if self.protocol.controller_auth:
                # A limitation of Selenium is that to add cookies for a domain you have to be at that domain already.
                self.browser._open(self.protocol.frontend_url)
                self.browser._add_cookie(self.protocol.cookie(), self.protocol.frontend_url)
            self.browser._open(self.protocol.frontend_url)
            session_id = self.browser._wait_for_session_id(timeout)

        session = session_class(session_id, self.protocol)
        session._validate_session(timeout=connection_check_timeout, version_mismatch_action=version_mismatch_action)
        return session


def interact(
    session_class,
    frontend_url,
    session_id,
    token,
    debug_no_auth,
    backend,
    connection_check_timeout,
    version_mismatch_action,
):
    """Connect to an existing frontend session. See :obj:`carta.session.Session.interact`.

    A backend which is passed in is attached to the session, but it is not stopped if the connection fails.
    """
    with _Startup() as startup:
        session = startup.connect(
            session_class,
            frontend_url,
            token,
            debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
            session_id=session_id,
        )
    session._attach_resources(backend=backend)
    return session


def attach(session_class, session_id, settings_folder, connection_check_timeout, version_mismatch_action):
    """Connect to a window which is open on this computer. See :obj:`carta.session.Session.attach`."""
    window = local._find(session_id, settings_folder)
    with _Startup() as startup:
        startup.protocol = window.server.protocol()
        session = session_class(window.session_id, startup.protocol)
        session._validate_session(timeout=connection_check_timeout, version_mismatch_action=version_mismatch_action)
    return session


def from_env(session_class, connection_check_timeout, version_mismatch_action):
    """Connect to the session which the environment variables give. See :obj:`carta.session.Session.from_env`."""
    url, session_id, token = (os.environ.get(name, "").strip() for name in (_ENV_URL, _ENV_SESSION_ID, _ENV_TOKEN))
    missing = [name for name, value in ((_ENV_URL, url), (_ENV_SESSION_ID, session_id)) if not value]
    if missing:
        raise CartaBadSession(
            f"The environment does not say to which CARTA session to connect: {' and '.join(missing)} "
            f"{'is' if len(missing) == 1 else 'are'} not set. For a CARTA window which is open on this computer, "
            "use `Session.attach()`."
        )
    if not re.fullmatch(r"[0-9]+", session_id):
        raise CartaBadSession(
            f"The environment variable {_ENV_SESSION_ID} must be a session ID, which is a whole number."
        )
    return interact(
        session_class,
        url,
        int(session_id),
        BackendToken(token) if token else None,
        False,
        None,
        connection_check_timeout,
        version_mismatch_action,
    )


def start_and_interact(
    session_class,
    executable_path,
    remote_host,
    params,
    token,
    frontend_url_timeout,
    session_creation_timeout,
    connection_check_timeout,
    version_mismatch_action,
):
    """Start a backend and connect to the session it opens in the user's browser. See :obj:`carta.session.Session.start_and_interact`."""
    with _Startup() as startup:
        backend = startup.start_backend(
            ("--enable_scripting", *params),
            executable_path,
            remote_host,
            token,
            frontend_url_timeout,
            session_creation_timeout,
        )
        if backend.frontend_url is None:
            raise CartaBadSession("Could not parse CARTA frontend URL from backend output.")
        if backend.last_session_id is None:
            raise CartaBadSession("Could not parse default CARTA session ID from backend output.")
        session = startup.connect(
            session_class,
            backend.frontend_url,
            token,
            backend.debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
            session_id=int(backend.last_session_id),
        )
    session._attach_resources(backend=backend)
    return session


def create(
    session_class,
    browser,
    frontend_url,
    token,
    backend,
    timeout,
    debug_no_auth,
    connection_check_timeout,
    version_mismatch_action,
):
    """Create a new frontend session in a browser. See :obj:`carta.session.Session.create`.

    The browser is closed if creating the session fails. A backend which is passed in is attached to the session, but it is not stopped if creating the session fails.
    """
    browser._require_selenium()
    with _Startup(browser) as startup:
        session = startup.connect(
            session_class,
            frontend_url,
            token,
            debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
            timeout=timeout,
        )
        session._hide_alerts_in_headless_browser(browser)
    # Attach the resources only now, so that a failed session does not close them a second time.
    session._attach_resources(browser=browser, backend=backend)
    return session


def start_and_create(
    session_class,
    browser,
    executable_path,
    remote_host,
    params,
    timeout,
    token,
    frontend_url_timeout,
    connection_check_timeout,
    version_mismatch_action,
):
    """Start a backend and create a new frontend session in a browser. See :obj:`carta.session.Session.start_and_create`.

    The browser is closed and the backend is stopped if creating the session fails.
    """
    browser._require_selenium()
    with _Startup(browser) as startup:
        backend = startup.start_backend(
            ("--no_browser", "--enable_scripting", *params),
            executable_path,
            remote_host,
            token,
            frontend_url_timeout,
            0,
        )
        if backend.frontend_url is None:
            raise CartaBadSession("Could not parse CARTA frontend URL from backend output.")
        session = startup.connect(
            session_class,
            backend.frontend_url,
            backend.token,
            backend.debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
            timeout=timeout,
        )
        session._hide_alerts_in_headless_browser(browser)
    # Attach the resources only now, so that a failed session does not close them a second time.
    session._attach_resources(browser=browser, backend=backend)
    return session
