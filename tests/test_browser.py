from carta.backend import Backend
from carta.token import BackendToken, ControllerToken
import inspect
import builtins
import importlib.util
import pathlib
import sys

import pytest

from carta.constants import VersionMismatchAction
from carta.util import CartaBadSession, CartaBadToken, CartaUnsupportedVersion, CartaValidationFailed


class FakeElement:
    def __init__(self, text):
        self.text = text

    def get_attribute(self, name):
        assert name == "textContent"
        return self.text


class FakeDriver:
    def __init__(self, session_id="123", close_error=None):
        self.session_id = session_id
        self.close_error = close_error
        self.urls = []
        self.closed = False
        self.cookies = []

    def get(self, url):
        self.urls.append(url)

    @property
    def current_url(self):
        return self.urls[-1]

    def add_cookie(self, cookie):
        self.cookies.append(cookie)

    def find_element(self, by, value):
        return FakeElement(self.session_id)

    def quit(self):
        if self.close_error:
            raise self.close_error
        self.closed = True


@pytest.fixture
def browser_module():
    pytest.importorskip("selenium")
    import carta.browser

    return carta.browser


def make_browser(browser_class, session_id="123", close_error=None):
    browser = browser_class.__new__(browser_class)
    browser.driver = FakeDriver(session_id=session_id, close_error=close_error)
    return browser


@pytest.fixture
def protocol(mocker):
    """A backend-auth Protocol mock returned by ``carta._launch.Protocol``."""
    protocol = mocker.Mock(controller_auth=False, frontend_url="http://localhost:3000")
    mocker.patch("carta._launch.Protocol", return_value=protocol)
    return protocol


@pytest.fixture
def session(mocker):
    """A Session mock returned by ``carta.browser.Session``."""
    session = mocker.Mock()
    mocker.patch("carta.browser.Session", return_value=session)
    return session


@pytest.fixture
def make_backend(mocker):
    """Return a factory for a started Backend mock returned by ``carta._launch.Backend``."""

    def make_backend(**attributes):
        values = dict(frontend_url="http://localhost:3000", token=BackendToken("token"), debug_no_auth=False, errors=[])
        values.update(attributes)
        backend = mocker.Mock(spec=Backend, **values)
        backend.start.return_value = True
        mocker.patch("carta._launch.Backend", return_value=backend)
        return backend

    return make_backend


