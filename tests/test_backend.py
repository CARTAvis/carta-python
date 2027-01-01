import os
import signal
import subprocess
import sys
import time

import pytest

from carta.backend import Backend
from carta.util import CartaValidationFailed
from carta import backend as backend_module

if sys.platform == "win32":
    # The backend runs in its own process group and is stopped with POSIX signals, which Windows does not have.
    pytest.skip("the local backend runs on macOS and Linux only", allow_module_level=True)


@pytest.fixture
def launch_home(tmp_path, mocker, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    mocker.patch("carta.backend.pathlib.Path.home", return_value=home)
    mocker.patch("carta.backend._MACOS_APP_EXECUTABLE", tmp_path / "system/Applications/CARTA.app/Contents/MacOS/CARTA")
    monkeypatch.setattr("carta.backend.sys.platform", "darwin")
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    return home


@pytest.fixture
def popen(mocker):
    process = mocker.Mock()
    process.stdout.readline.return_value = process.stderr.readline.return_value = b""
    process.poll.return_value = 0
    return mocker.patch("carta.backend.subprocess.Popen", return_value=process)


def make_executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize(
    "command",
    [
        "default",
        "absolute_symlink",
        "chained_symlink",
        "absolute_executable",
        "relative_symlink",
        "relative_executable",
    ],
)
def test_start_resolves_macos_executable(command, launch_home, popen, monkeypatch):
    executable = make_executable(launch_home / "Applications/CARTA Test.app/Contents/MacOS/CARTA")
    bin_dir = launch_home / "bin"
    bin_dir.mkdir()
    link = bin_dir / "carta"
    link.symlink_to(executable)
    chain = bin_dir / "carta-chain"
    chain.symlink_to("carta")
    monkeypatch.setenv("PATH", "bin")
    commands = {
        "default": "carta",
        "absolute_symlink": str(link),
        "chained_symlink": str(chain),
        "absolute_executable": str(executable),
        "relative_symlink": "bin/carta",
        "relative_executable": "Applications/CARTA Test.app/Contents/MacOS/CARTA",
    }
    backend = Backend(("--enable_scripting", "--verbosity", 5), executable_path=commands[command])

    assert backend.start() is False

    popen.assert_called_once_with(
        (str(executable), "--enable_scripting", "--verbosity", "5"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=launch_home,
        process_group=0,
    )


@pytest.mark.parametrize("path_kind", ["absolute", "relative", "empty", "unset"])
def test_start_resolves_macos_path_entries(path_kind, launch_home, popen, monkeypatch):
    executable = make_executable(launch_home / "CARTA.app/Contents/MacOS/CARTA")
    bin_dir = launch_home if path_kind == "empty" else launch_home / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "carta").symlink_to(executable)
    if path_kind == "unset":
        monkeypatch.delenv("PATH", raising=False)
        monkeypatch.setattr(os, "defpath", str(bin_dir))
    else:
        monkeypatch.setenv("PATH", {"absolute": str(bin_dir), "relative": "bin", "empty": ""}[path_kind])
    backend = Backend(())

    assert backend.start() is False

    assert popen.call_args.args[0] == (str(executable),)
    assert popen.call_args.kwargs["cwd"] == launch_home


def test_start_keeps_macos_path_search_order(launch_home, popen, monkeypatch):
    first = make_executable(launch_home / "first/carta")
    make_executable(launch_home / "second/carta")
    monkeypatch.setenv("PATH", os.pathsep.join(("first", "second")))

    Backend(()).start()

    assert popen.call_args.args[0] == (str(first),)


def test_start_finds_macos_app(launch_home, popen):
    system_app = make_executable(backend_module._MACOS_APP_EXECUTABLE)

    assert Backend(("--enable_scripting",)).start() is False

    popen.assert_called_once_with(
        (str(system_app), "--enable_scripting"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=launch_home,
        process_group=0,
    )


def test_start_prefers_macos_app_to_path(launch_home, popen, monkeypatch):
    system_app = make_executable(backend_module._MACOS_APP_EXECUTABLE)
    make_executable(launch_home / "bin/carta")
    monkeypatch.setenv("PATH", "bin")

    Backend(()).start()

    assert popen.call_args.args[0] == (str(system_app),)


def test_start_ignores_shell_alias(launch_home, popen):
    custom_app = make_executable(launch_home / "CARTA-6.1.app/Contents/MacOS/CARTA")
    (launch_home / ".zshrc").write_text(f"alias carta='{custom_app}'\n")

    Backend(()).start()

    assert popen.call_args.args[0] == ("carta",)


@pytest.mark.parametrize("unusable_app", ["directory", "not_executable"])
def test_start_falls_back_to_path_for_unusable_macos_app(unusable_app, launch_home, popen, monkeypatch):
    app = backend_module._MACOS_APP_EXECUTABLE
    if unusable_app == "directory":
        app.mkdir(parents=True)
    else:
        make_executable(app).chmod(0o644)
    path_carta = make_executable(launch_home / "bin/carta")
    monkeypatch.setenv("PATH", "bin")

    Backend(()).start()

    assert popen.call_args.args[0] == (str(path_carta),)


def test_start_accepts_path_like_executable(launch_home, popen):
    executable = make_executable(launch_home / "Apps/CARTA.app/Contents/MacOS/CARTA")
    link = launch_home / "carta-link"
    link.symlink_to(executable)

    Backend((), executable_path=link).start()

    assert popen.call_args.args[0] == (str(executable),)


def test_start_adds_hint_when_default_is_missing(launch_home, popen, monkeypatch):
    monkeypatch.setenv("PATH", "")
    popen.side_effect = FileNotFoundError(2, "No such file or directory", "carta")
    applications = backend_module._MACOS_APP_EXECUTABLE.parents[3]

    with pytest.raises(FileNotFoundError) as error:
        Backend(()).start()

    assert error.value.filename == "carta"
    assert f"CARTA.app was not found in {applications}, and carta is not on PATH" in str(error.value)
    assert "pass executable_path" in str(error.value)
    assert popen.call_args.args[0] == ("carta",)


def test_start_does_not_add_hint_for_other_missing_files(launch_home, popen, monkeypatch):
    monkeypatch.setenv("PATH", "")
    popen.side_effect = FileNotFoundError(2, "No such file or directory", str(launch_home))

    with pytest.raises(FileNotFoundError) as error:
        Backend(()).start()

    assert error.value.filename == str(launch_home)
    assert "pass executable_path" not in str(error.value)


def test_start_does_not_add_missing_hint_when_executable_was_found(launch_home, popen):
    executable = make_executable(backend_module._MACOS_APP_EXECUTABLE)
    popen.side_effect = FileNotFoundError(2, "No such file or directory", str(executable))

    with pytest.raises(FileNotFoundError) as error:
        Backend(()).start()

    assert error.value.filename == str(executable)
    assert "pass executable_path" not in str(error.value)


@pytest.mark.parametrize("executable", ["custom-carta", "./missing-carta"])
def test_start_does_not_replace_custom_executable(executable, launch_home, popen, monkeypatch):
    make_executable(backend_module._MACOS_APP_EXECUTABLE)
    monkeypatch.setenv("PATH", "")
    popen.side_effect = FileNotFoundError(2, "No such file or directory", executable)

    with pytest.raises(FileNotFoundError) as error:
        Backend((), executable_path=executable).start()

    expected = str(launch_home / "missing-carta") if executable.startswith("./") else executable
    assert popen.call_args.args[0] == (expected,)
    assert error.value.filename == executable
    assert "pass executable_path" not in str(error.value)


@pytest.mark.parametrize(
    "platform,remote_host,expected",
    [
        ("linux", None, ("carta", "--enable_scripting")),
        ("darwin", "server", ("ssh", "-tt", "server", "carta", "--enable_scripting")),
        ("darwin", "server", ("ssh", "-tt", "server", "/remote/CARTA", "--enable_scripting")),
    ],
)
def test_start_preserves_other_launch_commands(
    platform, remote_host, expected, launch_home, popen, monkeypatch, mocker
):
    monkeypatch.setattr("carta.backend.sys.platform", platform)
    resolve = mocker.patch(
        "carta.backend._resolve_local_executable", side_effect=AssertionError("Local resolution is unexpected")
    )
    executable = expected[-2]
    backend = Backend(("--enable_scripting",), executable_path=executable, remote_host=remote_host)

    assert backend.start() is False

    resolve.assert_not_called()
    popen.assert_called_once_with(
        expected, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=launch_home, process_group=0
    )


@pytest.mark.parametrize("platform,remote_host", [("linux", None), ("darwin", "server")])
def test_start_does_not_add_macos_hint_elsewhere(platform, remote_host, launch_home, popen, monkeypatch):
    monkeypatch.setattr("carta.backend.sys.platform", platform)
    popen.side_effect = FileNotFoundError(2, "No such file or directory", "carta")

    with pytest.raises(FileNotFoundError) as error:
        Backend((), remote_host=remote_host).start()

    assert "pass executable_path" not in str(error.value)


def test_start_logs_resolved_executable(launch_home, popen, caplog):
    executable = make_executable(launch_home / "bin/carta")

    with caplog.at_level("DEBUG", logger="carta_scripting"):
        Backend((), executable_path=str(executable)).start()

    assert f"Starting CARTA backend with executable: {executable}" in caplog.text


def test_start_logs_remote_executable(launch_home, popen, caplog):
    with caplog.at_level("DEBUG", logger="carta_scripting"):
        Backend((), executable_path="/remote/carta", remote_host="server").start()

    assert "Starting CARTA backend on server with executable: /remote/carta" in caplog.text


FAKE_BACKEND = """
import os
import sys
import time

out = sys.stdout.buffer
mode = sys.argv[1]
if mode == "invalid_utf8":
    out.write(b"[error] \\xff\\xfe bad bytes\\n")
if mode in ("flood", "session", "invalid_utf8"):
    out.write(b"[info] CARTA is accessible at http://localhost:3002/?token=abc\\n")
    out.flush()
if mode == "flood":
    # Wait until the test says that start() has returned
    while not os.path.exists(sys.argv[3]):
        time.sleep(0.01)
    for i in range(int(sys.argv[2])):
        out.write(b"[info] " + b"x" * 100 + b"\\n")
    out.write(b"done\\n")
    sys.exit(0)
if mode == "error_exit":
    out.write(b"[error] bad thing\\n")
    sys.exit(1)
if mode == "wrong_option":
    sys.stderr.write("error: unexpected argument '--x' found\\n")
    sys.exit(2)
if mode == "crlf":
    out.write(b"[info] CARTA is accessible at http://localhost:3002/?token=abc\\r\\n")
    out.flush()
if mode == "session":
    time.sleep(0.2)
    out.write(b"Session 7 [1.2.3.4] Connected.\\n")
    out.flush()
if mode == "ignore_sigint":
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    out.write(b"[info] CARTA is accessible at http://localhost:3002/?token=abc\\n")
    out.flush()
try:
    time.sleep(60)
except KeyboardInterrupt:
    pass
"""


@pytest.fixture
def fake_backend(tmp_path):
    script = tmp_path / "fake_backend.py"
    script.write_text(FAKE_BACKEND)
    backends = []

    def make(*args, **kwargs):
        backend = Backend((script, *args), executable_path=sys.executable, **kwargs)
        backends.append(backend)
        return backend

    yield make
    for backend in backends:
        if backend.proc is not None and backend.proc.poll() is None:
            # SIGKILL, because a process blocked on a full pipe may not exit on SIGINT
            os.killpg(backend.proc.pid, signal.SIGKILL)
            backend.proc.wait()
        if backend._reader is not None:
            backend._reader.join(timeout=5)


def test_start_keeps_reading_output(fake_backend, tmp_path):
    # About 300 KB, much more than a pipe buffer, written after start() returns
    started = tmp_path / "started"
    backend = fake_backend("flood", 3000, started)

    assert backend.start() is True
    assert backend.frontend_url == "http://localhost:3002/?token=abc"
    started.touch()

    # Without a reader, the process would block on the full pipe and never exit
    assert backend.proc.wait(timeout=10) == 0
    backend._reader.join(timeout=5)
    assert backend.output[-1] == "done\n"


def test_output_keeps_only_recent_lines(fake_backend, monkeypatch, tmp_path):
    monkeypatch.setattr(Backend, "MAX_OUTPUT_LINES", 100)
    started = tmp_path / "started"
    backend = fake_backend("flood", 3000, started)

    assert backend.start() is True
    started.touch()
    backend.proc.wait(timeout=10)
    backend._reader.join(timeout=5)

    assert len(backend.output) == 100
    assert backend.output[-1] == "done\n"


def test_start_reports_errors_when_backend_exits(fake_backend):
    backend = fake_backend("error_exit")

    assert backend.start() is False
    assert list(backend.errors) == ["[error] bad thing\n"]


def test_start_parses_session_id(fake_backend):
    backend = fake_backend("session", session_creation_timeout=5)

    assert backend.start() is True
    assert backend.last_session_id == "7"

    backend.stop()
    assert backend.proc.poll() is not None
    assert not backend._reader.is_alive()


def test_start_survives_invalid_utf8(fake_backend):
    backend = fake_backend("invalid_utf8")

    assert backend.start() is True
    assert backend.frontend_url == "http://localhost:3002/?token=abc"
    assert backend.errors[0].startswith("[error] �")


def test_start_returns_without_frontend_url_after_timeout(fake_backend):
    backend = fake_backend("silent", frontend_url_timeout=0.3)

    assert backend.start() is True
    assert backend.frontend_url is None
    assert backend.proc.poll() is None


def test_start_returns_false_when_backend_exits_after_printing_url(mocker, launch_home):
    backend = Backend(())
    lines = iter([b"[info] CARTA is accessible at http://localhost:3002/?token=abc\n"])
    process = mocker.Mock()

    def readline():
        # Let start() begin waiting before the URL arrives
        time.sleep(0.05)
        return next(lines, b"")

    process.stdout.readline.side_effect = readline
    process.stderr.readline.return_value = b""
    # The process has exited by the time the frontend URL is seen
    process.poll.side_effect = lambda: 1 if backend._frontend_url_event.is_set() else None
    mocker.patch("carta.backend.subprocess.Popen", return_value=process)

    assert backend.start() is False


def test_start_strips_carriage_return_from_frontend_url(fake_backend):
    # ssh -tt ends lines with CRLF
    backend = fake_backend("crlf")

    assert backend.start() is True
    assert backend.frontend_url == "http://localhost:3002/?token=abc"


def test_stop_closes_output_pipe(fake_backend):
    backend = fake_backend("session", session_creation_timeout=5)
    assert backend.start() is True

    backend.stop()

    assert backend.proc.stdout.closed


def test_reader_closes_output_pipe_when_backend_exits(fake_backend):
    backend = fake_backend("error_exit")

    assert backend.start() is False
    backend._reader.join(timeout=5)

    assert backend.proc.stdout.closed


def test_params_from_a_generator_are_all_used():
    backend = Backend(p for p in ["--debug_no_auth", "--port", 3010])
    assert backend.cmd[-3:] == ("--debug_no_auth", "--port", "3010")
    assert backend.debug_no_auth


def test_stop_escalates_when_backend_ignores_sigint(fake_backend):
    backend = fake_backend("ignore_sigint")
    assert backend.start() is True

    started = time.monotonic()
    backend.stop(timeout=0.2)

    assert time.monotonic() - started < 5
    assert backend.proc.returncode == -signal.SIGTERM
    assert not backend._reader.is_alive()


def running_backend(mocker, wait_results):
    """Return a backend with a fake running process whose wait() gives the results in turn."""
    backend = Backend(())
    backend.proc = mocker.Mock(pid=1234)
    backend.proc.poll.return_value = None
    backend.proc.wait.side_effect = wait_results
    return backend


def timeout_expired():
    return subprocess.TimeoutExpired("carta", 1)


@pytest.mark.parametrize(
    "wait_results,signals",
    [
        ([0], [signal.SIGINT]),
        ([timeout_expired(), -15], [signal.SIGINT, signal.SIGTERM]),
        ([timeout_expired(), timeout_expired(), -9], [signal.SIGINT, signal.SIGTERM, signal.SIGKILL]),
    ],
)
def test_stop_sends_signals_in_order(mocker, wait_results, signals):
    killpg = mocker.patch("carta.backend.os.killpg")
    backend = running_backend(mocker, wait_results)
    proc = backend.proc

    backend.stop(timeout=3)

    assert killpg.call_args_list == [mocker.call(1234, sig) for sig in signals]
    expected_waits = [3, backend_module._STOP_SIGNAL_WAIT, backend_module._STOP_SIGNAL_WAIT][: len(signals)]
    assert proc.wait.call_args_list == [mocker.call(timeout=t) for t in expected_waits]
    assert backend.proc is proc


def test_stop_uses_finite_default_timeout(mocker):
    mocker.patch("carta.backend.os.killpg")
    backend = running_backend(mocker, [0])

    backend.stop()

    backend.proc.wait.assert_called_once_with(timeout=10)


def test_stop_warns_when_backend_survives_sigkill(mocker, caplog):
    killpg = mocker.patch("carta.backend.os.killpg")
    backend = running_backend(mocker, [timeout_expired()] * 3)

    with caplog.at_level("WARNING", logger="carta_scripting"):
        backend.stop(timeout=0)

    assert killpg.call_count == 3
    assert "Could not stop CARTA backend process 1234" in caplog.text


def test_stop_returns_at_once_when_backend_has_exited(mocker):
    killpg = mocker.patch("carta.backend.os.killpg")
    backend = running_backend(mocker, [])
    backend.proc.poll.return_value = 0

    backend.stop()

    killpg.assert_not_called()
    backend.proc.wait.assert_not_called()


def test_stop_without_process_does_nothing(mocker):
    killpg = mocker.patch("carta.backend.os.killpg")

    Backend(()).stop()

    killpg.assert_not_called()


def test_stop_stops_when_process_group_is_gone(mocker):
    killpg = mocker.patch("carta.backend.os.killpg", side_effect=ProcessLookupError)
    backend = running_backend(mocker, [])

    backend.stop()

    killpg.assert_called_once_with(1234, signal.SIGINT)
    backend.proc.wait.assert_not_called()


def test_stop_stops_when_process_exited_before_a_later_signal(mocker):
    # On macOS, killpg raises PermissionError for a process which has exited but has not been reaped.
    killpg = mocker.patch("carta.backend.os.killpg", side_effect=[None, PermissionError])
    backend = running_backend(mocker, [timeout_expired()])
    backend.proc.poll.side_effect = [None, 0]

    backend.stop()

    assert killpg.call_args_list == [mocker.call(1234, signal.SIGINT), mocker.call(1234, signal.SIGTERM)]
    backend.proc.wait.assert_called_once()


def test_stop_raises_permission_error_for_running_process(mocker):
    mocker.patch("carta.backend.os.killpg", side_effect=PermissionError)
    backend = running_backend(mocker, [])

    with pytest.raises(PermissionError):
        backend.stop()


@pytest.mark.parametrize("timeout", [-1, float("inf"), "10"])
def test_stop_refuses_invalid_timeout(mocker, timeout):
    killpg = mocker.patch("carta.backend.os.killpg")
    backend = running_backend(mocker, [0])

    with pytest.raises(CartaValidationFailed):
        backend.stop(timeout=timeout)

    killpg.assert_not_called()


def test_a_backend_which_refuses_its_options_says_why(fake_backend):
    backend = fake_backend("wrong_option")
    assert backend.start() is False
    assert list(backend.errors) == ["error: unexpected argument '--x' found\n"]


def test_debug_no_auth_with_dashes():
    assert Backend(["--debug-no-auth"]).debug_no_auth
    assert not Backend(["--debug-no-authority"]).debug_no_auth
