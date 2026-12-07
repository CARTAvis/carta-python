"""This module provides browser objects which can be used to create new sessions. It depends on the ``selenium`` library. The desired browser and its corresponding web driver also have to be installed."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any, Literal, Self, TYPE_CHECKING

import os
import time
import urllib.parse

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

from . import _launch
from ._launch import _document_parameters
from .backend import Backend, _BackendParams, _EXECUTABLE_PATH
from .constants import VersionMismatchAction
from .util import CartaBadSession
from .session import Session
from .token import _ANY_TOKEN, _BACKEND_TOKEN
from .validation import validate, String, Number, Constant, Boolean, NoneOr, InstanceOf, IterableOf, OneOf, LocalPath

if TYPE_CHECKING:
    from .token import BackendToken, ControllerToken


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


def _host(url):
    """The host name of a URL, in the form which browsers report: in lowercase, with international names encoded and without a final dot."""
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return None
    host = host.rstrip(".")
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


class Browser:
    """The top-level browser class.

    Some common use cases are provided as subclasses, but you may instantiate this class directly to create a browser with custom configuration.

    The browser can be used as a context manager. When the ``with`` block ends, also because of an exception, :obj:`carta.browser.Browser.close` is called. For example::

        with Chrome() as browser:
            session = Session.create(browser, frontend_url)

    This closes only the browser. A session created with the browser also closes it, together with any backend process that the session started, so it is usually simpler to use the session as the context manager instead::

        with Session.start_and_create(Chrome()) as session:
            ...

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

    headless = False
    """Whether the browser runs without a window. Alert dialogs are turned off in a headless browser, because nobody could close them."""

    def __init__(self, driver_class: Any, **kwargs: Any) -> None:
        self.driver = driver_class(**kwargs)

    def __enter__(self) -> Self:
        """Return this browser, so that it can be used in a ``with`` statement."""
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        """Close this browser at the end of a ``with`` block.

        An exception raised in the block is not suppressed. If :obj:`carta.browser.Browser.close` also raises, the original exception is kept as the context of the new one.
        """
        self.close()

    @validate(
        String(),
        _ANY_TOKEN,
        NoneOr(InstanceOf(Backend)),
        Number(min=0),
        Boolean(),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def new_session_from_url(
        self,
        frontend_url: str,
        token: BackendToken | ControllerToken | None = None,
        backend: Backend | None = None,
        timeout: float = 10,
        debug_no_auth: bool = False,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Session:
        """Create a new session by connecting to an existing backend.

        :obj:`carta.session.Session.create` does the same, without the ``backend`` parameter.

        Parameters
        ----------
        frontend_url : string
            The URL of the frontend.
        <<token>>
        backend : :obj:`carta.backend.Backend`
            The backend object associated with this session, if any. It is stopped when the session is closed, but not if creating the session fails.
        <<timeout>>
        <<debug_no_auth>>
        <<connection_check_timeout>>
        <<version_mismatch_action>>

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
        return _launch.create(
            Session,
            self,
            frontend_url,
            token,
            backend,
            timeout,
            debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
        )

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
    @_document_parameters
    def new_session_with_backend(
        self,
        executable_path: str | os.PathLike[str] = "carta",
        remote_host: str | None = None,
        params: Iterable[object] = tuple(),
        timeout: float = 10,
        token: BackendToken | None = None,
        frontend_url_timeout: float = 10,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Session:
        """Create a new session after launching a new backend process.

        :obj:`carta.session.Session.start_and_create` does the same. This method starts a backend process, parses the frontend URL from the output, and connects to it as :obj:`carta.browser.Browser.new_session_from_url` does.

        Parameters
        ----------
        <<executable_path>>
        <<remote_host>>
        <<headless_params>>
        <<timeout>>
        <<backend_token>>
        <<frontend_url_timeout>>
        <<connection_check_timeout>>
        <<version_mismatch_action>>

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
        return _launch.start_and_create(
            Session,
            self,
            executable_path,
            remote_host,
            params,
            timeout,
            token,
            frontend_url_timeout,
            connection_check_timeout,
            version_mismatch_action,
        )

    _require_selenium = staticmethod(_require_selenium)

    def _open(self, url):
        """Open a URL in the browser."""
        self.driver.get(url)

    def _add_cookie(self, cookie, url):
        """Add a cookie for the domain of the page which is open, which must be the host of *url*."""
        expected = _host(url)
        current_url = self.driver.current_url
        current = _host(current_url)
        if current != expected:
            raise CartaBadSession(
                f"The browser was sent from {expected} to {current or current_url}, so the controller login cannot be added. "
                "Check the frontend URL, and whether the controller redirects it to another host."
            )
        self.driver.add_cookie(cookie)

    def _wait_for_session_id(self, timeout):
        """Wait until the frontend shows a session ID which is not 0, and return it."""
        session_id = None

        start = time.monotonic()
        last_error = ""

        while not session_id:
            if time.monotonic() - start > timeout:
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

    def exit(self, msg: str) -> None:
        """Exit the browser with an error."""
        self._close_after_error()
        raise CartaBadSession(msg)

    def close(self) -> None:
        """Shut down the browser driver.

        Calling this method more than once has no further effect. If shutting down the driver fails, the browser is not marked as closed, so this method can be called again.
        """
        if getattr(self, "_closed", False):
            return
        self.driver.quit()
        self._closed = True

    def _close_after_error(self):
        try:
            self.close()
        except Exception:
            pass


class Chrome(Browser):
    """Chrome or Chromium, optionally headless.

    In headless mode the browser is set up so that exported images are the same on every computer with the same CARTA preferences: the window size and the device pixel ratio are fixed, scroll bars are hidden, colors use the sRGB profile, WebGL uses ANGLE, and the page uses the light color scheme. A theme set in the CARTA preferences, such as a dark theme, takes precedence over the color scheme; the backend reads the preferences of the user who runs it. These settings are not applied to a browser which is not headless, which keeps the size of the user's screen.

    Parameters
    ----------
    headless : boolean, optional
        Run the browser headless (this is the default).
    browser_path : string or path object, optional
        A path to a custom chrome or chromium executable.
    driver_path : string or path object, optional
        A path to a custom chromedriver executable.
    options : iterable, optional
        Additional options. A list of strings, one per option (``--option`` or ``--option=argument``). They are added after the options set by this class, so they can override them.
    window_size : tuple of two integers, optional
        The size of the headless browser window, in pixels. The default is ``(1920, 1080)``.
    device_scale_factor : number, optional
        The device pixel ratio of the headless browser. The default is ``1``, so that an exported image has the same size on a laptop with a high-resolution screen as on a server.
    color_scheme : string, optional
        The color scheme reported to the page in headless mode: ``"light"`` (the default) or ``"dark"``, or ``None`` to use the system setting. CARTA follows it unless a theme is set in its preferences.
    software_rendering : boolean, optional
        Use the SwiftShader software renderer for WebGL. Use this on a server without a GPU, where WebGL may not work otherwise. The default is ``False``.

    Attributes
    ----------
    headless : boolean
        Whether the browser is headless.
    color_scheme : string or None
        The color scheme reported to the page: ``"light"`` or ``"dark"``, or ``None`` if the browser is not headless or uses the system setting.
    """

    @validate(
        Boolean(),
        NoneOr(LocalPath()),
        NoneOr(LocalPath()),
        IterableOf(String()),
        IterableOf(Number(min=1, step=1), min_size=2, max_size=2),
        Number(min=0, interval=Number.EXCLUDE),
        NoneOr(OneOf("light", "dark")),
        Boolean(),
    )
    def __init__(
        self,
        headless: bool = True,
        browser_path: str | os.PathLike[str] | None = None,
        driver_path: str | os.PathLike[str] | None = None,
        options: Collection[str] = tuple(),
        window_size: tuple[int, int] = (1920, 1080),
        device_scale_factor: float = 1,
        color_scheme: Literal["light", "dark"] | None = "light",
        software_rendering: bool = False,
    ) -> None:
        _require_selenium()
        chrome_options = Options()
        for opt in self._options(headless, window_size, device_scale_factor, software_rendering):
            chrome_options.add_argument(opt)
        if browser_path:
            chrome_options.binary_location = os.fspath(browser_path)
        for opt in options:
            chrome_options.add_argument(opt)

        kwargs = {
            "options": chrome_options,
        }

        # Selenium 4.10 removed the executable_path argument; the driver path
        # is now given to a Service object.
        if driver_path:
            kwargs["service"] = Service(executable_path=os.fspath(driver_path))

        super().__init__(webdriver.Chrome, **kwargs)

        self.headless = headless
        self.color_scheme = color_scheme if headless else None
        if self.color_scheme is not None:
            try:
                self.driver.execute_cdp_cmd(
                    "Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-color-scheme", "value": self.color_scheme}]},
                )
            except BaseException:
                self._close_after_error()
                raise

    @staticmethod
    def _options(headless, window_size, device_scale_factor, software_rendering):
        """The command line options for the given settings."""
        options = []
        if headless:
            width, height = window_size
            options += [
                "--headless",
                f"--window-size={int(width)},{int(height)}",
                f"--force-device-scale-factor={device_scale_factor:g}",
                "--hide-scrollbars",
                "--force-color-profile=srgb",
            ]
        if headless or software_rendering:
            options.append("--use-gl=angle")
        if software_rendering:
            options += ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        return options