def test_browser_imports_without_selenium(monkeypatch):
    original_import = builtins.__import__

    def import_without_selenium(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "selenium" or name.startswith("selenium."):
            raise ModuleNotFoundError("No module named 'selenium'", name="selenium")
        return original_import(name, globals, locals, fromlist, level)

    module_name = "carta._browser_without_selenium_test"
    browser_path = pathlib.Path(__file__).resolve().parents[1] / "carta" / "browser.py"
    spec = importlib.util.spec_from_file_location(module_name, browser_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    monkeypatch.setattr(builtins, "__import__", import_without_selenium)

    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)

    assert module.webdriver is None
    with pytest.raises(CartaBadSession) as error:
        module._require_selenium()

    assert error.value.__cause__ is module._SELENIUM_IMPORT_ERROR


def test_new_session_from_url_runs_connection_check_after_parsing_session_id(mocker, browser_module, protocol):
    browser = make_browser(browser_module.Browser)
    session = mocker.Mock()
    session_class = mocker.patch("carta.browser.Session", return_value=session)

    result = browser.new_session_from_url("http://localhost:3000?token=x", connection_check_timeout=5)

    assert result is session
    session_class.assert_called_once_with(123, protocol)
    session._validate_session.assert_called_once_with(timeout=5, version_mismatch_action=VersionMismatchAction.ERROR)
    session._attach_resources.assert_called_once_with(browser=browser, backend=None)
    assert browser.driver.closed is False


def test_new_session_from_url_passes_mismatch_action(browser_module, protocol, session):
    browser = make_browser(browser_module.Browser)

    browser.new_session_from_url("http://localhost:3000?token=x", version_mismatch_action=VersionMismatchAction.WARN)

    session._validate_session.assert_called_once_with(timeout=10, version_mismatch_action=VersionMismatchAction.WARN)


@pytest.mark.parametrize("error", [CartaUnsupportedVersion("bad version"), KeyboardInterrupt()])
def test_new_session_from_url_closes_browser_and_preserves_validation_error(browser_module, protocol, session, error):
    browser = make_browser(browser_module.Browser)
    session._validate_session.side_effect = error

    with pytest.raises(type(error)):
        browser.new_session_from_url("http://localhost:3000?token=x")

    assert browser.driver.closed is True


@pytest.mark.parametrize("step", ["driver", "session_id", "validation"])
def test_new_session_from_url_closes_protocol_when_later_step_fails(mocker, browser_module, protocol, session, step):
    browser = make_browser(browser_module.Browser)
    error = RuntimeError(f"{step} failed")
    if step == "driver":
        browser.driver.get = mocker.Mock(side_effect=error)
    elif step == "session_id":
        mocker.patch.object(browser, "_wait_for_session_id", side_effect=error)
    else:
        session._validate_session.side_effect = error

    with pytest.raises(RuntimeError, match=f"{step} failed"):
        browser.new_session_from_url("http://localhost:3000?token=x")

    protocol.close.assert_called_once_with()


def test_new_session_from_url_keeps_error_when_protocol_close_fails(browser_module, protocol, session):
    browser = make_browser(browser_module.Browser)
    session._validate_session.side_effect = CartaUnsupportedVersion("bad version")
    protocol.close.side_effect = RuntimeError("close failed")

    with pytest.raises(CartaUnsupportedVersion):
        browser.new_session_from_url("http://localhost:3000?token=x")


def test_new_session_from_url_closes_browser_when_protocol_fails(mocker, browser_module):
    browser = make_browser(browser_module.Browser)
    mocker.patch("carta._launch.Protocol", side_effect=CartaBadToken("bad token"))

    with pytest.raises(CartaBadToken):
        browser.new_session_from_url("http://localhost:3000")

    assert browser.driver.closed is True


def test_new_session_from_url_preserves_validation_error_when_close_fails(browser_module, protocol, session):
    browser = make_browser(browser_module.Browser, close_error=RuntimeError("close failed"))
    session._validate_session.side_effect = CartaUnsupportedVersion("bad version")

    with pytest.raises(CartaUnsupportedVersion):
        browser.new_session_from_url("http://localhost:3000?token=x")


@pytest.mark.parametrize("error", [CartaBadSession("startup failed"), KeyboardInterrupt()])
def test_new_session_with_backend_stops_backend_when_session_creation_fails(
    browser_module, make_backend, protocol, session, error
):
    browser = make_browser(browser_module.Browser)
    backend = make_backend()
    session._validate_session.side_effect = error

    with pytest.raises(type(error)):
        browser.new_session_with_backend()

    backend.stop.assert_called_once_with()
    protocol.close.assert_called_once_with()
    assert browser.driver.closed is True


def test_new_session_with_backend_preserves_error_when_backend_stop_fails(
    browser_module, make_backend, protocol, session
):
    browser = make_browser(browser_module.Browser)
    backend = make_backend()
    backend.stop.side_effect = RuntimeError("stop failed")
    session._validate_session.side_effect = CartaBadSession("startup failed")

    with pytest.raises(CartaBadSession, match="startup failed"):
        browser.new_session_with_backend()

    backend.stop.assert_called_once_with()


def test_new_session_with_backend_attaches_resources_only_after_validation(mocker, browser_module, make_backend):
    browser = make_browser(browser_module.Browser)
    backend = make_backend(debug_no_auth=True)

    class FailingSession(browser_module.Session):
        def _validate_session(self, **kwargs):
            assert self._browser is None
            assert self._backend is None
            raise CartaBadSession("startup failed")

    mocker.patch("carta.browser.Session", FailingSession)

    with pytest.raises(CartaBadSession, match="startup failed"):
        browser.new_session_with_backend()

    assert browser.driver.closed is True
    backend.stop.assert_called_once_with()


def test_new_session_with_backend_passes_version_options(mocker, browser_module, make_backend, protocol, session):
    browser = make_browser(browser_module.Browser)
    backend = make_backend()
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)

    result = browser.new_session_with_backend(
        connection_check_timeout=4, version_mismatch_action=VersionMismatchAction.WARN
    )

    assert result is session
    protocol_class.assert_called_once_with("http://localhost:3000", backend.token, debug_no_auth=False)
    session._validate_session.assert_called_once_with(timeout=4, version_mismatch_action=VersionMismatchAction.WARN)
    session._attach_resources.assert_called_once_with(browser=browser, backend=backend)
    session._hide_alerts_in_headless_browser.assert_called_once_with(browser)


