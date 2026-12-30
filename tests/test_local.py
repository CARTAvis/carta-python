"""Tests of finding the CARTA windows on this computer, with a small server and with locks held by another process."""

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from carta import local
from carta.session import Session
from carta.util import CartaBadSession, CartaUnsupportedVersion, CartaValidationFailed

TOKEN = "secret-token-5d1c"

HOLD_LOCK = """
import sys
f = open(sys.argv[1], "r+b")
if sys.platform == "win32":
    import msvcrt
    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
else:
    import fcntl
    fcntl.flock(f, (fcntl.LOCK_SH if sys.argv[2] == "shared" else fcntl.LOCK_EX) | fcntl.LOCK_NB)
print("locked", flush=True)
sys.stdin.read()
"""


class FakeCarta:
    """A server with windows. The value of a window is its images, or a function which gives the response."""

    def __init__(self, windows, token=TOKEN):
        self.windows = windows
        self.token = token
        self.version = "7.0.0"
        self.requests = []
        self.sessions_answer = None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, status, body=None):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def is_allowed(self):
                fake.requests.append((self.path, self.headers.get("Authorization")))
                if fake.token and self.headers.get("Authorization") != f"Bearer {fake.token}":
                    self.answer(403)
                    return False
                return True

            def do_GET(self):
                if not self.is_allowed():
                    return
                if fake.sessions_answer is not None:
                    self.answer(*fake.sessions_answer)
                    return
                sessions = [
                    {"sessionId": id, "connectedAt": f"2026-12-30T05:00:{second:02}Z"}
                    for second, id in enumerate(fake.windows)
                ]
                self.answer(200, {"sessions": sessions[::-1]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self.is_allowed():
                    return
                window = fake.windows[body["session_id"]]
                try:
                    if callable(window):
                        self.answer(*window())
                    elif body["action"] == "getWindowSummary":
                        assert body["path"] == "scripting"
                        self.answer(200, {"success": True, "response": {"images": window}})
                    else:
                        self.answer(200, {"success": True, "response": fake.version})
                except (BrokenPipeError, ConnectionError):
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/prefix/"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def settings(tmp_path):
    (tmp_path / "run").mkdir()
    return tmp_path


@pytest.fixture
def hold():
    """A function which lets another process hold the lock of a file."""
    processes = []

    def hold(path, kind="exclusive"):
        path.touch()
        process = subprocess.Popen(
            [sys.executable, "-c", HOLD_LOCK, str(path), kind],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        processes.append(process)
        assert process.stdout.readline().strip() == b"locked"
        return process

    yield hold
    for process in processes:
        process.communicate()


@pytest.fixture
def start(settings, hold):
    """A function which starts a server and writes its file as CARTA does. Without *locked*, CARTA has ended."""
    servers = []

    def start(windows, pid=None, locked=True, token=TOKEN, **changes):
        carta = FakeCarta(windows, token)
        servers.append(carta)
        path = settings / "run" / f"{100000 + len(servers) if pid is None else pid}.json"
        content = {
            "version": 1,
            "pid": int(path.stem),
            "hostname": socket.gethostname(),
            "startedAt": "2026-12-30T05:00:00Z",
            "url": carta.url,
            "token": token,
            "program": "carta-engine 7.0.0-dev",
        }
        path.write_text(json.dumps({**content, **changes}))
        lock = path.with_suffix(".lock")
        if locked:
            hold(lock)
        else:
            lock.touch()
        return carta

    yield start
    for server in servers:
        server.close()


def slow():
    time.sleep(1)
    return 200, {"success": True, "response": {"images": []}}


def stopped():
    return 200, {"success": False, "message": "The user stopped scripts in CARTA", "reason": "stopped_by_user"}


def test_attach_to_the_only_window(settings, start):
    carta = start({7: ["a.fits"]})
    session = Session.attach(settings_folder=settings)
    assert isinstance(session, Session)
    assert session.session_id == 7
    assert session.carta_version == "7.0.0"
    assert session._browser is None and session._backend is None
    assert TOKEN not in repr(session)
    assert carta.requests == [
        ("/prefix/api/scripting/sessions", f"Bearer {TOKEN}"),
        ("/prefix/api/scripting/action", f"Bearer {TOKEN}"),
    ]
    session.close()
    # The window and the server are still there.
    assert [s.session_id for s in Session.list_local_sessions(settings)] == [7]


def test_attach_returns_the_subclass(settings, start):
    class MySession(Session):
        pass

    start({7: []})
    assert type(MySession.attach(settings_folder=settings)) is MySession


def test_without_a_token(settings, start):
    carta = start({7: []}, token="")
    assert Session.attach(settings_folder=settings).session_id == 7
    assert {authorization for _, authorization in carta.requests} == {None}


def test_default_settings_folder(tmp_path, settings, start, monkeypatch):
    start({7: []})
    home = tmp_path / "home"
    home.mkdir()
    settings.joinpath("run").rename(home / "moved")
    (home / ".carta-engine").mkdir()
    (home / "moved").rename(home / ".carta-engine" / "run")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    assert Session.attach().session_id == 7


if sys.platform == "win32":
    # An open file keeps its folder from being renamed there.
    test_default_settings_folder = pytest.mark.skip(reason="the folder is in use")(test_default_settings_folder)


def test_list_local_sessions(settings, start, monkeypatch):
    monkeypatch.setattr(local, "_PAGE_TIMEOUT", 0.3)
    first = start({1: ["a.fits", "b.fits"], 2: slow, 3: stopped, 4: lambda: (404,), 5: []})
    sessions = Session.list_local_sessions(settings)
    assert [(s.session_id, s.images, s.status) for s in sessions] == [
        (5, (), "ready"),
        (3, None, "stopped"),
        (2, None, "busy"),
        (1, ("a.fits", "b.fits"), "ready"),
    ]
    assert {s.url for s in sessions} == {first.url}
    assert sessions[-1].opened.isoformat() == "2026-12-30T05:00:00+00:00"
    assert TOKEN not in repr(sessions)


def test_a_frontend_which_cannot_give_its_images_is_listed(settings, start):
    start({1: lambda: (200, {"success": False, "message": "Missing action function"})})
    [session] = Session.list_local_sessions(settings)
    assert (session.images, session.status) == (None, "ready")


def test_several_windows(settings, start, monkeypatch):
    monkeypatch.setattr(local, "_PAGE_TIMEOUT", 0.3)
    start({1: ["a.fits", "b.fits"], 2: []})
    start({3: slow, 4: stopped})
    with pytest.raises(CartaBadSession, match="4 CARTA windows are open") as e:
        Session.attach(settings_folder=settings)
    text = str(e.value)
    for line in ("- 1: a.fits, b.fits (", "- 2: no images (", "- 3: busy (", "- 4: the user has stopped scripts ("):
        assert line in text
    assert TOKEN not in text
    monkeypatch.undo()
    assert Session.attach("2", settings).session_id == 2


def test_unknown_session_id(settings, start):
    start({1: ["a.fits"]})
    with pytest.raises(CartaBadSession, match="session ID 9 is open(.|\n)*- 1: a.fits"):
        Session.attach(9, settings)


def test_two_windows_with_the_same_id(settings, start):
    start({1: ["a.fits"]})
    start({1: ["b.fits"]})
    with pytest.raises(CartaBadSession, match="2 CARTA windows have the session ID 1") as e:
        Session.attach(1, settings)
    assert "a.fits" in str(e.value) and "b.fits" in str(e.value)


def test_no_window(settings, start):
    with pytest.raises(CartaBadSession, match="No open CARTA window") as e:
        Session.attach(settings_folder=settings)
    for hint in ("--enable-scripting", "carta-python auth login URL", "Session.interact", "--settings-folder"):
        assert hint in str(e.value)
    assert Session.list_local_sessions(settings) == []

    start({})
    with pytest.raises(CartaBadSession, match="no window is connected"):
        Session.attach(settings_folder=settings)


def test_missing_settings_folder(tmp_path):
    with pytest.raises(CartaBadSession, match="does not exist"):
        Session.attach(settings_folder=tmp_path / "missing")


def test_an_old_file_gets_no_request(settings, start):
    carta = start({1: []}, locked=False)
    assert Session.list_local_sessions(settings) == []
    (settings / "run" / "100001.lock").unlink()
    assert Session.list_local_sessions(settings) == []
    assert carta.requests == []
    assert (settings / "run" / "100001.json").exists()


def test_the_lock_is_free_after_the_process_was_killed(settings, hold):
    path = settings / "run" / "1.lock"
    process = hold(path)
    assert local._is_locked(path) is True
    process.kill()
    process.wait()
    assert local._is_locked(path) is False
    # Looking at it does not keep the lock.
    hold(path)
    assert local._is_locked(path) is True


@pytest.mark.skipif(sys.platform == "win32", reason="there are no shared locks in msvcrt")
def test_another_script_which_looks_at_an_old_file_is_not_carta(settings, start, hold):
    carta = start({1: []}, locked=False)
    hold(settings / "run" / "100001.lock", "shared")
    assert Session.list_local_sessions(settings) == []
    assert carta.requests == []


def test_a_lock_which_cannot_be_checked(settings, start, mocker):
    carta = start({1: []})
    mocker.patch("carta.local._is_locked", return_value=None)
    with pytest.raises(CartaBadSession, match="Could not check"):
        Session.attach(settings_folder=settings)
    assert carta.requests == []


@pytest.mark.parametrize(
    "platform, is_running, is_found",
    [("darwin", True, True), ("darwin", False, False), ("linux", True, False)],
)
@pytest.mark.skipif(sys.platform == "win32", reason="os.kill ends the process there")
def test_another_hostname(settings, start, mocker, platform, is_running, is_found):
    carta = start({1: []}, pid=os.getpid() if is_running else 2**22 + 12345, hostname="another-computer")
    mocker.patch.object(local.sys, "platform", platform)
    assert len(Session.list_local_sessions(settings)) == is_found
    assert bool(carta.requests) == is_found


def test_another_format_version(settings, start):
    carta = start({1: []}, version=2)
    with pytest.raises(CartaBadSession, match="Upgrade carta-python"):
        Session.attach(settings_folder=settings)
    assert carta.requests == []


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"version": 1}', f'{{"token": "{TOKEN}" "'])
def test_a_damaged_file(settings, hold, text):
    (settings / "run" / "5.json").write_text(text)
    hold(settings / "run" / "5.lock")
    with pytest.raises(CartaBadSession, match="Could not read") as e:
        Session.attach(settings_folder=settings)
    assert TOKEN not in str(e.value) and e.value.__context__ is None


@pytest.mark.parametrize("answer", [(403,), (500,), (200, []), (200, {"sessions": [{}]}), (200, None)])
def test_a_server_which_does_not_answer_as_expected(settings, start, answer):
    start({1: []}).sessions_answer = answer
    other = start({2: []})
    assert Session.attach(settings_folder=settings).session_id == 2
    other.sessions_answer = answer
    with pytest.raises(CartaBadSession, match="did not answer as expected") as e:
        Session.attach(settings_folder=settings)
    assert TOKEN not in str(e.value)


def test_a_proxy_does_not_get_the_token(settings, start, monkeypatch):
    proxy = start({}, locked=False)
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, proxy.url)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    start({1: ["a.fits"]})
    assert Session.list_local_sessions(settings)[0].images == ("a.fits",)
    Session.attach(settings_folder=settings).get_value("frontendVersion")
    assert proxy.requests == []


def test_the_token_is_not_logged(settings, start, caplog):
    caplog.set_level(logging.DEBUG)
    start({1: ["a.fits"], 2: stopped})
    start({}, version=3)
    Session.list_local_sessions(settings)
    Session.attach(1, settings)
    assert "Upgrade carta-python" in caplog.text
    assert TOKEN not in caplog.text


def test_version_check(settings, start):
    start({1: []}).version = "6.0.0"
    with pytest.raises(CartaUnsupportedVersion):
        Session.attach(settings_folder=settings)
    assert Session.attach(settings_folder=settings, version_mismatch_action="warn").carta_version == "6.0.0"


@pytest.mark.parametrize("options", [{"session_id": "x"}, {"session_id": -1}, {"settings_folder": 3}])
def test_invalid_parameters(options):
    with pytest.raises(CartaValidationFailed):
        Session.attach(**options)
