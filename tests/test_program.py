"""Tests of finding the CARTA which the MCP server starts, with small scripts in place of CARTA."""

import pathlib
import plistlib
import subprocess
import sys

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
