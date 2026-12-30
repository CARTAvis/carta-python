"""This module finds and starts CARTA on this computer, for the MCP server."""

from __future__ import annotations

import os
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

if sys.platform == "win32":
    import winreg

from . import local
from .util import CartaBadSession, CartaValidationFailed

ENGINE = "carta-engine"
"""The first word of ``--version`` of the server which this version of carta-python needs. The server of CARTA 5 and 6 gives only a number."""
VERSION_TIMEOUT = 20
START_TIMEOUT = 60
HANDOVER_TIMEOUT = 15
"""How long to wait for a window after the app has ended without an error, as it does if it is open already and opens a window there."""
IS_WINDOWS = sys.platform == "win32"
_SERVER_IN_APP = pathlib.PurePath("carta-backend", "bin", "carta_backend.exe" if IS_WINDOWS else "carta_backend")

# It ends the browser when its stdin ends, so also when this process is killed.
_WATCH_BROWSER = """
import sys, urllib.request
sys.stdin.buffer.read()
for method, path in (("DELETE", "/session/" + sys.argv[2]), ("GET", "/shutdown")):
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            urllib.request.Request(sys.argv[1] + path, method=method), timeout=10).close()
    except OSError:
        pass
"""

# The limits of the job of a process: JOBOBJECT_EXTENDED_LIMIT_INFORMATION, which has LimitFlags at byte 16. 0 without a job.
_ASK_JOB = """
import ctypes
info = (ctypes.c_byte * 144)()
found = ctypes.windll.kernel32.QueryInformationJobObject(None, 9, info, 144, None)
print(int.from_bytes(bytes(info)[16:20], "little") if found else 0)
"""
_KILL_ON_JOB_CLOSE = 0x2000

_bound_apps: list[subprocess.Popen] = []
"""The apps which this process has started and which can end with the AI program. A later window can open in one of them."""


@dataclass(frozen=True)
class Program:
    """A CARTA which can be started: the desktop app, or a server.

    *server* is the server inside an app, or ``None`` if it cannot be started by itself.
    """

    path: pathlib.Path
    is_app: bool
    server: pathlib.Path | None
    frontend: pathlib.Path | None = None


