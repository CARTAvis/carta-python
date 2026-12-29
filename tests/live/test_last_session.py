"""Live tests of the offer to restore the last session, which must not get in the way of a script."""

import time

import pytest

from carta.session import Session

pytestmark = pytest.mark.live

OFFERED = "return app.lastSessionStore ? app.lastSessionStore.offeredSessions.length : -1"


def wait_for(get, expected, timeout=10):
    """Wait until a value is the expected one, and return the last value."""
    end = time.monotonic() + timeout
    while (value := get()) != expected and time.monotonic() < end:
        time.sleep(0.1)
    return value


@pytest.fixture
def new_browser(tmp_path):
    """A function which starts a browser of a user, whose profile stays."""
    webdriver = pytest.importorskip("selenium.webdriver")
    from carta.browser import Browser

    browsers = []

    def start():
        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument(f"--user-data-dir={tmp_path / 'profile'}")
        browsers.append(Browser(webdriver.Chrome, options=options))
        return browsers[-1]

    yield start
    for browser in browsers:
        browser.close()


@pytest.fixture
def address(live_session):
    """The address and the token of the backend of the other tests."""
    backend = live_session._backend
    return backend.frontend_url, backend.token


def names(session):
    return [image.file_name for image in session.images()]


def test_a_script_is_not_asked_about_the_last_session(new_browser, address):
    url, token = address
    options = {"token": token, "version_mismatch_action": "warn"}
    browser = new_browser()
    first = Session.create(browser, url, **options)
    first.open_image("image.fits")
    assert wait_for(lambda: browser.driver.execute_script("return app.lastSessionStore?.hasCopy ?? null"), True, 15)
    first.close()

    # A page which the user opens asks. It stops when a script connects to it.
    browser = new_browser()
    browser.driver.get(url)
    assert wait_for(lambda: browser.driver.execute_script(OFFERED), 1) == 1
    session_id = browser.driver.execute_script("return app.backendService.sessionId")
    session = Session.interact(url, session_id, **options)
    session.open_image("cube.fits")
    assert wait_for(lambda: browser.driver.execute_script(OFFERED), 0) == 0
    assert names(session) == ["cube.fits"]
    session.close()
    browser.close()

    browser = new_browser()
    second = Session.create(browser, url, **options)
    second.open_image("cube.fits")
    time.sleep(2)
    assert browser.driver.execute_script(OFFERED) == 0
    assert names(second) == ["cube.fits"]
    second.close()