@pytest.mark.parametrize("stop_error", [None, RuntimeError("stop failed")])
def test_new_session_with_backend_stops_backend_when_frontend_url_missing(browser_module, make_backend, stop_error):
    browser = make_browser(browser_module.Browser)
    backend = make_backend(frontend_url=None)
    backend.stop.side_effect = stop_error

    with pytest.raises(CartaBadSession, match="Could not parse CARTA frontend URL from backend output"):
        browser.new_session_with_backend()

    backend.stop.assert_called_once_with()
    assert browser.driver.closed is True


@pytest.mark.parametrize("error", [FileNotFoundError("carta"), KeyboardInterrupt()])
@pytest.mark.parametrize("stop_error", [None, RuntimeError("stop failed")])
def test_new_session_with_backend_cleans_up_when_backend_start_raises(browser_module, make_backend, error, stop_error):
    browser = make_browser(browser_module.Browser)
    backend = make_backend()
    backend.start.side_effect = error
    backend.stop.side_effect = stop_error

    with pytest.raises(type(error)):
        browser.new_session_with_backend()

    backend.stop.assert_called_once_with()
    assert browser.driver.closed is True


@pytest.mark.parametrize("start", [KeyboardInterrupt(), None])
def test_new_session_with_backend_closes_browser_when_backend_stop_is_interrupted(browser_module, make_backend, start):
    browser = make_browser(browser_module.Browser)
    # start=None: the backend starts but prints no frontend URL.
    backend = make_backend(frontend_url=None)
    backend.start.side_effect = start
    backend.stop.side_effect = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        browser.new_session_with_backend()

    assert browser.driver.closed is True


@pytest.mark.parametrize(
    "method,args",
    [
        ("new_session_from_url", ("http://localhost:3000?token=x",)),
        ("new_session_with_backend", ()),
    ],
)
@pytest.mark.parametrize(
    "options",
    [
        {"connection_check_timeout": -1},
        {"connection_check_timeout": 0},
        {"connection_check_timeout": "invalid"},
        {"version_mismatch_action": "invalid"},
    ],
)
@pytest.mark.parametrize("positional", [False, True])
def test_browser_creation_rejects_options_before_side_effects(
    method, args, options, positional, mocker, browser_module
):
    backend = mocker.patch("carta._launch.Backend")
    protocol = mocker.patch("carta._launch.Protocol")
    browser = make_browser(browser_module.Browser)
    browser.driver = mocker.Mock()

    create_session = getattr(browser, method)
    if positional:
        bound = inspect.signature(create_session).bind(*args, **options)
        bound.apply_defaults()
        args, options = bound.args, bound.kwargs

    with pytest.raises(CartaValidationFailed):
        create_session(*args, **options)

    backend.assert_not_called()
    protocol.assert_not_called()
    assert browser.driver.mock_calls == []


