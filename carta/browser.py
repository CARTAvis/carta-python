"""This module provides browser objects which can be used to create new sessions. It depends on the ``selenium`` library. The desired browser and its corresponding web driver also have to be installed."""

import time

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.by import By
    from selenium.common.exceptions import NoSuchElementException
except ModuleNotFoundError as error:
    if error.name != "selenium":
        raise
    webdriver = None
    Options = None
    Service = None
    By = None
    NoSuchElementException = None
    _SELENIUM_IMPORT_ERROR = error
else:
    _SELENIUM_IMPORT_ERROR = None

from .backend import Backend, _BackendParams, _EXECUTABLE_PATH, _stop_after_error
from .constants import VersionMismatchAction
from .util import CartaBadSession
from .protocol import Protocol
from .session import Session
from .token import _ANY_TOKEN, _BACKEND_TOKEN
from .validation import validate, String, Number, Constant, Boolean, NoneOr, InstanceOf


def _require_selenium():
    if _SELENIUM_IMPORT_ERROR is not None:
        raise CartaBadSession(
            "Browser automation requires the optional Selenium dependency.\n\n"
            "Install it with pip:\n"
            '  python -m pip install --upgrade "carta-python[browser]"\n\n'
            "For a uv-managed script:\n"
            '  uv add --script your_script.py "carta-python[browser]"\n'
            "  uv run your_script.py\n\n"
            "If your script already pins carta-python, include the same "
            "version constraint when adding the browser extra, for example:\n"
            "  uv add --script your_script.py "
            '"carta-python[browser]~=2.0.0" --upgrade-package carta-python\n'
            "  uv run your_script.py"
        ) from _SELENIUM_IMPORT_ERROR


