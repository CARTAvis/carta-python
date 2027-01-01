"""This module provides a backend object which corresponds to a CARTA backend process. It is used by the wrapper to manage a local or remote backend process directly when creating a headless browser session."""

from __future__ import annotations


import time
import re
import os
import subprocess
import pathlib
import signal
import shutil
import sys
import threading
from collections import deque
from collections.abc import Iterable

from .token import BackendToken
from .util import logger
from .validation import InstanceOf, Number, Parameter, String, Union, validate


class _BackendParams(Parameter):
    """Validate additional backend command-line parameters."""

    def validate(self, value, parent):
        """Accept any iterable except a single string, which would be split into characters."""
        if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
            raise TypeError(f"{value!r} was provided, but {self.description} was expected.")

    @property
    def description(self):
        """Describe the accepted backend parameters."""
        return "an iterable of command-line parameters (not a single string)"


_EXECUTABLE_PATH = Union(String(), InstanceOf(os.PathLike))


_MACOS_APP_EXECUTABLE = pathlib.Path("/Applications/CARTA.app/Contents/MacOS/CARTA")


def _is_executable_file(path):
    """Check whether a path is an existing file with execute permission."""
    return path.is_file() and os.access(path, os.X_OK)


def _resolve_local_executable(executable_path, cwd):
    """Return the local macOS executable path with symlinks resolved.

    The default ``"carta"`` uses the CARTA desktop app in /Applications if it
    is installed, and otherwise ``carta`` on PATH.
    """
    if executable_path == "carta" and _is_executable_file(_MACOS_APP_EXECUTABLE):
        return str(_MACOS_APP_EXECUTABLE.resolve())

    if os.path.dirname(executable_path):
        return str((cwd / executable_path).resolve())

    search_path = os.pathsep.join(str(cwd / directory) for directory in os.get_exec_path())
    executable = shutil.which(executable_path, path=search_path)
    if executable is None:
        return executable_path
    return str(pathlib.Path(executable).resolve())


# The POSIX-only calls (process groups and signals) are kept in the two
# functions below, so that another platform can add its own versions.

_STOP_SIGNAL_WAIT = 2
"""How long Backend.stop waits after SIGTERM, and again after SIGKILL, in seconds."""


def _start_process(cmd, cwd):
    """Start the backend in a new process group, so that it can be stopped together with its child processes."""
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, process_group=0)


def _stop_process(proc, timeout):
    """Stop a running backend process and its process group.

    Send SIGINT and wait up to *timeout* seconds. If the process is still running, send SIGTERM and then SIGKILL, and wait a short time after each.
    """
    for sig, wait in (
        (signal.SIGINT, timeout),
        (signal.SIGTERM, _STOP_SIGNAL_WAIT),
        (signal.SIGKILL, _STOP_SIGNAL_WAIT),
    ):
        try:
            # The process group ID is the process ID, because the process started a new group.
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            logger.debug("Could not shut down backend because it was no longer running.")
            proc.poll()
            return
        except PermissionError:
            # On macOS, killpg fails with EPERM when the process has exited but has not been reaped yet.
            if proc.poll() is None:
                raise
            return
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            logger.warning(f"CARTA backend did not exit within {wait} seconds after {sig.name}.")
    logger.warning(f"Could not stop CARTA backend process {proc.pid}.")