@pytest.mark.parametrize(
    "method,options",
    [
        ("new_session_from_url", {"frontend_url": None}),
        ("new_session_from_url", {"token": "token"}),
        ("new_session_from_url", {"backend": object()}),
        ("new_session_from_url", {"timeout": -1}),
        ("new_session_from_url", {"debug_no_auth": "invalid"}),
        ("new_session_with_backend", {"executable_path": None}),
        ("new_session_with_backend", {"remote_host": 123}),
        ("new_session_with_backend", {"params": None}),
        ("new_session_with_backend", {"timeout": -1}),
        ("new_session_with_backend", {"token": "token"}),
        ("new_session_with_backend", {"frontend_url_timeout": -1}),
    ],
)
@pytest.mark.parametrize("positional", [False, True])
def test_browser_creation_validates_all_parameters_before_side_effects(
    method, options, positional, mocker, browser_module
):
    backend = mocker.patch("carta._launch.Backend")
    protocol = mocker.patch("carta._launch.Protocol")
    browser = make_browser(browser_module.Browser)
    browser.driver = mocker.Mock()
    values = {"frontend_url": "http://localhost:3000?token=x"} if method == "new_session_from_url" else {}
    values.update(options)
    create_session = getattr(browser, method)
    bound = inspect.signature(create_session).bind(**values)
    bound.apply_defaults()

    with pytest.raises(CartaValidationFailed):
        if positional:
            create_session(*bound.args, **bound.kwargs)
        else:
            create_session(**values)

    backend.assert_not_called()
    protocol.assert_not_called()
    assert browser.driver.mock_calls == []


@pytest.mark.parametrize("params_kind", ["tuple", "list", "generator"])
def test_browser_startup_accepts_numeric_params_and_zero_waits(params_kind, mocker, browser_module, protocol, session):
    token = BackendToken("token")
    backend = mocker.Mock(spec=Backend, frontend_url="http://localhost:3000", token=token, debug_no_auth=False)
    backend.start.return_value = True
    backend_class = mocker.patch("carta._launch.Backend", return_value=backend)
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)
    browser = make_browser(browser_module.Browser)
    wait_for_session_id = mocker.patch.object(browser, "_wait_for_session_id", return_value=123)
    params = {"tuple": ("--verbosity", 5), "list": ["--verbosity", 5], "generator": iter(("--verbosity", 5))}[
        params_kind
    ]

    result = browser.new_session_with_backend(params=params, token=token, timeout=0, frontend_url_timeout=0)

    assert result is session
    backend_class.assert_called_once_with(
        ("--no_browser", "--enable_scripting", "--verbosity", 5),
        "carta",
        None,
        token,
        frontend_url_timeout=0,
        session_creation_timeout=0,
    )
    protocol_class.assert_called_once_with("http://localhost:3000", token, debug_no_auth=False)
    wait_for_session_id.assert_called_once_with(0)
    session._validate_session.assert_called_once_with(timeout=10, version_mismatch_action=VersionMismatchAction.ERROR)


@pytest.mark.parametrize("token_class", [BackendToken, ControllerToken])
def test_new_session_from_url_accepts_token_types_and_backend(token_class, mocker, browser_module):
    token = token_class("token")
    backend = mocker.Mock(spec=Backend)
    protocol = mocker.Mock(controller_auth=False, frontend_url="http://localhost:3000")
    protocol_class = mocker.patch("carta._launch.Protocol", return_value=protocol)
    session = mocker.Mock()
    mocker.patch("carta.browser.Session", return_value=session)
    browser = make_browser(browser_module.Browser)

    result = browser.new_session_from_url(
        "http://localhost:3000", token=token, backend=backend, timeout=0.1, debug_no_auth=False
    )

    assert result is session
    protocol_class.assert_called_once_with("http://localhost:3000", token, debug_no_auth=False)
    session._attach_resources.assert_called_once_with(browser=browser, backend=backend)