class Browser:
    """The top-level browser class.

    Some common use cases are provided as subclasses, but you may instantiate this class directly to create a browser with custom configuration.

    Parameters
    ----------
    driver_class : a selenium web driver class
        The class to use for the browser driver.
    **kwargs
        Keyword arguments which will be passed to the driver class constructor.

    Attributes
    ----------
    driver : :obj:`selenium.webdriver.remote.webdriver.WebDriver`
        The browser driver.
    """

    def __init__(self, driver_class, **kwargs):
        self.driver = driver_class(**kwargs)

    @validate(
        String(),
        _ANY_TOKEN,
        NoneOr(InstanceOf(Backend)),
        Number(min=0),
        Boolean(),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    def new_session_from_url(
        self,
        frontend_url,
        token=None,
        backend=None,
        timeout=10,
        debug_no_auth=False,
        connection_check_timeout=10,
        version_mismatch_action=VersionMismatchAction.ERROR,
    ):
        """Create a new session by connecting to an existing backend.

        You can use :obj:`carta.session.Session.create`, which wraps this method.

        Parameters
        ----------
        frontend_url : string
            The URL of the frontend.
        token : :obj:`carta.token.Token`, optional
            The security token used by the CARTA instance. May be omitted if the URL contains a token.
        backend : :obj:`carta.backend.Backend`
            The backend object associated with this session, if any. This is set if this method is called from :obj:`carta.browser.Browser.new_session_with_backend`.
        timeout : number, optional
            The number of seconds to spend parsing the frontend for connection information. 10 seconds by default.
        debug_no_auth : boolean
            Disable authentication. This should be set if the backend has been started with the ``--debug_no_auth`` option. This is provided for debugging purposes only and should not be used under normal circumstances.
        connection_check_timeout : number, optional
            Maximum time in seconds to wait for the startup validation action.
            Default: 10 seconds.
        version_mismatch_action : :obj:`carta.constants.VersionMismatchAction`, optional
            Whether a version mismatch should produce a warning or raise an
            exception. ``VersionMismatchAction.ERROR`` is the default.

        Returns
        -------
        :obj:`carta.session.Session`
            A session object connected to a new frontend session running in this browser.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter does not satisfy its type or range constraints.
        CartaBadToken
            If an invalid token was provided.
        CartaBadUrl
            If an invalid URL was provided.
        CartaBadSession
            If the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """

        _require_selenium()
        protocol = None
        try:
            protocol = Protocol(frontend_url, token, debug_no_auth=debug_no_auth)

            if protocol.controller_auth:
                # A limitation of Selenium is that to add cookies for a domain you have to be at that domain already.
                self.driver.get(protocol.frontend_url)
                self.driver.add_cookie(protocol.cookie())

            self.driver.get(protocol.frontend_url)
            session = Session(self._wait_for_session_id(timeout), protocol)
            session._validate_session(timeout=connection_check_timeout, version_mismatch_action=version_mismatch_action)
        except BaseException:
            # Close the browser on any failure, including KeyboardInterrupt, so no driver process is left behind.
            self._close_after_error()
            if protocol is not None:
                try:
                    protocol.close()
                except Exception:
                    pass
            raise
        session._attach_resources(browser=self, backend=backend)
        return session

    @validate(
        _EXECUTABLE_PATH,
        NoneOr(String()),
        _BackendParams(),
        Number(min=0),
        _BACKEND_TOKEN,
        Number(min=0),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    def new_session_with_backend(
        self,
        executable_path="carta",
        remote_host=None,
        params=tuple(),
        timeout=10,
        token=None,
        frontend_url_timeout=10,
        connection_check_timeout=10,
        version_mismatch_action=VersionMismatchAction.ERROR,
    ):
        """Create a new session after launching a new backend process.

        You can use :obj:`carta.session.Session.start_and_create`, which wraps this method. This method starts a backend process, parses the frontend URL from the output, and calls :obj:`carta.browser.Browser.new_session_from_url`.

        Parameters
        ----------
        executable_path : string, optional
            A custom path to the CARTA backend executable. The default is ``"carta"``. On macOS, the default uses the CARTA desktop app in /Applications if it is installed; see :obj:`carta.backend.Backend`.
        remote_host : string, optional
            A remote host where the backend process should be launched, which must be accessible through passwordless ssh. By default the backend process is launched on the local host.
        params : iterable, optional
            Additional parameters to be passed to the backend process. By default scripting is enabled and the automatic browser is disabled. The parameters are appended to the end of the command, so a positional parameter for a data directory can be included. Example: ``["--verbosity", 5, "--port", 3010]``
        timeout : number, optional
            The number of seconds to spend parsing the frontend for connection information. 10 seconds by default.
        token : :obj:`carta.token.BackendToken`, optional
            The security token to use. Parsed from the backend output by default.
        frontend_url_timeout : integer
            How long to keep checking the backend output for the frontend URL. Default: 10 seconds.
        connection_check_timeout : number, optional
            Maximum time in seconds to wait for the startup validation action.
            Default: 10 seconds.
        version_mismatch_action : :obj:`carta.constants.VersionMismatchAction`, optional
            Whether a version mismatch should produce a warning or raise an
            exception. ``VersionMismatchAction.ERROR`` is the default.

        Returns
        -------
        :obj:`carta.session.Session`
            A session object connected to a new frontend session running in this browser.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter does not satisfy its type or range constraints.
        CartaBadToken
            If an invalid token was provided.
        CartaBadUrl
            If an invalid URL was provided.
        CartaBadSession
            If the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """

        backend = Backend(
            ("--no_browser", "--enable_scripting", *params),
            executable_path,
            remote_host,
            token,
            frontend_url_timeout=frontend_url_timeout,
            session_creation_timeout=0,
        )
        try:
            started = backend.start()
        except BaseException:
            self._stop_backend_and_close(backend)
            raise

        if not started:
            self.exit(f"CARTA backend exited unexpectedly:\n{''.join(backend.errors)}")

        if backend.frontend_url is None:
            self._stop_backend_and_close(backend)
            raise CartaBadSession("Could not parse CARTA frontend URL from backend output.")

        try:
            return self.new_session_from_url(
                backend.frontend_url,
                backend.token,
                backend=backend,
                timeout=timeout,
                debug_no_auth=backend.debug_no_auth,
                connection_check_timeout=connection_check_timeout,
                version_mismatch_action=version_mismatch_action,
            )
        except BaseException:
            _stop_after_error(backend)
            raise

    def _wait_for_session_id(self, timeout):
        """Wait until the frontend shows a session ID which is not 0, and return it."""
        session_id = None

        start = time.time()
        last_error = ""

        while not session_id:
            if time.time() - start > timeout:
                break

            try:
                # We can't use .text because Selenium is too clever to return the text of invisible elements.
                session_id = int(self.driver.find_element(By.ID, "info-session-id").get_attribute("textContent"))
            except (NoSuchElementException, ValueError) as e:
                last_error = str(e)
                time.sleep(1)
                continue  # retry

        if not session_id:
            raise CartaBadSession(f"Could not parse session ID from frontend. Last error: {last_error}")
        return session_id

    def _stop_backend_and_close(self, backend):
        try:
            _stop_after_error(backend)
        finally:
            # Close the browser even if stopping the backend is interrupted.
            self._close_after_error()

    def exit(self, msg):
        """Exit the browser with an error."""
        self._close_after_error()
        raise CartaBadSession(msg)

    def close(self):
        """Shut down the browser driver."""
        self.driver.quit()

    def _close_after_error(self):
        try:
            self.close()
        except Exception:
            pass


class Chrome(Browser):
    """Chrome or Chromium, optionally headless.

    Parameters
    ----------
    headless : boolean, optional
        Run the browser headless (this is the default).
    browser_path : string, optional
        A path to a custom chrome or chromium executable.
    driver_path : string, optional
        A path to a custom chromedriver executable.
    options : iterable, optional
        Additional options. A list of strings, one per option (``--option`` or ``--option=argument``).
    """

    def __init__(self, headless=True, browser_path=None, driver_path=None, options=tuple()):
        _require_selenium()
        chrome_options = Options()
        if headless:
            chrome_options.add_argument("--headless")
        if browser_path:
            chrome_options.binary_location = browser_path
        for opt in options:
            chrome_options.add_argument(opt)

        kwargs = {
            "options": chrome_options,
        }

        # Selenium 4.10 removed the executable_path argument; the driver path
        # is now given to a Service object.
        if driver_path:
            kwargs["service"] = Service(executable_path=driver_path)

        super().__init__(webdriver.Chrome, **kwargs)
