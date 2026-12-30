"""Live tests of ``Session.attach`` and ``Session.list_local_sessions``, with a server and windows of their own."""

import time

import pytest

from carta.backend import Backend
from carta.browser import Chrome
from carta.session import Session
from carta.util import CartaBadSession
from tests.live import conftest

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def server(live_data, tmp_path_factory):
    """A server without a window, and its settings folder. It uses a free port, because the other tests have a server too."""
    home = tmp_path_factory.mktemp("carta-attach-home")
    *params, folder = conftest.backend_params(live_data)
    backend = Backend(
        ["--no_browser", "--enable_scripting", *params, "--port", "0", folder], executable_path=conftest.BACKEND
    )
    with conftest._home(home):
        assert backend.start(), "".join(backend.output)
    settings = home / ".carta-engine"
    try:
        if not (settings / "run").is_dir():
            pytest.skip("this server does not write the file for Session.attach")
        yield backend, settings
    finally:
        backend.stop()


class Window:
    """A page of a user, which no script has used."""

    def __init__(self, url):
        self.browser = Chrome(driver_path=conftest.CHROMEDRIVER) if conftest.CHROMEDRIVER else Chrome()
        self.url = url
        self.browser.driver.get(url)
        self.session_id = self.wait_for_id()

    def run(self, code):
        return self.browser.driver.execute_script(code)

    def wait_for_id(self):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if session_id := self.run("return window.app?.backendService?.sessionId || 0"):
                return session_id
            time.sleep(0.1)
        raise AssertionError("The page did not connect.")

    def keep_busy(self, seconds):
        self.run(f"setTimeout(() => {{const end = Date.now() + {seconds * 1000}; while (Date.now() < end);}}, 500)")
        # The driver returns before the page is busy, because it would wait for the page otherwise.
        time.sleep(0.7)


@pytest.fixture
def open_window(server):
    windows = []

    def open_window():
        windows.append(Window(server[0].frontend_url))
        return windows[-1]

    yield open_window
    for window in windows:
        window.browser.close()


def attach(settings, session_id=None):
    return Session.attach(session_id, settings, version_mismatch_action="warn")


def ids(settings):
    return [session.session_id for session in Session.list_local_sessions(settings)]


def wait_for_ids(settings, expected):
    """The server sees after a moment that a page has gone."""
    end = time.monotonic() + 5
    while (found := ids(settings)) != expected and time.monotonic() < end:
        time.sleep(0.1)
    assert found == expected


def test_no_window(server):
    settings = server[1]
    wait_for_ids(settings, [])
    with pytest.raises(CartaBadSession, match="no window is connected"):
        attach(settings)


def test_one_window(server, open_window):
    settings = server[1]
    window = open_window()
    with attach(settings) as session:
        assert session.session_id == window.session_id
        session.open_image("image.fits")
        assert session.images()[0].file_name == "image.fits"
    # The page and the server stay.
    [found] = Session.list_local_sessions(settings)
    assert (found.session_id, found.images, found.status) == (window.session_id, ("image.fits",), "ready")
    assert window.run("return app.frames.length") == 1


def test_two_windows(server, open_window):
    settings = server[1]
    first, second = open_window(), open_window()
    assert first.session_id != second.session_id
    attach(settings, first.session_id).open_image("cube.fits")
    assert ids(settings) == [second.session_id, first.session_id]
    with pytest.raises(CartaBadSession, match="2 CARTA windows are open") as e:
        attach(settings)
    assert f"- {first.session_id}: cube.fits (" in str(e.value)
    assert f"- {second.session_id}: no images (" in str(e.value)
    assert server[0].token.string not in str(e.value)
    # Only the window which a script has used shows the sign for scripts.
    shown = "return app.scripting.connection.isShown"
    assert [first.run(shown), second.run(shown)] == [True, False]
    assert attach(settings, str(second.session_id)).images() == []


def test_a_busy_window(server, open_window):
    settings = server[1]
    window = open_window()
    window.keep_busy(5)
    start = time.monotonic()
    [found] = Session.list_local_sessions(settings)
    assert (found.images, found.status) == (None, "busy")
    assert time.monotonic() - start < 4
    # It waits until the page answers.
    assert attach(settings).session_id == window.session_id


def test_a_window_in_which_scripts_are_stopped(server, open_window):
    settings = server[1]
    window = open_window()
    window.run("app.scripting.connection.stop()")
    [found] = Session.list_local_sessions(settings)
    assert (found.images, found.status) == (None, "stopped")
    with pytest.raises(CartaBadSession, match="stopped scripts"):
        attach(settings)
    window.run("app.scripting.connection.allow()")
    attach(settings)


def test_a_page_which_is_loaded_again_has_only_its_new_id(server, open_window):
    settings = server[1]
    window = open_window()
    old = window.session_id
    window.browser.driver.refresh()
    new = window.wait_for_id()
    assert new != old
    wait_for_ids(settings, [new])
    with pytest.raises(CartaBadSession, match=f"session ID {old} is open"):
        attach(settings, old)


def test_the_session_of_the_environment(server, open_window, monkeypatch):
    backend = server[0]
    window = open_window()
    monkeypatch.setenv("CARTA_PYTHON_URL", backend.frontend_url.split("?")[0])
    monkeypatch.setenv("CARTA_PYTHON_SESSION_ID", str(window.session_id))
    monkeypatch.setenv("CARTA_PYTHON_TOKEN", backend.token.string)
    assert Session.from_env(version_mismatch_action="warn").images() == []
