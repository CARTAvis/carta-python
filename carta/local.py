"""This module finds the CARTA windows which are open on this computer, for :obj:`carta.session.Session.attach` and :obj:`carta.session.Session.list_local_sessions`.

CARTA writes a file with its address and its access token to a folder which only the user can read, and holds a lock as long as it runs. The token is sent only to an address whose lock is held, because another program can use the address of a CARTA which has ended.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import socket
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Literal

import requests

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from .protocol import Protocol
from .token import BackendToken, _url_for_display
from .util import CartaBadSession, CartaRequestFailed, CartaScriptingException, CartaStoppedByUser, CartaTimeout, logger

_FORMAT_VERSION = 1
_SERVER_TIMEOUT = 5
# A page which draws a large catalog can take almost 3 seconds to answer. It is then listed as busy.
_PAGE_TIMEOUT = 2


@dataclass(frozen=True)
class LocalSession:
    """A CARTA window which is open on this computer.

    Attributes
    ----------
    session_id : integer
        The ID of the session, for :obj:`carta.session.Session.attach`. A page which is loaded again gets a new one.
    images : tuple of strings or None
        The file names of the open images, or ``None`` if the window did not give them.
    opened : :obj:`datetime.datetime`
        When the page was opened, or last loaded or connected again, in UTC.
    url : string
        The address of CARTA, without the access token.
    status : string
        ``"ready"``, ``"busy"`` if the window did not answer within 2 seconds, or ``"stopped"`` if the user has stopped scripts in it.
    """

    session_id: int
    images: tuple[str, ...] | None
    opened: datetime.datetime
    url: str
    status: Literal["ready", "busy", "stopped"]


@dataclass(frozen=True)
class _Server:
    """A CARTA server which runs on this computer."""

    url: str
    token: str = field(repr=False)
    pid: int = 0

    def protocol(self):
        """A new protocol object for this server. The caller closes it."""
        protocol = Protocol(self.url, BackendToken(self.token) if self.token else None, debug_no_auth=not self.token)
        # The server is on this computer, so a proxy must not get the token, and a .netrc file must not replace it.
        protocol._requests_session.trust_env = False
        return protocol


@dataclass(frozen=True)
class _Window:
    """A window which is connected to a server."""

    server: _Server
    session_id: int
    opened: datetime.datetime


def _is_locked(path):
    """Whether another process holds the lock of a file, or ``None`` if that cannot be found out."""
    try:
        fd = os.open(path, os.O_RDWR if sys.platform == "win32" else os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    try:
        if sys.platform == "win32":
            # Another script which looks at the same file holds its lock for a moment.
            for wait in (0.05, 0.05, None):
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except PermissionError:
                    if wait is None:
                        return True
                    time.sleep(wait)
                else:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    return False
        # A shared lock, so that two scripts which look at an old file do not take each other for CARTA.
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return None
    finally:
        os.close(fd)


def _is_of_this_computer(hostname, pid):
    if hostname == socket.gethostname():
        return True
    # The hostname of a Mac can change with the network while CARTA runs.
    if sys.platform != "darwin" or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _servers(settings_folder=None):
    """The servers which run on this computer, and notes about those which cannot be used."""
    settings = pathlib.Path("~/.carta-engine" if settings_folder is None else settings_folder).expanduser()
    if settings_folder is not None and not settings.is_dir():
        return [], [f"The settings folder {str(settings)!r} does not exist."]
    servers = []
    notes = []
    for path in sorted((settings / "run").glob("*.json")):
        # Check the lock before the file is read, because CARTA locks first and then writes the file.
        is_locked = _is_locked(path.with_suffix(".lock"))
        if is_locked is False:
            continue
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
            if content["version"] != _FORMAT_VERSION:
                notes.append("A CARTA which is open needs another version of carta-python. Upgrade carta-python.")
                continue
            if not _is_of_this_computer(content["hostname"], int(path.stem)):
                continue
            url, token = content["url"], content["token"]
            if urllib.parse.urlsplit(url).scheme not in ("http", "https") or not isinstance(token, str):
                raise ValueError
        except FileNotFoundError:
            # CARTA has ended since.
            continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # The exception is left out, because it can have a part of the file.
            notes.append(f"Could not read {str(path)!r}.")
            continue
        if is_locked is None:
            notes.append(f"Could not check whether the CARTA of {str(path)!r} still runs.")
            continue
        servers.append(_Server(url, token, int(path.stem)))
    return servers, notes


def _windows_of(server):
    """The windows which are connected to a server."""
    with requests.Session() as http:
        http.trust_env = False
        response = http.get(
            f"{server.url.rstrip('/')}/api/scripting/sessions",
            headers={"Authorization": f"Bearer {server.token}"} if server.token else {},
            timeout=_SERVER_TIMEOUT,
            allow_redirects=False,
        )
    if response.status_code != 200:
        raise ValueError
    return [
        _Window(server, int(item["sessionId"]), datetime.datetime.fromisoformat(item["connectedAt"]))
        for item in response.json()["sessions"]
    ]


def _windows(settings_folder=None):
    """The windows which are open on this computer, the newest first, and notes about what could not be used."""
    servers, notes = _servers(settings_folder)
    windows = []
    for server in servers:
        url = _url_for_display(server.url)
        try:
            found = _windows_of(server)
        except (requests.exceptions.RequestException, ValueError, KeyError, TypeError):
            notes.append(f"CARTA runs at {url}, but it did not answer as expected.")
            continue
        if not found:
            notes.append(f"CARTA runs at {url}, but no window is connected to it.")
        windows += found
    return sorted(windows, key=lambda window: window.opened, reverse=True), notes


def _look_at(window):
    """Ask a window for its images. Returns ``None`` if it has been closed."""
    images = None
    status: Any = "ready"
    protocol = window.server.protocol()
    try:
        summary = protocol.request_scripting_action(
            window.session_id, "scripting.getWindowSummary", response_expected=True, timeout=_PAGE_TIMEOUT
        )
        images = tuple(str(name) for name in summary["images"])
    except CartaTimeout:
        status = "busy"
    except CartaStoppedByUser:
        status = "stopped"
    except CartaRequestFailed as e:
        if e.status_code == 404:
            return None
        # The server refuses more requests to a window which is far behind.
        status = "busy"
    except (CartaScriptingException, KeyError, TypeError) as e:
        logger.debug(f"Could not read the images of session {window.session_id}: {e.__class__.__name__}")
    finally:
        protocol.close()
    return LocalSession(window.session_id, images, window.opened, _url_for_display(window.server.url) or "", status)


def _look_at_all(windows):
    """Ask all windows for their images at the same time, so that several busy ones do not add up."""
    if not windows:
        return []
    with ThreadPoolExecutor(max_workers=min(len(windows), 16)) as pool:
        return [session for session in pool.map(_look_at, windows) if session is not None]


def _list_sessions(settings_folder=None):
    """The windows which are open on this computer. See :obj:`carta.session.Session.list_local_sessions`."""
    windows, notes = _windows(settings_folder)
    for note in notes:
        logger.warning(note)
    return _look_at_all(windows)


def _describe(session):
    if session.images is not None:
        images = ", ".join(session.images) or "no images"
    elif session.status == "stopped":
        images = "the user has stopped scripts"
    else:
        images = "busy" if session.status == "busy" else "images not known"
    return f"- {session.session_id}: {images} (opened {session.opened.astimezone():%Y-%m-%d %H:%M:%S}, {session.url})"


def _with_choices(message, windows):
    return "\n".join([message, "", "The open windows, by session ID:", *map(_describe, _look_at_all(windows))])


def _find(session_id=None, settings_folder=None):
    """The window to which :obj:`carta.session.Session.attach` connects.

    Raises
    ------
    CartaBadSession
        If no window fits, or more than one.
    """
    windows, notes = _windows(settings_folder)
    if not windows:
        checks = [
            *notes,
            "CARTA must be open on this computer, in the desktop app or in a browser.",
            "CARTA must allow scripts. A server which is started from the command line needs `--enable-scripting`.",
            "If CARTA was started with `--settings-folder`, give the same folder as `settings_folder`.",
            "For a CARTA controller, log in with `carta-python auth login URL`, and use `Session.interact`.",
            "For a CARTA on another computer, use `Session.interact`.",
        ]
        raise CartaBadSession(
            "No open CARTA window was found on this computer.\n\nWhat to check:\n"
            + "\n".join(f"- {check}" for check in checks)
        )
    if session_id is None:
        if len(windows) > 1:
            raise CartaBadSession(
                _with_choices(
                    f"{len(windows)} CARTA windows are open. Choose one with `Session.attach(session_id)`.", windows
                )
            )
        return windows[0]
    chosen = [window for window in windows if window.session_id == session_id]
    if not chosen:
        raise CartaBadSession(
            _with_choices(
                f"No CARTA window with the session ID {session_id} is open on this computer. "
                "A page which is loaded again gets a new ID.",
                windows,
            )
        )
    if len(chosen) > 1:
        raise CartaBadSession(
            _with_choices(
                f"{len(chosen)} CARTA windows have the session ID {session_id}. "
                "Load one of the pages again, so that it gets a new ID.",
                windows,
            )
        )
    return chosen[0]
