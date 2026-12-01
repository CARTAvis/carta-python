import os
import subprocess

import pytest

from carta.backend import Backend
from carta import backend as backend_module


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
    process.stdout.readline.return_value = b""
    process.poll.return_value = 0
    mocker.patch("carta.backend.os.set_blocking")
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
        cwd=launch_home,
        preexec_fn=os.setpgrp,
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
        cwd=launch_home,
        preexec_fn=os.setpgrp,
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
    popen.assert_called_once_with(expected, stdout=subprocess.PIPE, cwd=launch_home, preexec_fn=os.setpgrp)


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