def _version(path: pathlib.Path) -> str:
    """What a server or an AppImage answers to ``--version``."""
    try:
        done = subprocess.run(
            [path, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=VERSION_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    lines = [line.strip() for line in done.stdout.decode(errors="replace").strip().splitlines()]
    return next((line for line in lines if line.startswith(ENGINE)), lines[-1] if lines else "")


def _look_at(path: pathlib.Path) -> tuple[Program | None, str]:
    """The program at a path, or ``None`` and the version if it is not the right CARTA. An old app is never started."""
    path = path.expanduser()
    # The program inside of an app of macOS stands for the app.
    app = next((folder for folder in (path, *path.parents) if folder.suffix == ".app"), None)
    if app is not None:
        path, resources = app, app / "Contents" / "Resources"
    else:
        resources = path.parent / "resources"
    server = resources / _SERVER_IN_APP
    if server.is_file():
        version = _version(server)
        program = Program(path, True, server, resources / "frontend")
    elif app is not None:
        # CARTA 5 and 6 have the server in another place.
        try:
            version = str(plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"])
        except (OSError, ValueError, KeyError, TypeError):
            version = ""
        return None, version
    elif not path.is_file():
        return None, ""
    elif resources.is_dir():
        # An app without the server of CARTA 7. It could open a window if it is asked for its version.
        return None, "unknown"
    elif path.suffix == ".AppImage":
        version = _version(path)
        program = Program(path, True, None)
    else:
        version = _version(path)
        program = Program(path, False, path)
    return (program if version.startswith(ENGINE) else None), version


def _registered_on_windows() -> Iterator[tuple[pathlib.Path, str]]:
    """The apps in the list of installed programs, with their versions. The user can choose the folder in the installer."""
    if sys.platform == "win32":
        uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(root, uninstall, 0, winreg.KEY_READ | view) as key:
                        names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
                except OSError:
                    continue
                for name in names:
                    try:
                        with winreg.OpenKey(root, rf"{uninstall}\{name}", 0, winreg.KEY_READ | view) as key:
                            if not str(winreg.QueryValueEx(key, "DisplayName")[0]).startswith("CARTA"):
                                continue
                            icon = str(winreg.QueryValueEx(key, "DisplayIcon")[0])
                            try:
                                version = str(winreg.QueryValueEx(key, "DisplayVersion")[0])
                            except OSError:
                                version = ""
                    except OSError:
                        continue
                    # Such as "C:\Users\me\AppData\Local\Programs\CARTA\CARTA.exe,0"
                    yield pathlib.Path(re.sub(r",-?\d+$", "", icon).strip('"')), version


def _in_menus_of_linux() -> Iterator[pathlib.Path]:
    """The apps in the applications menu, where the app can put itself."""
    data = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share")
    for folder in (data, pathlib.Path("/usr/local/share"), pathlib.Path("/usr/share")):
        for entry in sorted((folder / "applications").glob("[cC][aA][rR][tT][aA]*.desktop")):
            try:
                lines = entry.read_text(encoding="utf-8").splitlines()
                command = next(line for line in lines if line.startswith("Exec=")).removeprefix("Exec=")
                # First the escapes of a value, and then those between quotation marks
                quoted = re.match(r'"((?:\\.|[^"\\])*)"', command.replace("\\\\", "\\"))
                yield pathlib.Path(re.sub(r"\\(.)", r"\1", quoted[1]) if quoted else command.split()[0])
            except (OSError, UnicodeDecodeError, StopIteration, IndexError):
                continue


def _places() -> Iterator[tuple[pathlib.Path, str]]:
    """Where CARTA can be: the installed apps first, and then the servers on PATH. With the version if the system knows it."""
    if sys.platform == "darwin":
        for folder in (pathlib.Path("/Applications"), pathlib.Path.home() / "Applications"):
            yield from ((path, "") for path in sorted(folder.glob("CARTA*.app")))
    elif sys.platform == "win32":
        yield from _registered_on_windows()
    else:
        yield from ((path, "") for path in _in_menus_of_linux())
    for name in ("carta_backend", "carta"):
        if found := shutil.which(name):
            yield pathlib.Path(found), ""


WHERE = {
    "darwin": "/Applications, the folder Applications of the user, and PATH",
    "win32": "the list of installed programs, and PATH",
}.get(sys.platform, "the applications menu, and PATH")


def find(setting: str | None = None, needs_server: bool = False) -> Program:
    """Find CARTA: the one of the setting, or else the first installed one which has the right server.

    Raises
    ------
    CartaBadSession
        If there is none. The message names the old ones which were found.
    """
    old = []
    is_hidden = False
    seen = set()
    for path, known in [(pathlib.Path(setting), "")] if setting else _places():
        if path in seen:
            continue
        seen.add(path)
        program, version = _look_at(path)
        if program is not None:
            if program.server is not None or not needs_server:
                return program
            is_hidden = True
        elif version:
            version = known or version if version == "unknown" else version
            old.append(f"{path} (version {version})")
        elif setting:
            raise CartaBadSession(f"There is no CARTA at {setting!r}, which --carta of `carta-python mcp` gives.")
    problem = "No CARTA was found which carta-python can start."
    if old:
        problem = f"Only an older CARTA was found: {', '.join(old)}. CARTA 5 and 6 have another server, which cannot be used here."
    elif is_hidden:
        problem = "An AppImage cannot run in the background. This needs a CARTA server."
    hint = "" if setting else f" The places are {WHERE}."
    raise CartaBadSession(
        f"{problem}{hint} The user can give another place in the settings of the AI program, with --carta and the path after mcp, "
        "or open CARTA."
    )


def _detached() -> dict[str, Any]:
    """The options for a process which stays when this one ends."""
    options: dict[str, Any] = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
    options["cwd"] = pathlib.Path.home()
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        options["creationflags"] = flags | subprocess.CREATE_BREAKAWAY_FROM_JOB
    else:
        options["start_new_session"] = True
    return options


def _ends_with_program(flags: int) -> bool:
    """Whether Windows ends a process with these creation flags together with the AI program. ``True`` if this is not known.

    An AI program can put what it starts into a job which ends with it. A process can ask only about its own job, so this starts
    a small one. It cannot be told from an error at the start: the Python of a virtual environment has another job inside of that
    one, and leaving only the inner job gives no error.
    """
    # Not the Python of the virtual environment, which would add its own job.
    python = getattr(sys, "_base_executable", None) or sys.executable
    try:
        done = subprocess.run(
            [python, "-I", "-c", _ASK_JOB],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=VERSION_TIMEOUT,
            creationflags=flags,
        )
        return bool(int(done.stdout) & _KILL_ON_JOB_CLOSE)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return True


def _start_detached(command: list[str]) -> tuple[subprocess.Popen, bool]:
    """Start a process which stays when this one ends. Returns it, and whether it can end with the AI program all the same."""
    options = _detached()
    try:
        process = subprocess.Popen(command, **options)
    except PermissionError:
        if sys.platform != "win32":
            raise
        # The AI program does not let its processes leave the job. That is its choice.
        options["creationflags"] &= ~subprocess.CREATE_BREAKAWAY_FROM_JOB
        process = subprocess.Popen(command, **options)
    return process, sys.platform == "win32" and _ends_with_program(options["creationflags"])


@dataclass
class Started:
    """A CARTA which this process has started.

    *ends_with_program* is set if a window of the user can close when the AI program ends.
    """

    in_background: bool
    servers: set[local._Server] = field(default_factory=set)
    process: subprocess.Popen | None = None
    browser: Any = None
    watch: subprocess.Popen | None = None
    ends_with_program: bool = False

    def stop_server(self) -> None:
        """End the server which this process started, if there is one."""
        process, self.process = self.process, None
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()
        else:
            process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)

    def close_background(self) -> None:
        """End the browser and the server."""
        browser, self.browser = self.browser, None
        watch, self.watch = self.watch, None
        try:
            if browser is not None:
                browser.close()
                if watch is not None:
                    # It has nothing left to end, and on Windows it would wait for the closed port.
                    watch.kill()
        finally:
            try:
                if watch is not None and watch.stdin is not None:
                    watch.stdin.close()
                    watch.wait(25)
            finally:
                self.stop_server()


def _wait(
    look: Callable[[], Any],
    check: Callable[[], None],
    process: subprocess.Popen | None = None,
    can_hand_over: bool = False,
) -> Any:
    """Look again and again until there is something, or the process has ended.

    *check* raises an exception if the call was cancelled. With *can_hand_over*, a process which has ended without an error can
    have passed its work to another one.
    """
    end = time.monotonic() + START_TIMEOUT
    has_ended = False
    while time.monotonic() < end:
        check()
        if found := look():
            return found
        if process is not None and not has_ended and process.poll() is not None:
            if process.returncode != 0 or not can_hand_over:
                return None
            has_ended = True
            end = min(end, time.monotonic() + HANDOVER_TIMEOUT)
        time.sleep(0.2)
    return None


def _server_options(program: Program, settings_folder: str | None, folder: str | None) -> list[str]:
    options = ["--enable-scripting"]
    if program.frontend is not None:
        options.append(f"--frontend-folder={program.frontend}")
    if settings_folder is not None:
        options.append(f"--settings-folder={settings_folder}")
    return [*options, folder or str(pathlib.Path.home())]


def start_window(
    program: Program,
    settings_folder: str | None,
    folder: str | None,
    check: Callable[[], None],
    app_options: tuple[str, ...] = (),
) -> tuple[Started, list[local._Window]]:
    """Open CARTA for the user, in the desktop app or in the browser of the user. It stays when this process ends.

    Returns what was started, and its windows. The app can bring back several windows of the last time.
    """
    before = {(window.server, window.session_id) for window in local._windows(settings_folder)[0]}
    started = Started(in_background=False)
    process = None
    if not program.is_app:
        # Without the timeouts, the server would stay for ever after the user has closed the page.
        options = _server_options(program, settings_folder, folder)
        command = [str(program.path), "--exit-timeout=60", "--initial-timeout=120", *options]
        process, is_bound = _start_detached(command)
        started.process = process
        started.ends_with_program = is_bound
    else:
        options = [*app_options, *([f"--settings-folder={settings_folder}"] if settings_folder is not None else [])]
        options += [folder] if folder else []
        if sys.platform == "darwin":
            # The app then belongs to the system. If it runs already, it opens another window.
            command = ["open", "-n", "-a", str(program.path), "--args", *options]
            done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
            if done.returncode != 0:
                raise CartaBadSession(f"CARTA could not be opened: {done.stderr.decode(errors='replace').strip()}")
        else:
            process, is_bound = _start_detached([str(program.path), *options])
            if is_bound:
                _bound_apps.append(process)

    def new_windows():
        windows = [w for w in local._windows(settings_folder)[0] if (w.server, w.session_id) not in before]
        if started.process is not None:
            windows = [window for window in windows if window.server.pid == started.process.pid]
        return windows

    try:
        windows = _wait(new_windows, check, process, can_hand_over=program.is_app)
    except BaseException:
        started.stop_server()
        raise
    if not windows:
        started.stop_server()
        if program.is_app and process is not None and process.poll() is not None:
            raise CartaBadSession(
                f"CARTA was started, but it has ended (exit code {process.returncode}) and no window has connected. "
                "Ask the user to open CARTA, and then call connect."
            )
        raise CartaBadSession(
            f"CARTA was started, but no window has connected in {START_TIMEOUT} seconds. Ask the user what CARTA shows. "
            "When its window is open, call connect."
            if program.is_app
            else "The server of CARTA was started, but no page has connected to it, so it was ended again."
        )
    if program.is_app:
        # The windows of the last time open one after the other.
        latest = time.monotonic()
        while time.monotonic() - latest < 2:
            time.sleep(0.2)
            if len(now := new_windows()) > len(windows):
                windows, latest = now, time.monotonic()
        # If it has ended, the windows belong to an app that was open before, of the user or of an earlier call.
        if process is not None:
            has_ended = process.poll() is not None
            started.ends_with_program = any(app.poll() is None for app in _bound_apps) if has_ended else is_bound
    started.servers = {window.server for window in windows}
    return started, windows


def start_background(
    program: Program, settings_folder: str | None, folder: str | None, check: Callable[[], None]
) -> tuple[Started, int]:
    """Start a server and a browser without a window, which end with this process. Returns them and the session ID."""
    from .browser import Chrome, _require_selenium

    _require_selenium()
    assert program.server is not None
    started = Started(in_background=True)
    try:
        with tempfile.TemporaryFile() as messages:
            started.process = process = subprocess.Popen(
                [
                    str(program.server),
                    "--no-browser",
                    "--end-with-stdin",
                    *_server_options(program, settings_folder, folder),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=messages,
                cwd=pathlib.Path.home(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

            def its_server():
                return [server for server in local._servers(settings_folder)[0] if server.pid == process.pid]

            servers = _wait(its_server, check, process)
            if not servers:
                messages.seek(0)
                text = messages.read()[-1000:].decode(errors="replace").strip()
                text = re.sub(r"token=[^&\s]+", "token=<redacted>", text)
                raise CartaBadSession(f"The server of CARTA did not start. {text}".strip())
        [server] = started.servers = set(servers)
        started.browser = browser = Chrome(window_size=(1400, 900))
        driver = browser.driver
        started.watch = subprocess.Popen(
            [sys.executable, "-c", _WATCH_BROWSER, driver.service.service_url, driver.session_id],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        check()
        browser._open(f"{server.url}?token={server.token}" if server.token else server.url)
        return started, browser._wait_for_session_id(30)
    except BaseException:
        started.close_background()
        raise


def check_folder(folder: str | None) -> str | None:
    """The full path of a folder of this computer."""
    if folder is None:
        return None
    path = pathlib.Path(folder).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise CartaValidationFailed(f"folder must be the full path of a folder on this computer, not {folder!r}.")
    return str(path)