def test_browser_with_block_returns_browser_and_closes_it(browser_module):
    browser = make_browser(browser_module.Browser)

    with browser as result:
        assert result is browser
        assert browser.driver.closed is False

    assert browser.driver.closed is True


def test_browser_with_block_closes_browser_and_propagates_exception(browser_module):
    browser = make_browser(browser_module.Browser)

    with pytest.raises(RuntimeError, match="script failed"):
        with browser:
            raise RuntimeError("script failed")

    assert browser.driver.closed is True


def test_browser_with_block_keeps_original_exception_when_close_fails(browser_module):
    browser = make_browser(browser_module.Browser, close_error=RuntimeError("driver is gone"))
    error = RuntimeError("script failed")

    with pytest.raises(RuntimeError, match="driver is gone") as raised:
        with browser:
            raise error

    assert raised.value.__context__ is error


@pytest.fixture
def chrome_driver(mocker, browser_module):
    return mocker.patch.object(browser_module.webdriver, "Chrome")


@pytest.fixture
def service(mocker, browser_module):
    return mocker.patch.object(browser_module, "Service")


def test_chrome_passes_driver_path_as_service(browser_module, chrome_driver, service):
    browser_module.Chrome(driver_path="/usr/bin/chromedriver")

    service.assert_called_once_with(executable_path="/usr/bin/chromedriver")
    kwargs = chrome_driver.call_args.kwargs
    assert kwargs["service"] is service.return_value
    assert "executable_path" not in kwargs


def test_chrome_without_driver_path_uses_default_service(browser_module, chrome_driver, service):
    browser_module.Chrome()

    service.assert_not_called()
    assert "service" not in chrome_driver.call_args.kwargs
    assert "executable_path" not in chrome_driver.call_args.kwargs


def test_browser_close_twice_quits_the_driver_once(browser_module, mocker):
    browser = make_browser(browser_module.Browser)
    quit = mocker.spy(browser.driver, "quit")

    browser.close()
    browser.close()

    quit.assert_called_once_with()


def test_browser_close_can_be_retried_after_quit_fails(browser_module, mocker):
    browser = make_browser(browser_module.Browser, close_error=RuntimeError("driver is busy"))
    quit = mocker.spy(browser.driver, "quit")

    with pytest.raises(RuntimeError):
        browser.close()
    browser.driver.close_error = None
    browser.close()
    browser.close()

    assert quit.call_count == 2
    assert browser.driver.closed is True


def test_wait_for_session_id_uses_monotonic_clock(browser_module, mocker):
    browser = make_browser(browser_module.Browser)
    browser.driver.find_element = mocker.Mock(side_effect=browser_module.NoSuchElementException("missing"))
    clock = mocker.patch("carta.browser.time")
    clock.time.side_effect = AssertionError("time.time changes when the system clock is set")
    clock.monotonic.side_effect = [0, 0, 5]

    with pytest.raises(CartaBadSession):
        browser._wait_for_session_id(1)


def chrome_arguments(chrome_driver):
    return chrome_driver.call_args.kwargs["options"].arguments


def test_chrome_headless_defaults(browser_module, chrome_driver):
    chrome = browser_module.Chrome()

    assert chrome_arguments(chrome_driver) == [
        "--headless",
        "--window-size=1920,1080",
        "--force-device-scale-factor=1",
        "--hide-scrollbars",
        "--force-color-profile=srgb",
        "--use-gl=angle",
    ]
    assert chrome.headless is True
    chrome.driver.execute_cdp_cmd.assert_called_once_with(
        "Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "light"}]}
    )


