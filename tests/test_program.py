"""Tests of finding the CARTA which the MCP server starts, with small scripts in place of CARTA."""

import pathlib
import plistlib
import subprocess
import sys
import time

import pytest

from carta import _program
from carta.util import CartaBadSession, CartaValidationFailed

NEW = "carta-engine 7.0.0 (abc)"
OLD = "6.0.1"

needs_scripts = pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot start a shell script")


@pytest.fixture
def make(tmp_path):
    """A function which makes a program that notes its start and gives a version."""

    def make(path, version):
        path = tmp_path / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho "$0 $@" >> "{tmp_path}/started"\necho "{version}"\n')
        path.chmod(0o755)
        return path

    return make


@pytest.fixture
def places(monkeypatch):
    found = []
    monkeypatch.setattr(_program, "_places", lambda: ((path, "6.0.1") for path in found))
    return found


def app(make, name, server, version, number="7.0.0"):
    path = make(f"{name}.app/Contents/Resources/{server}", version).parents
    folder = next(p for p in path if p.suffix == ".app")
    (folder / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": number}))
    return folder


@needs_scripts
def test_an_old_app_is_not_started(make, places, tmp_path):
    old = app(make, "CARTA", "app/carta-backend/bin/carta_backend", OLD, OLD)
    new = app(make, "CARTA_7", _program._SERVER_IN_APP, NEW)
    places.append(old)
    with pytest.raises(CartaBadSession, match=r"Only an older CARTA was found: .*CARTA.app \(version 6.0.1\).*--carta"):
        _program.find()
    assert not (tmp_path / "started").exists()

    places.append(new)
    found = _program.find()
    assert found.path == new and found.is_app
    assert found.server == new / "Contents" / "Resources" / _program._SERVER_IN_APP
    # The program inside of the app stands for it.
    assert _program.find(str(new / "Contents" / "MacOS" / "CARTA_7")) == found


@needs_scripts
def test_servers(make, places):
    places += [make("old/carta_backend", OLD), make("new/carta_backend", NEW)]
    found = _program.find()
    assert (found.path, found.server, found.is_app) == (places[1], places[1], False)
    with pytest.raises(CartaBadSession, match="Only an older CARTA"):
        _program.find(str(places[0]))


@needs_scripts
def test_an_app_beside_its_resources(make, places, tmp_path):
    """The app on Windows, and a folder of the app on Linux"""
    program = make("app/CARTA", "a window")
    (tmp_path / "app" / "resources").mkdir()
    with pytest.raises(CartaBadSession, match="version unknown"):
        _program.find(str(program))
    # The list of installed programs of Windows has the version.
    places.append(program)
    with pytest.raises(CartaBadSession, match="version 6.0.1"):
        _program.find()
    assert not (tmp_path / "started").exists()
    server = make(pathlib.Path("app/resources") / _program._SERVER_IN_APP, NEW)
    assert _program.find(str(program)) == _program.Program(program, True, server, tmp_path / "app/resources/frontend")


@needs_scripts
def test_an_appimage_has_no_server_for_the_background(make):
    image = make("CARTA.AppImage", f"{NEW}\nsome message")
    assert _program.find(str(image)).is_app
    with pytest.raises(CartaBadSession, match="cannot run in the background"):
        _program.find(str(image), needs_server=True)


def test_nothing_is_found(places, tmp_path):
    with pytest.raises(CartaBadSession, match="No CARTA was found .* PATH"):
        _program.find()
    with pytest.raises(CartaBadSession, match="There is no CARTA at"):
        _program.find(str(tmp_path / "nothing"))


@pytest.mark.skipif(sys.platform == "win32", reason="Linux has these files")
def test_the_applications_menu_of_linux(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    (tmp_path / "applications").mkdir()
    entry = tmp_path / "applications" / "carta-rust-beta.desktop"
    # As desktop-entry.js of the app writes it
    entry.write_text('[Desktop Entry]\nName=CARTA\nExec="/home/me/my \\\\$apps/CARTA.AppImage" %F\nIcon=carta\n')
    (tmp_path / "applications" / "carta-broken.desktop").write_text("[Desktop Entry]\n")
    assert pathlib.Path("/home/me/my $apps/CARTA.AppImage") in list(_program._in_menus_of_linux())


@pytest.mark.parametrize("folder", ["relative", "/nothing/there"])
def test_a_wrong_folder(folder):
    with pytest.raises(CartaValidationFailed, match="full path of a folder"):
        _program.check_folder(folder)


def test_a_folder(tmp_path):
    assert _program.check_folder(None) is None
    assert _program.check_folder(str(tmp_path)) == str(tmp_path)


def test_a_server_ends_by_its_input():
    process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    started = _program.Started(in_background=True, process=process)
    started.close_background()
    started.close_background()
    assert process.returncode == 0


@needs_scripts
def test_a_server_which_does_not_start_shows_no_token(tmp_path):
    pytest.importorskip("selenium")
    server = tmp_path / "carta_backend"
    server.write_text("#!/bin/sh\necho 'At http://127.0.0.1:3002/?token=secret-1 there is a problem' >&2\nexit 1\n")
    server.chmod(0o755)
    with pytest.raises(CartaBadSession, match="did not start. At .*token=<redacted> there is a problem"):
        _program.start_background(_program.Program(server, False, server), str(tmp_path), None, lambda: None)


@pytest.fixture
def on_windows(monkeypatch):
    monkeypatch.setattr(_program.sys, "platform", "win32")
    for name, value in (
        ("DETACHED_PROCESS", 8),
        ("CREATE_NEW_PROCESS_GROUP", 512),
        ("CREATE_BREAKAWAY_FROM_JOB", 1 << 24),
    ):
        monkeypatch.setattr(subprocess, name, value, raising=False)


@pytest.mark.parametrize("can_leave", [True, False])
@pytest.mark.parametrize("limits, is_bound", [(b"8192\r\n", True), (b"10240", True), (b"4096", False), (b"0", False)])
def test_the_job_of_windows(on_windows, monkeypatch, mocker, can_leave, limits, is_bound):
    """Whether the start gives an error does not say it: the Python of a virtual environment has a job of its own."""
    monkeypatch.setattr(sys, "_base_executable", "base-python", raising=False)
    popen = mocker.patch.object(
        subprocess, "Popen", side_effect=["process"] if can_leave else [PermissionError, "process"]
    )
    ask = mocker.patch.object(subprocess, "run", return_value=mocker.Mock(stdout=limits))
    assert _program._start_detached(["carta"]) == ("process", is_bound)
    flags = [c.kwargs["creationflags"] for c in popen.call_args_list]
    assert flags == ([520 | 1 << 24] if can_leave else [520 | 1 << 24, 520])
    # The question is asked in a process like that of CARTA.
    assert ask.call_args.kwargs["creationflags"] == flags[-1] and ask.call_args.args[0][0] == "base-python"


@pytest.mark.parametrize("answer", [OSError(), subprocess.TimeoutExpired("python", 1), b"", b"no number"])
def test_carta_starts_although_the_job_is_not_known(on_windows, mocker, answer):
    mocker.patch.object(subprocess, "Popen", return_value="process")
    result = {"side_effect": answer} if isinstance(answer, Exception) else {"return_value": mocker.Mock(stdout=answer)}
    mocker.patch.object(subprocess, "run", **result)
    assert _program._start_detached(["carta"]) == ("process", True)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has jobs")
def test_the_question_about_the_job():
    done = subprocess.run([sys.executable, "-I", "-c", _program._ASK_JOB], capture_output=True, check=True)
    assert int(done.stdout) >= 0


@pytest.fixture
def app_of_windows(monkeypatch, mocker):
    """A function which starts an app that ends with an exit code, and gives a function for its windows."""
    monkeypatch.setattr(_program.sys, "platform", "linux")
    monkeypatch.setattr(_program, "_bound_apps", [])
    windows = []
    monkeypatch.setattr(_program.local, "_windows", lambda folder: (list(windows), []))

    def start(code, is_bound=True, ends=True):
        windows.clear()
        process = mocker.Mock(returncode=code, poll=lambda: code if ends else None)

        def start_detached(command):
            if code == 0:
                windows.append(_program.local._Window(_program.local._Server("http://127.0.0.1:1/", None, 1), 5, None))
            return process, is_bound

        monkeypatch.setattr(_program, "_start_detached", start_detached)
        app = _program.Program(pathlib.Path("CARTA"), True, None)
        return _program.start_window(app, None, None, lambda: None)

    return start


def test_an_app_which_ends_at_once(app_of_windows, monkeypatch):
    began = time.monotonic()
    with pytest.raises(CartaBadSession, match=r"has ended \(exit code 3\)"):
        app_of_windows(3)
    assert time.monotonic() - began < 5


def test_an_app_which_ends_without_an_error_and_opens_no_window(monkeypatch, mocker):
    monkeypatch.setattr(_program, "HANDOVER_TIMEOUT", 0.5)
    looks = mocker.Mock(return_value=[])
    process = mocker.Mock(returncode=0, poll=lambda: 0)
    assert _program._wait(looks, lambda: None, process, can_hand_over=True) is None
    assert looks.call_count > 1
    # A window can come from the app that was open before.
    looks.side_effect = [[], [], ["window"]]
    assert _program._wait(looks, lambda: None, process, can_hand_over=True) == ["window"]


def test_whether_a_window_ends_with_the_program(app_of_windows):
    # The user had opened the app before, so the new process has ended.
    assert not app_of_windows(0)[0].ends_with_program
    assert not app_of_windows(0, is_bound=False, ends=False)[0].ends_with_program
    assert app_of_windows(0, ends=False)[0].ends_with_program
    # Another window in the app of the call before
    assert app_of_windows(0)[0].ends_with_program
    _program._bound_apps[-2].poll = lambda: 0
    assert not app_of_windows(0)[0].ends_with_program


@pytest.mark.parametrize("fails", [False, True])
def test_the_watch_of_the_browser(mocker, fails):
    """It ends at once after the browser, and does its work if the browser did not close."""
    watch = mocker.Mock()
    browser = mocker.Mock()
    started = _program.Started(in_background=True, browser=browser, watch=watch)
    if fails:
        browser.close.side_effect = OSError
        with pytest.raises(OSError):
            started.close_background()
    else:
        started.close_background()
    assert watch.kill.called is not fails
    assert watch.stdin.close.called and watch.wait.called