class Backend:
    """Helper class for managing a CARTA backend process.

    You should not need to instantiate this directly; it is created by :obj:`carta.session.Session.start_and_interact`, :obj:`carta.session.Session.start_and_create` and :obj:`carta.browser.Browser.new_session_with_backend`.

    Parameters
    ----------
    params : iterable
        Parameters to pass to the CARTA backend process. Example: ``["--verbosity", 5, "--port", 3010]``
    executable_path : string
        The path to the backend executable. Default: ``"carta"``. For local
        macOS launches, the default uses the CARTA desktop app at
        /Applications/CARTA.app/Contents/MacOS/CARTA if it is installed, and
        otherwise ``carta`` on PATH. Shell aliases are not used; pass the
        path of any other CARTA installation explicitly, including the full
        path of ``carta`` on PATH to use it instead of the app. Executable
        symlinks are resolved before starting the process so an Electron app
        can locate its bundled helpers.
    remote_host : string
        If this is set, an attempt will be made to start the backend over ``ssh`` on this host.
    token : :obj:`carta.token.BackendToken`
        If this is set, this will be used as the security token and no attempt will be made to parse the token from the backend output.
    frontend_url_timeout : integer
        How long to keep checking the output for the frontend URL. Default: 10 seconds.
    session_creation_timeout : integer
        How long to keep checking the output for a default session ID. If this is set to zero (which is the default), no attempt is made to parse a session ID from the output. The calling function should set this to a non-zero value if parsing the session ID is required.

    Attributes
    ----------
    proc : :obj:`subprocess.Popen`
        The backend subprocess object. Set by the :obj:`carta.backend.Backend.start` method.
    frontend_url : string
        The URL of the running frontend, parsed from the output of the backend process. Set by the :obj:`carta.backend.Backend.start` method.
    token : :obj:`carta.token.BackendToken`
        The security token of the running backend, either parsed from the output of the backend process and set by the :obj:`carta.backend.Backend.start` method, or overridden with a parameter.
    debug_no_auth : boolean
        If this is set, the backend will accept HTTP connections with no authentication token. This is provided for debugging purposes only and should not be used under normal circumstances. This value is automatically detected from the provided backend parameters.
    output : :obj:`collections.deque` of strings
        The most recent output of the backend process, split into lines, terminated by newline characters. At most :obj:`carta.backend.Backend.MAX_OUTPUT_LINES` lines are kept. The output is read in a background thread for as long as the process runs, so that the process never blocks on a full pipe. While the process is running, take a copy with ``list(backend.output)`` before looping over the lines, because a ``for`` loop over the deque fails if a line is added during the loop.
    errors : :obj:`collections.deque` of strings
        The most recent errors of the backend process, from its log and its standard error stream, split into lines, terminated by newline characters. At most :obj:`carta.backend.Backend.MAX_ERROR_LINES` lines are kept. As with ``output``, take a copy before looping over the lines while the process is running.
    last_session_id : string
        The ID of the last session connected to this backend process, parsed from the process output. This is likely to be the default session automatically created in the user's browser on startup, if this functionality was not suppressed with the ``--no_browser`` flag. This value is used by the :obj:`carta.session.Session.start_and_interact` method, which connects to this default session. It is not used by the session creation methods which use a wrapper-controlled headless browser, as those parse the session ID from the browser session.
    frontend_url_timeout : integer
        How long to keep checking the output for the frontend URL.
    session_creation_timeout : integer
        How long to keep checking the output for a default session ID. If this is set to zero, no attempt is made to parse a session ID from the output.
    cmd : tuple of strings
        The command which starts the backend process, with ``ssh`` first if the backend runs on a remote host.

    Returns
    -------
    :obj:`carta.backend.Backend`
        A backend object with a process which has not been started.

    """

    FRONTEND_URL = re.compile(r"CARTA is accessible at (http://\S+)")
    SESSION_ID = re.compile(r"Session (\d+) \[[\d.]+\] Connected.")
    MAX_OUTPUT_LINES = 10000
    """The number of recent output lines kept in :obj:`carta.backend.Backend.output`."""
    MAX_ERROR_LINES = 1000
    """The number of recent error lines kept in :obj:`carta.backend.Backend.errors`."""

    def __init__(
        self,
        params: Iterable[object],
        executable_path: str | os.PathLike[str] = "carta",
        remote_host: str | None = None,
        token: BackendToken | None = None,
        frontend_url_timeout: float = 10,
        session_creation_timeout: float = 0,
    ) -> None:
        self.proc = None
        self.frontend_url = None
        self.token = token
        # A generator would be used up by the check below.
        params = tuple(params)
        # CARTA reads an option with either kind of dash.
        self.debug_no_auth = any(str(param).replace("-", "_") == "__debug_no_auth" for param in params)
        self.output = deque(maxlen=self.MAX_OUTPUT_LINES)
        self.errors = deque(maxlen=self.MAX_ERROR_LINES)
        self.last_session_id = None
        self._reader = None
        self._error_reader = None
        self._found_frontend_url = None
        self._found_session_id = None
        self._frontend_url_event = threading.Event()
        self._session_id_event = threading.Event()
        self.frontend_url_timeout = frontend_url_timeout
        self.session_creation_timeout = session_creation_timeout
        self._remote_host = remote_host

        ssh_cmd = ("ssh", "-tt", remote_host) if remote_host is not None else tuple()
        self._executable_index = len(ssh_cmd)
        self.cmd = tuple(str(p) for p in (*ssh_cmd, executable_path, *params))

    def _read_output(self, stream):
        """Read the process output until the process closes it.

        This runs in a background thread. Reading must not stop while the process is running, because the process blocks when the pipe is full.
        """
        try:
            for raw_line in iter(stream.readline, b""):
                line = raw_line.decode(errors="replace")

                self.output.append(line)
                if "[error]" in line or "[critical]" in line:
                    self.errors.append(line)

                if not self._frontend_url_event.is_set():
                    m = self.FRONTEND_URL.search(line)
                    if m:
                        self._found_frontend_url = m.group(1)
                        self._frontend_url_event.set()

                if not self._session_id_event.is_set():
                    m = self.SESSION_ID.search(line)
                    if m:
                        self._found_session_id = m.group(1)
                        self._session_id_event.set()
        finally:
            stream.close()

    def _read_errors(self, stream):
        """Read the error output of the process in a thread of its own. A backend which refuses its options says why only there."""
        try:
            for raw_line in iter(stream.readline, b""):
                line = raw_line.decode(errors="replace")
                self.output.append(line)
                self.errors.append(line)
        finally:
            stream.close()

    def _wait_for(self, event, timeout):
        """Wait until an event is set, the timeout passes or the process exits.

        Returns
        -------
        boolean
            False if the process exited, otherwise True.
        """
        deadline = time.monotonic() + timeout
        done = False
        while True:
            # Check after the event too, in case the process printed the line and then exited.
            if self.proc.poll() is not None:
                # Let the reader collect the last output, so that errors are complete.
                self._reader.join(timeout=1)
                self._error_reader.join(timeout=1)
                return False
            if done:
                return True
            remaining = deadline - time.monotonic()
            done = event.wait(timeout=max(0, min(0.1, remaining))) or remaining <= 0

    def start(self) -> bool:
        """Start the backend process.

        This method creates the subprocess object and parses the backend host and the frontend URL from the process output.

        Returns
        -------
        boolean
            ``False`` if the process exited before it printed the frontend URL, or the session ID when one is waited for, and otherwise ``True``.
        """
        # TODO currently we log everything to stdout, but maybe we shouldn't
        cwd = pathlib.Path.home()
        cmd = self.cmd
        if sys.platform == "darwin" and self._remote_host is None:
            cmd = (_resolve_local_executable(cmd[0], cwd), *cmd[1:])
        executable = cmd[self._executable_index]
        if self._remote_host is None:
            logger.debug(f"Starting CARTA backend with executable: {executable}")
        else:
            logger.debug(f"Starting CARTA backend on {self._remote_host} with executable: {executable}")
        try:
            self.proc = _start_process(cmd, cwd)
        except FileNotFoundError as error:
            # cmd[0] is still "carta" only if neither the app nor PATH had it.
            missing_default = cmd[0] == "carta" and error.filename == "carta"
            if sys.platform == "darwin" and self._remote_host is None and missing_default:
                app = _MACOS_APP_EXECUTABLE.parents[2]
                raise FileNotFoundError(
                    error.errno,
                    f"{error.strerror}. {app.name} was not found in {app.parent}, and carta is not on PATH; "
                    "pass executable_path with the path to the CARTA executable",
                    error.filename,
                ) from error
            raise
        self._reader = threading.Thread(
            target=self._read_output, args=(self.proc.stdout,), name="carta-backend-output", daemon=True
        )
        self._reader.start()
        self._error_reader = threading.Thread(
            target=self._read_errors, args=(self.proc.stderr,), name="carta-backend-errors", daemon=True
        )
        self._error_reader.start()

        if not self._wait_for(self._frontend_url_event, self.frontend_url_timeout):
            return False
        self.frontend_url = self._found_frontend_url

        if self.frontend_url is not None and self.token is None and not self.debug_no_auth:
            _, self.token = BackendToken.split_token_from_url(self.frontend_url)

        # Only try to parse the session ID if it has been requested
        if self.session_creation_timeout > 0:
            if not self._wait_for(self._session_id_event, self.session_creation_timeout):
                return False
            self.last_session_id = self._found_session_id

        return True

    @validate(Number(min=0))
    def stop(self, timeout: float = 10) -> None:
        """Stop the backend process.

        This method sends ``SIGINT`` to the process group of the backend and waits up to *timeout* seconds for the process to exit. If it is still running, the method sends ``SIGTERM`` and waits up to 2 seconds, and then sends ``SIGKILL`` and waits up to 2 more seconds. With the default timeout the method waits at most 14 seconds for the process, and up to 1 more second for the thread which reads the output. If the process still runs after that, a warning is logged.

        The method sends no signals if the process was not started or has already exited. :obj:`carta.backend.Backend.proc` is kept, so the exit code of the process can still be read.

        If the backend runs on a remote host, the signals are sent to the local ``ssh`` process, which closes the connection to the remote backend.

        Parameters
        ----------
        timeout : {0}
            How long to wait for the process to exit after ``SIGINT``, in seconds. Default: 10 seconds.
        """
        if self.proc is None:
            return
        if self.proc.poll() is None:
            _stop_process(self.proc, timeout)
        if self._reader is not None:
            self._reader.join(timeout=1)
        if self._error_reader is not None:
            self._error_reader.join(timeout=1)


def _stop_after_error(backend):
    """Stop a backend after a startup error without hiding that error."""
    try:
        backend.stop()
    except Exception:
        logger.exception("Failed to stop CARTA backend after session creation failed.")