def test_chrome_headless_options(browser_module, chrome_driver):
    chrome = browser_module.Chrome(
        window_size=(800, 600),
        device_scale_factor=2,
        color_scheme="dark",
        software_rendering=True,
        options=["--lang=en"],
    )

    arguments = chrome_arguments(chrome_driver)
    assert "--window-size=800,600" in arguments
    assert "--force-device-scale-factor=2" in arguments
    assert arguments[-3:] == ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--lang=en"]
    chrome.driver.execute_cdp_cmd.assert_called_once_with(
        "Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]}
    )


def test_chrome_without_color_scheme(browser_module, chrome_driver):
    chrome = browser_module.Chrome(color_scheme=None)
    chrome.driver.execute_cdp_cmd.assert_not_called()


def test_chrome_not_headless_keeps_the_screen_settings(browser_module, chrome_driver):
    chrome = browser_module.Chrome(headless=False)
    assert chrome.headless is False
    assert chrome_arguments(chrome_driver) == []
    chrome.driver.execute_cdp_cmd.assert_not_called()


def test_chrome_not_headless_with_software_rendering(browser_module, chrome_driver):
    browser_module.Chrome(headless=False, software_rendering=True)
    assert chrome_arguments(chrome_driver) == [
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--enable-unsafe-swiftshader",
    ]


def test_chrome_closes_the_driver_when_the_color_scheme_cannot_be_set(browser_module, chrome_driver):
    chrome_driver.return_value.execute_cdp_cmd.side_effect = RuntimeError("no CDP")
    with pytest.raises(RuntimeError, match="no CDP"):
        browser_module.Chrome()
    chrome_driver.return_value.quit.assert_called_once_with()


@pytest.mark.parametrize(
    "kwargs",
    [{"window_size": (800,)}, {"window_size": (0, 600)}, {"device_scale_factor": 0}, {"color_scheme": "blue"}],
)
def test_chrome_rejects_invalid_settings(browser_module, chrome_driver, kwargs):
    from carta.util import CartaValidationFailed

    with pytest.raises(CartaValidationFailed):
        browser_module.Chrome(**kwargs)
    chrome_driver.assert_not_called()


def test_chrome_accepts_path_objects(browser_module, chrome_driver, mocker):
    from pathlib import Path

    service = mocker.patch.object(browser_module, "Service")
    browser_module.Chrome(driver_path=Path("/opt/chromedriver"), browser_path=Path("/opt/chrome"))
    service.assert_called_once_with(executable_path=str(Path("/opt/chromedriver")))


def test_add_cookie_for_the_host_of_the_page(browser_module):
    browser = make_browser(browser_module.Browser)
    browser._open("https://carta.example.org/frontend/")

    browser._add_cookie({"name": "login"}, "https://CARTA.example.org/frontend/")

    assert browser.driver.cookies == [{"name": "login"}]


def test_add_cookie_refuses_another_host(browser_module):
    browser = make_browser(browser_module.Browser)
    browser._open("https://sso.example.org/login")

    with pytest.raises(CartaBadSession, match="sent from carta.example.org to sso.example.org"):
        browser._add_cookie({"name": "login"}, "https://carta.example.org/frontend/")

    assert browser.driver.cookies == []


@pytest.mark.parametrize(
    "page, url",
    [
        ("https://xn--bcher-kva.example/frontend/", "https://b\u00fccher.example/frontend/"),
        ("https://carta.example.org/frontend/", "https://carta.example.org./frontend/"),
        ("https://carta.example.org:8443/", "https://carta.example.org/"),
    ],
)
def test_add_cookie_for_the_same_host_written_differently(browser_module, page, url):
    browser = make_browser(browser_module.Browser)
    browser._open(page)

    browser._add_cookie({"name": "login"}, url)

    assert browser.driver.cookies == [{"name": "login"}]


def test_add_cookie_refuses_a_page_without_a_host(browser_module):
    browser = make_browser(browser_module.Browser)
    browser._open("about:blank")

    with pytest.raises(CartaBadSession, match="sent from carta.example.org to about:blank"):
        browser._add_cookie({"name": "login"}, "https://carta.example.org/frontend/")
