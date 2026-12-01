"""Internal module which starts new sessions and cleans up if starting one fails.

All the session constructors of :obj:`carta.session.Session` and the session methods of :obj:`carta.browser.Browser` use the functions in this module. This module imports neither of those modules: the callers pass in the session class, and the browser is used only through its own methods.
"""

from .backend import Backend, _stop_after_error
from .protocol import Protocol
from .util import CartaBadID, CartaBadSession, CartaBadUrl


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
                self.browser._add_cookie(self.protocol.cookie())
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
            raise CartaBadUrl("Could not parse CARTA frontend URL from backend output.")
        if backend.last_session_id is None:
            raise CartaBadID("Could not parse default CARTA session ID from backend output.")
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
    session._attach_resources(browser=browser, backend=backend)
    return session
