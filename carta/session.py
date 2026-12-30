"""
This is the main module of the CARTA Python wrapper. It contains a session class which represents a CARTA frontend session.

The user can connect to a CARTA window which is open on the same computer with the :obj:`carta.session.Session.attach` classmethod, and to any other existing CARTA session with the :obj:`carta.session.Session.interact` classmethod.

Alternatively, the user can create a new session which runs in a headless browser controlled by the wrapper. The user can connect to an existing CARTA backend instance (using the :obj:`carta.session.Session.create` classmethod), or first start a new CARTA backend instance which is also controlled by the wrapper (using the :obj:`carta.session.Session.start_and_create` classmethod). The backend can be started either on the local host or on a remote host which the user can access with passwordless SSH.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import os
import posixpath
import sys
import warnings
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Literal, Self, overload

from .axes import ImageAxis, TimeSeriesStep, _axes, _time_of_mjd
from .image import Image
from .view import View
from .color_blending import ColorBlending
from .constants import (
    HipsProjection,
    Theme,
    PanelMode,
    GridMode,
    ComplexComponent,
    ImageType,
    Polarization,
    ColormapSet,
    VersionMismatchAction,
)
from . import _launch, local
from ._paths import server_path, split_server_path
from ._launch import _document_parameters
from .backend import Backend, _BackendParams, _EXECUTABLE_PATH
from .token import _ANY_TOKEN, _BACKEND_TOKEN, _url_for_display
from .units import _is_finite, _is_number
from .error_messages import (
    format_frontend_version_unavailable_error,
    format_session_validation_error,
    format_version_mismatch_error,
)
from .util import (
    Macro,
    json_value,
    none_if_null,
    split_action_path,
    CartaActionFailed,
    CartaBadResponse,
    CartaMissingResponse,
    CartaBadID,
    CartaBadIndex,
    CartaBadSession,
    CartaScriptingException,
    CartaTimeout,
    CartaValidationFailed,
    CartaUnsupportedVersion,
    cached,
    deprecated,
    logger,
    Point as Pt,
)
from .validation import (
    LocalPath,
    validate,
    String,
    Number,
    Color,
    Constant,
    Boolean,
    NoneOr,
    IterableOf,
    InstanceOf,
    MapOf,
    Union,
    OneOf,
    Parameter,
    PhysicalQuantity,
    Any as AnyParameter,
)
from .version import (
    action_failure_compatibility_suggestions,
    latest_compatibility,
    version_mismatch_details,
)

from .wcs_overlay import SessionWCSOverlay
from .alerts import Alert
from .lines import LineList, _search
from .catalog import CENTER, RADIUS, VizierTable, _place, _search_vizier_tables
from .profiles import (
    CONTINUA,
    FIT_FUNCTIONS,
    SMOOTHING_METHODS,
    Line,
    ProfileFit,
    _fit,
    _fit_settings,
    _smooth,
)
from .results import _read
from .units import ANGLE, FREQUENCY
from .jobs import ScriptingJob, _scripting_job_id, finish
from .widgets import Layout, Widget
from .workspace import WorkspaceInfo, WorkspaceIssue, WorkspaceLoadResult, _issues
from .export import ExportResult, _check_output_file, pixels_from_cm, png_size, png_with_dpi
from .raster import SessionRaster
from .region import _regions_state
from .animator import Animator, AnimatorState
from .channel_map import ChannelMap
from .changes import KINDS, SOURCES, AddedObject, RemovedObjects, SessionChanges, _added_objects
from .preferences import Preferences

if TYPE_CHECKING:
    from ._typing import PhysicalValue
    from .browser import Browser
    from .local import LocalSession
    from .protocol import Protocol
    from .token import BackendToken, ControllerToken


class _BrowserInstance(Parameter):
    """Validate browser instances without importing :obj:`carta.browser`, which imports this module."""

    def validate(self, value, parent):
        """Check that the value is an instance of :obj:`carta.browser.Browser`."""
        # A Browser instance can only exist if carta.browser has been imported.
        browser_module = sys.modules.get(f"{__package__}.browser")
        if browser_module is None or not isinstance(value, browser_module.Browser):
            raise TypeError(f"{value} has type {type(value)} but {self.description} was expected.")

    @property
    def description(self):
        """Describe the browser instance required by session creation."""
        return "an instance of :obj:`carta.browser.Browser`"


def _get_zoom(image):
    """The zoom of an image: one number, or a pair of numbers for an image with separate zooms for the two axes, such as a PV image."""
    if image.get_value("isAxisZoomable"):
        zoom = image.get_value("axisZoomLevel")
        return (zoom["x"], zoom["y"])
    return image.get_value("zoomLevel")


def _set_zoom(image, zoom, ratio=1):
    """Set a zoom returned by :obj:`_get_zoom`, multiplied by *ratio*."""
    if isinstance(zoom, tuple):
        image.call_action("setAxisZoom", zoom[0] * ratio, zoom[1] * ratio)
    else:
        image.call_action("setZoom", zoom * ratio, True)


def _warning_stacklevel():
    """The stack level, for :obj:`warnings.warn` in the caller of this function, of the first frame outside carta-python.

    A warning then points to the line of the script, also when an export is reached through another method, such as :obj:`carta.image.Image.export_channels`.
    """
    package = os.path.dirname(os.path.abspath(__file__)) + os.sep
    frame = sys._getframe(1)
    level = 1
    while frame is not None and os.path.abspath(frame.f_code.co_filename).startswith(package):
        frame = frame.f_back
        level += 1
    return level


def _vector_data(format, data):
    """The bytes of an SVG or PDF file, from the data which the frontend returns."""
    if format == "svg":
        if "<svg" not in data:
            raise ValueError("The data is not an SVG image.")
        return data.encode("utf-8")
    decoded = base64.b64decode(data, validate=True)
    if not decoded.startswith(b"%PDF-"):
        raise ValueError("The data is not a PDF file.")
    return decoded


def _render_size(image):
    """The size of the area in which an image is drawn, inside the margins for the labels and the colorbar, in browser pixels."""
    return image.get_value("renderWidth"), image.get_value("renderHeight")


def _ordered(values):
    """The values in ascending order if they are a set, and otherwise as they are."""
    return sorted(values) if isinstance(values, (set, frozenset)) else values


def _png_from_data_url(uri):
    """The PNG data in a data URL from the frontend's ``getImageDataUrl``.

    The frontend returns ``null`` if there is no active view, and ``data:,`` if the browser could not create the image.
    """
    if not isinstance(uri, str) or "," not in uri:
        raise CartaValidationFailed("Nothing was exported. Open an image and make it the active view first.")
    encoded = uri.split(",", 1)[1]
    if not encoded:
        raise CartaValidationFailed(
            "The browser could not create the image, because it would be too large. Use a smaller size or scale."
        )
    try:
        data = base64.b64decode(encoded, validate=True)
        png_size(data)
    except ValueError as e:
        raise CartaBadResponse(f"The frontend returned image data which is not a PNG image: {e}") from e
    return data


# The key which identifies the active view in Session.describe().
_ACTIVE_VIEW_KEYS = {
    ImageType.FRAME: "image_id",
    ImageType.COLOR_BLENDING: "color_blending_id",
    ImageType.PV_PREVIEW: "pv_preview_id",
}


# A workspace name is not empty and has no "/". The frontend removes the spaces around it.
_WORKSPACE_NAME = r"^[^/]*[^/\s][^/]*$"


class Session:
    """This object corresponds to a CARTA frontend session.

    This class provides the core generic method for calling actions on the frontend (through the backend), as well as convenience methods which wrap this generic method and provide a more intuitive and user-friendly interface to frontend functionality associated with the session as a whole.

    This class should not be instantiated directly. Six class methods are provided for creating different types of sessions with all the appropriate parameters set:

    * :obj:`carta.session.Session.attach` for connecting to a CARTA window which is open on this computer.
    * :obj:`carta.session.Session.interact` for interacting with any existing CARTA session, with its address and session ID.
    * :obj:`carta.session.Session.from_env` for interacting with an existing CARTA session which environment variables give.
    * :obj:`carta.session.Session.start_and_interact` for starting a new backend instance and then interacting with the default session which is automatically opened by the backend in the user's browser.
    * :obj:`carta.session.Session.create` for creating a new CARTA session in a headless browser by connecting to an existing CARTA backend or controller instance.
    * :obj:`carta.session.Session.start_and_create` for starting a new backend instance and then connecting to it to create a new session in a headless browser.

    The session object can be used to create image objects, which provide analogous convenience methods for functionality associated with individual images.

    The session object can be used as a context manager. When the ``with`` block ends, also because of an exception, :obj:`carta.session.Session.close` is called. This shuts down only the browser and the backend process that this object started; a session from :obj:`carta.session.Session.attach` or :obj:`carta.session.Session.interact` is left running, and with :obj:`carta.session.Session.start_and_interact` the frontend in the user's browser is left without a backend. For example::

        with Session.start_and_create(Chrome()) as session:
            session.open_image("image.fits")

    Parameters
    ----------
    session_id : integer
        The ID of the CARTA frontend session associated with this object. This is set automatically when a new session is created with :obj:`carta.session.Session.create` or :obj:`carta.session.Session.start_and_create`.
    protocol : :obj:`carta.protocol.Protocol`
        The protocol object which handles HTTP communication with the CARTA scripting API. This is created automatically when a new session is created with one of the three class methods for creating sessions.
    browser : :obj:`carta.browser.Browser`
        The browser object associated with this session. This is created automatically when a new session is created with :obj:`carta.session.Session.create` or :obj:`carta.session.Session.start_and_create`.
    backend : :obj:`carta.backend.Backend`
        The backend object associated with this session. This is created automatically when a new session is created with :obj:`carta.session.Session.start_and_create`.

    Attributes
    ----------
    session_id : integer
        The ID of the CARTA frontend session associated with this object.
    carta_version : string
        The CARTA version string reported by the frontend.
    wcs : :obj:`carta.wcs_overlay.SessionWCSOverlay`
        Sub-object with functions related to the WCS overlay.
    raster : :obj:`carta.raster.SessionRaster`
        Sub-object with functions related to the global raster image settings.
    channel_map : :obj:`carta.channel_map.ChannelMap`
        Sub-object with functions related to the channel map view.
    animator : :obj:`carta.animator.Animator`
        The animator, which plays channels, polarizations or images.
    preferences : :obj:`carta.preferences.Preferences`
        The preferences of the user.
    default_timeout : number
        The time in seconds that a request to the frontend may take when no ``timeout`` is given to the call. The default is 10 seconds.
    """

    DEFAULT_TIMEOUT = 10

    DRAW_TIMEOUT = 60
    """The longest time, in seconds, which an export waits until everything in the image view is drawn."""

    def __init__(
        self, session_id: int, protocol: Protocol, browser: Browser | None = None, backend: Backend | None = None
    ) -> None:
        self.session_id = session_id
        self._default_timeout = self.DEFAULT_TIMEOUT
        self._protocol = protocol
        self._browser = browser
        self._backend = backend
        self._alerts_shown = True

        # Sub-objects grouping related functions
        self.wcs = SessionWCSOverlay(self)
        self.raster = SessionRaster(self)
        self.channel_map = ChannelMap(self)
        self.animator = Animator(self)
        self.preferences = Preferences(self)

    def _attach_resources(self, browser=None, backend=None):
        self._browser = browser
        self._backend = backend

    def __enter__(self) -> Self:
        """Return this session, so that it can be used in a ``with`` statement."""
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """Close this session at the end of a ``with`` block.

        An exception raised in the block is not suppressed. If :obj:`carta.session.Session.close` also raises, the original exception is kept as the context of the new one.
        """
        self.close()

    def __del__(self):
        """Delete this session object."""
        # If __init__ failed, close() would fail on the missing attributes. _protocol is
        # checked too because close() may also use the protocol.
        if not all(hasattr(self, name) for name in ("_protocol", "_browser", "_backend")):
            return
        self.close()

    @classmethod
    @validate(
        NoneOr(Union(Number.ID, String(regex=r"^[0-9]+$"))),
        NoneOr(LocalPath()),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def attach(
        cls,
        session_id: int | str | None = None,
        settings_folder: str | os.PathLike[str] | None = None,
        *,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Connect to a CARTA window which is open on this computer, in the desktop app or in a browser.

        If one window is open, no parameters are needed. If several are open, the error lists them with their images, so that you can choose one.

        The address and the access token come from a file which CARTA writes while it runs, and which only you can read. CARTA writes it only if it allows scripts: a server which is started from the command line needs ``--enable-scripting``. This does not find a CARTA controller or a CARTA on another computer; use :obj:`carta.session.Session.interact` for them.

        Closing the session object leaves the window and the server as they are.

        Parameters
        ----------
        session_id : integer, optional
            The ID of the session, if several windows are open. It is in the error, in the result of :obj:`carta.session.Session.list_local_sessions` and in the CARTA window. You may supply this as a string of digits.
        settings_folder : string or path object, optional
            The settings folder of CARTA, if it was started with ``--settings-folder``. The default is ``~/.carta-engine``.
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object associated with the open window.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter is invalid.
        CartaBadSession
            If no window fits, if several are open and no ``session_id`` is
            given, or if the window does not answer.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.attach(
            cls,
            None if session_id is None else int(session_id),
            settings_folder,
            connection_check_timeout,
            version_mismatch_action,
        )

    @classmethod
    @validate(Number(min=0, interval=Number.EXCLUDE), Constant(VersionMismatchAction))
    @_document_parameters
    def from_env(
        cls,
        *,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Interact with the existing CARTA frontend session which environment variables give.

        This is for a program which starts a script for a user, such as a job system or an agent. It connects as :obj:`carta.session.Session.interact` does, with these variables:

        * ``CARTA_PYTHON_URL``: the frontend URL of the CARTA instance. It can have a token.
        * ``CARTA_PYTHON_SESSION_ID``: the ID of the session.
        * ``CARTA_PYTHON_TOKEN``: the token of a CARTA backend, if it is not in the URL. For a CARTA controller, leave it out: the login comes from ``CARTA_REFRESH_TOKEN`` or :obj:`carta.auth.login`.

        The variables of CARTA itself, such as ``CARTA_AUTH_TOKEN``, are not used.

        Every program which the script starts gets the same environment, and so also the token.

        Parameters
        ----------
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object associated with the frontend session.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter is invalid.
        CartaBadSession
            If the URL or the session ID is not set, if the session ID is not
            a whole number, or if the session object could not be created.
        CartaBadToken
            If no token was found, or if the controller did not accept the login.
        CartaBadUrl
            If the URL is invalid.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.from_env(cls, connection_check_timeout, version_mismatch_action)

    @classmethod
    @validate(NoneOr(LocalPath()))
    def list_local_sessions(cls, settings_folder: str | os.PathLike[str] | None = None) -> list[LocalSession]:
        """Return the CARTA windows which are open on this computer and which :obj:`carta.session.Session.attach` can connect to.

        A window which does not answer within 2 seconds is listed as busy, without its images. A CARTA which cannot be used, for example because no window is connected to it, is logged as a warning.

        Parameters
        ----------
        settings_folder : {0}
            The settings folder of CARTA, if it was started with ``--settings-folder``. The default is ``~/.carta-engine``.

        Returns
        -------
        list of :obj:`carta.local.LocalSession`
            The windows, the newest first. The list is empty if there are none.
        """
        return local._list_sessions(settings_folder)

    @classmethod
    @validate(
        String(),
        Union(Number.ID, String(regex=r"^[0-9]+$")),
        _ANY_TOKEN,
        Boolean(),
        NoneOr(InstanceOf(Backend)),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def interact(
        cls,
        frontend_url: str,
        session_id: int | str,
        token: BackendToken | ControllerToken | None = None,
        debug_no_auth: bool = False,
        backend: Backend | None = None,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Interact with an existing CARTA frontend session.

        Parameters
        ----------
        frontend_url : string
            The frontend URL of the CARTA instance.
        session_id : integer
            The ID of an existing CARTA frontend session. You may supply this as a string of digits; it will be converted to an integer automatically.
        <<token>>
        <<debug_no_auth>>
        backend : :obj:`carta.backend.Backend`
            The backend object associated with this session, if any. It is stopped when the session is closed, but not if connecting to the session fails. :obj:`carta.session.Session.start_and_interact` sets this to the backend that it starts.
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object associated with the frontend session provided.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter is invalid, including a session ID which
            is not a non-negative integer or a string of digits.
        CartaBadToken
            If an invalid token was provided.
        CartaBadUrl
            If an invalid URL was provided.
        CartaBadSession
            If the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.interact(
            cls,
            frontend_url,
            int(session_id),
            token,
            debug_no_auth,
            backend,
            connection_check_timeout,
            version_mismatch_action,
        )

    @classmethod
    @validate(
        _EXECUTABLE_PATH,
        NoneOr(String()),
        _BackendParams(),
        _BACKEND_TOKEN,
        Number(min=0),
        Number(min=0),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def start_and_interact(
        cls,
        executable_path: str | os.PathLike[str] = "carta",
        remote_host: str | None = None,
        params: Iterable[object] = tuple(),
        token: BackendToken | None = None,
        frontend_url_timeout: float = 10,
        session_creation_timeout: float = 10,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Start a new CARTA backend instance and interact with the default CARTA frontend session which is created automatically in the user's browser. This method cannot be used with a CARTA controller instance.

        Parameters
        ----------
        <<executable_path>>
        <<remote_host>>
        params : iterable, optional
            Additional parameters to be passed to the backend process. By default scripting is enabled. The parameters are appended to the end of the command, so a positional parameter for a data directory can be included. Example: ``["--verbosity", 5, "--port", 3010]``
        <<backend_token>>
        <<frontend_url_timeout>>
        session_creation_timeout : number, optional
            How long to keep checking the output for a default session ID. Default: 10 seconds.
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object associated with the frontend session provided.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter does not satisfy its type or range constraints.
        CartaBadToken
            If a valid token cannot be obtained from the backend process output, or the provided token is invalid.
        CartaBadSession
            If the frontend URL or the session ID cannot be read from the backend process output, or the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.start_and_interact(
            cls,
            executable_path,
            remote_host,
            params,
            token,
            frontend_url_timeout,
            session_creation_timeout,
            connection_check_timeout,
            version_mismatch_action,
        )

    @classmethod
    @validate(
        _BrowserInstance(),
        String(),
        _ANY_TOKEN,
        Number(min=0),
        Boolean(),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def create(
        cls,
        browser: Browser,
        frontend_url: str,
        token: BackendToken | ControllerToken | None = None,
        timeout: float = 10,
        debug_no_auth: bool = False,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Connect to an existing CARTA backend or CARTA controller instance and create a new session.

        Parameters
        ----------
        browser : :obj:`carta.browser.Browser`
            The browser to use to open the frontend.
        frontend_url : string
            The frontend URL of the CARTA instance.
        <<token>>
        <<timeout>>
        <<debug_no_auth>>
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object connected to a new frontend session running in the browser provided.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter does not satisfy its type or range constraints.
        CartaBadToken
            If an invalid token was provided.
        CartaBadUrl
            If an invalid URL was provided.
        CartaBadSession
            If the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.create(
            cls,
            browser,
            frontend_url,
            token,
            None,
            timeout,
            debug_no_auth,
            connection_check_timeout,
            version_mismatch_action,
        )

    @classmethod
    @validate(
        _BrowserInstance(),
        _EXECUTABLE_PATH,
        NoneOr(String()),
        _BackendParams(),
        Number(min=0),
        _BACKEND_TOKEN,
        Number(min=0),
        Number(min=0, interval=Number.EXCLUDE),
        Constant(VersionMismatchAction),
    )
    @_document_parameters
    def start_and_create(
        cls,
        browser: Browser,
        executable_path: str | os.PathLike[str] = "carta",
        remote_host: str | None = None,
        params: Iterable[object] = tuple(),
        timeout: float = 10,
        token: BackendToken | None = None,
        frontend_url_timeout: float = 10,
        connection_check_timeout: float = 10,
        version_mismatch_action: VersionMismatchAction = VersionMismatchAction.ERROR,
    ) -> Self:
        """Start a new CARTA backend instance and create a new session. This method cannot be used with a CARTA controller instance (which already starts and stops backend instances for the user on demand).

        Parameters
        ----------
        browser : :obj:`carta.browser.Browser`
            The browser to use to open the frontend.
        <<executable_path>>
        <<remote_host>>
        <<headless_params>>
        <<timeout>>
        <<backend_token>>
        <<frontend_url_timeout>>
        <<connection_check_timeout>>
        <<version_mismatch_action>>

        Returns
        -------
        :obj:`carta.session.Session`
            A session object connected to a new frontend session running in the browser provided.

        Raises
        ------
        CartaValidationFailed
            If a supplied parameter does not satisfy its type or range constraints.
        CartaBadToken
            If an invalid token was provided.
        CartaBadUrl
            If an invalid URL was provided.
        CartaBadSession
            If the session object could not be created.
        CartaUnsupportedVersion
            If the wrapper cannot verify the connected CARTA version or it
            does not satisfy the minimum requirement, and
            ``version_mismatch_action`` is ``VersionMismatchAction.ERROR``.
        """
        return _launch.start_and_create(
            cls,
            browser,
            executable_path,
            remote_host,
            params,
            timeout,
            token,
            frontend_url_timeout,
            connection_check_timeout,
            version_mismatch_action,
        )

    def __repr__(self):
        """A human-readable representation of this session object."""
        uri = _url_for_display(self._protocol.frontend_url) if self._protocol else None
        try:
            version = self.carta_version
        except (AttributeError, CartaScriptingException):
            return f"Session(session_id={self.session_id}, uri={uri!r})"

        return f"Session(session_id={self.session_id}, uri={uri!r}, carta_version={version!r})"

    # METADATA

    @property
    @cached
    def carta_version(self) -> str:
        """The CARTA version.

        Returns
        -------
        string
            The version string reported by the frontend.
        """
        return self.get_value("frontendVersion")

    def _fetch_frontend_version(self, timeout):
        return self.call_action("fetchParameter", Macro("", "frontendVersion"), response_expected=True, timeout=timeout)

    def _cache_carta_version(self, version):
        if not hasattr(self, "_cache"):
            self._cache = {}
        self._cache["carta_version"] = version

    @validate(Number(min=0, interval=Number.EXCLUDE), Constant(VersionMismatchAction))
    def _validate_session(self, timeout=10, version_mismatch_action=VersionMismatchAction.ERROR):
        raise_error = VersionMismatchAction(version_mismatch_action) is VersionMismatchAction.ERROR

        try:
            version = self._fetch_frontend_version(timeout=timeout)
        except (CartaActionFailed, CartaMissingResponse) as e:
            current = latest_compatibility()
            message = format_frontend_version_unavailable_error(current, include_warn_suggestion=raise_error)
            if raise_error:
                raise CartaUnsupportedVersion(message) from e
            logger.warning(message)
            logger.debug(f"Fetching frontendVersion failed: {e.__class__.__name__}: {e}")
            return None
        except CartaScriptingException as e:
            raise CartaBadSession(
                format_session_validation_error(
                    session_id=self.session_id,
                    uri=self._protocol.frontend_url if self._protocol else None,
                    timeout=timeout,
                    error=e,
                    controller=bool(self._protocol and self._protocol.controller_auth),
                )
            ) from e

        self._cache_carta_version(version)
        mismatches, suggestions = version_mismatch_details(version)
        if mismatches:
            message = format_version_mismatch_error(mismatches, suggestions, include_warn_suggestion=raise_error)
            if raise_error:
                raise CartaUnsupportedVersion(message)
            logger.warning(message)
        return version

    @property
    def default_timeout(self) -> float:
        """The time in seconds that a request to the frontend may take when no ``timeout`` is given.

        Requests which take longer raise :obj:`carta.util.CartaTimeout`. Set this to a larger value if actions on large images take longer than the default of 10 seconds.

        Returns
        -------
        number
            The default timeout in seconds.
        """
        return self._default_timeout

    @default_timeout.setter
    def default_timeout(self, value: float) -> None:
        if not (_is_number(value) and _is_finite(value) and value > 0):
            raise CartaValidationFailed(f"default_timeout must be a positive finite number of seconds, not {value!r}.")
        self._default_timeout = value

    def call_action(self, path: str, *args: Any, **kwargs: Any) -> Any:
        """Call an action on the frontend through the backend's scripting interface.

        This method is the core of the session class, and provides a generic interface for calling any action on the frontend. This is exposed as a public method to give developers the option of writing experimental functionality; wherever possible script writers should instead use the more user-friendly methods on the session and image objects which wrap this method.

        Parameters
        ----------
        path : string
            The full dot-separated path to a frontend action.
        *args
            A variable-length list of parameters to pass to the action. :obj:`carta.util.Macro` objects may be used to refer to frontend objects which will be evaluated dynamically. This parameter list will be serialized into a JSON string with :obj:`carta.util.CartaEncoder`.
        **kwargs
            Arbitrary keyword arguments. At present only three are used: *async* (boolean) is passed to indicate that the request should return a response as soon as the action is called, without waiting for the action to complete. *response_expected* (boolean) indicates that the action should return a JSON object. This is set automatically if *return_path* is set. *return_path* specifies a subobject of the action's response which should be returned instead of the whole response. It may be a string path, a list of paths to select from each returned object, or a mapping of output names to paths. *timeout* (number) is the maximum time in seconds to wait for an action request to complete (the default is :obj:`carta.session.Session.default_timeout`).

        Returns
        -------
        None or an object
            If the action returns a JSON object, this method will return that response deserialized into a Python object.

        Raises
        ------
        CartaBadRequest
            If the request could not be built or sent.
        CartaTimeout
            If the request did not finish before the timeout.
        CartaConnectionError
            If the backend or controller could not be reached.
        CartaRequestFailed
            If the backend could not send the request to the frontend.
        CartaActionFailed
            If the action failed. The exception has the action path, the parameters and the frontend's message as attributes. If the session was created with a CARTA version older than the supported minimum, the error message includes suggestions for upgrading. If the version is supported and the frontend reports a missing action, target or response path, it includes suggestions for resolving an API mismatch.
        CartaBadResponse
            If a request which was expected to have a JSON response did not have one, or if a JSON response could not be decoded.
        """
        kwargs.setdefault("timeout", self._default_timeout)
        try:
            return self._protocol.request_scripting_action(self.session_id, path, *args, **kwargs)
        except CartaActionFailed as error:
            version = getattr(self, "_cache", {}).get("carta_version")
            # Match only the frontend's message, not the parameters in the error text, which may contain any text.
            message = error.frontend_message or ""
            suggestions = action_failure_compatibility_suggestions(version, message)
            if suggestions:
                # Add the suggestions to the original exception instead of raising a new one.
                error._add_compatibility_suggestions(suggestions)
            raise

    def get_value(self, path: str, return_path: str | list[str] | dict[str, str] | None = None) -> Any:
        """Get the value of an attribute from a frontend store.

        Like the :obj:`carta.session.Session.call_action` method, this is exposed in the public API but is not intended to be used directly under normal circumstances.

        Parameters
        ----------
        path : string
            The full path to the attribute.
        return_path : string, list of strings, or dictionary, optional
            Specifies a subobject of the attribute value which should be returned instead of the whole object. A list or dictionary is applied to every element of a returned list or every value of a returned map.

        Returns
        -------
        object
            The value of the attribute, deserialized from a JSON string.
        """
        path, parameter = split_action_path(path)
        macro = Macro(path, parameter)

        kwargs = {"response_expected": True}
        if return_path is not None:
            kwargs["return_path"] = return_path

        return self.call_action("fetchParameter", macro, **kwargs)

    # FILE BROWSING

    @validate(String())
    def resolve_file_path(self, path: str) -> str:
        """Convert a file path to an absolute path.

        This function prepends the session's current directory to a relative path, and normalizes the path to remove redundant separators and references.

        Parameters
        ----------
        path : {0}
            The file path, which may be absolute or relative to the current directory. If the backend runs on Windows, an absolute path can begin with a drive, as in ``C:\\\\data\\\\a.fits`` or ``C:/data/a.fits``. All methods which take a path of the backend accept such paths. Use ``/`` in a relative path.

        Returns
        -------
        string
            The absolute file path, relative to the CARTA backend's root. A path with a drive becomes ``/C:/data/a.fits``.

        Raises
        ------
        CartaValidationFailed
            If the path begins with the name of another computer, as in ``\\\\\\\\server\\\\share``. Give it a drive letter in Windows instead.
        """
        path = server_path(path)
        if not path.startswith("/"):
            path = posixpath.join(self.pwd(), path)
        return posixpath.normpath(path)

    def pwd(self) -> str:
        """The current directory.

        This is the frontend file browser's currently saved starting directory. Whenever an image file is opened with the frontend's file browser (which may happen if the wrapper is connected to an interactive session), this directory is changed to the file's parent directory. By default, this directory is not changed if an image is opened through the wrapper (which bypasses the file browser).

        Returns
        -------
        string
            The session's current directory, as an absolute path relative to the CARTA backend's root directory, which is ``"/"``.
        """
        # Ask the backend and not the file browser, whose list is empty for a moment whenever the file browser opens.
        directory = self.call_action(
            "backendService.getFileList", Macro("fileBrowserStore", "startingDirectory"), 2, return_path="directory"
        )
        return "/" + directory.strip("/")

    @validate(NoneOr(String()))
    def ls(self, path: str | None = None) -> list[str]:
        """List a directory.

        Parameters
        ----------
        path : {0}
            The directory to list, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory. By default, the current directory is listed. The current directory is not changed.

        Returns
        -------
        list
            The names of the files and subdirectories in the directory. Subdirectory names end with ``/``.
        """
        directory = self.pwd() if path is None else self.resolve_file_path(path)
        file_list = self.call_action("backendService.getFileList", directory, 2)
        items = []
        if "files" in file_list:
            items.extend([f["name"] for f in file_list["files"]])
        if "subdirectories" in file_list:
            items.extend([f"{d['name']}/" for d in file_list["subdirectories"]])
        return sorted(items)

    @validate(String())
    def cd(self, path: str) -> None:
        """Change the current directory.

        This function changes the frontend file browser's starting directory.

        Parameters
        ----------
        path : {0}
            The path to the new directory, which may be relative to the current directory or absolute (relative to the CARTA backend root).

        Raises
        ------
        CartaActionFailed
            If the directory does not exist or cannot be read. The current directory is then not changed.
        """
        path = self.resolve_file_path(path)
        # The frontend saves every path, and with a wrong one no relative path works any more.
        self.call_action("backendService.getFileList", path, 2, return_path="directory")
        self.call_action("fileBrowserStore.saveStartingDirectory", path)

    # IMAGES

    def _resolve_append(self, append, method_name):
        """Choose whether a new image is appended, protecting the images of a user's session.

        Parameters
        ----------
        append : boolean or ``None``
            The value given by the caller.
        method_name : string
            The name of the calling method, for the error message.

        Returns
        -------
        boolean
            Whether to append the new image.

        Raises
        ------
        CartaValidationFailed
            If *append* was not given, the session is attached to the user's browser or the desktop app, and images are already open.
        """
        if append is not None:
            return append
        if self._browser is not None:
            # carta-python started this browser, so the open images belong to the script.
            return False
        open_images = self.get_value("frameNames", return_path="value")
        if open_images:
            count = len(open_images)
            raise CartaValidationFailed(
                f"This session is attached to a CARTA window which already has {count} open image{'s' if count != 1 else ''}. "
                f"Call {method_name}(..., append=True) to add the new image, or {method_name}(..., append=False) to close the open images first."
            )
        return False

    @validate(
        String(),
        String(r"\d*"),
        NoneOr(Boolean()),
        Boolean(),
        Boolean(),
        NoneOr(InstanceOf(Mapping)),
        NoneOr(InstanceOf(Mapping)),
    )
    def open_image(
        self,
        path: str,
        hdu: str = "",
        append: bool | None = None,
        make_active: bool = True,
        update_directory: bool = False,
        *,
        axes: Mapping[Literal["x", "y", "channel", "polarization"], str | None] | None = None,
        axis_indices: Mapping[str, int] | None = None,
    ) -> Image:
        """Open or append a new image.

        Most images need neither *axes* nor *axis_indices*. With them, a file with more axes, or with axes in another order, can be shown in another way, for example frequency against time.

        Parameters
        ----------
        path : {0}
            The path to the image file, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        hdu : {1}
            The HDU to select inside the file.
        append : {2}
            Whether the image should be appended to existing images. If this is ``False``, any open images are closed. If it is omitted, it is ``False`` in a session whose browser carta-python started; in a session attached to the user's browser or the desktop app it must be given when images are already open, so that the user's images are not closed by mistake.
        make_active : {3}
            Whether the image should be made active in the frontend. This only applies if an image is being appended. The default is ``True``.
        update_directory : {4}
            Whether the starting directory of the frontend file browser should be updated to the parent directory of the image. The default is ``False``.
        axes : {5}
            Which axis of the file is used for what, for example ``{{"x": "frequency", "y": "time"}}``. The keys are ``"x"`` and ``"y"`` for the two shown axes, ``"channel"`` for the axis which :obj:`carta.image.Image.set_channel` steps through and along which spectra and moments are calculated, and ``"polarization"``. The values are names of axes, as :obj:`carta.session.Session.file_axes` gives them. The name in the file, such as ``"FREQ"``, and ``"spectral"`` for the spectral axis are accepted too. ``None`` uses no axis. A key which is left out keeps its usual axis, or has none if that axis is used for something else. By default, CARTA shows the first two axes and steps through the spectral axis.
        axis_indices : {6}
            The indices on the axes which are neither shown nor used for the channels or the polarizations, from 0. These have a slider in the GUI, for example ``{{"time": 3}}``. An axis which is left out is at 0. :obj:`carta.image.Image.set_axis_index` changes them later.

        Returns
        -------
        :obj:`carta.image.Image`
            The opened image.

        Raises
        ------
        CartaValidationFailed
            If the file has no axis with one of the names, if an axis is used twice or has both a use and an index, if an index is outside of its axis, or if ``"polarization"`` is not the polarization axis.
        """
        append = self._resolve_append(append, "open_image")
        directory, file_name = split_server_path(path)
        return Image.new(
            self,
            directory,
            file_name,
            hdu,
            append,
            False,
            make_active=make_active,
            update_directory=update_directory,
            axes=axes,
            axis_indices=axis_indices,
        )

    @validate(String(), String(r"\d*"))
    def file_axes(self, path: str, hdu: str = "") -> tuple[ImageAxis, ...]:
        """The axes of an image file, without opening it.

        This gives the names for the *axes* and *axis_indices* of :obj:`carta.session.Session.open_image`.

        Parameters
        ----------
        path : {0}
            The path to the image file, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        hdu : {1}
            The HDU to select inside the file.

        Returns
        -------
        tuple of :obj:`carta.axes.ImageAxis`
            The axes, in the order of the file, with the uses which they have if the image is opened without *axes*.
        """
        directory, file_name = split_server_path(path)
        return _axes(
            self.call_action(
                "scripting.getFileAxes", self.resolve_file_path(directory), file_name, hdu, response_expected=True
            )
        )

    @validate(String(), Constant(ComplexComponent), NoneOr(Boolean()), Boolean(), Boolean())
    def open_complex_image(
        self,
        path: str,
        component: ComplexComponent = ComplexComponent.AMPLITUDE,
        append: bool | None = None,
        make_active: bool = True,
        update_directory: bool = False,
    ) -> Image:
        """Open or append a new complex-valued image.

        Parameters
        ----------
        path : {0}
            The path to the complex-valued image file, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory.
        component : {1}
            The complex component to select when opening the image. The default is :obj:`carta.constants.ComplexComponent.AMPLITUDE`.
        append : {2}
            Whether the image should be appended to existing images. If this is ``False``, any open images are closed. If it is omitted, it is ``False`` in a session whose browser carta-python started; in a session attached to the user's browser or the desktop app it must be given when images are already open, so that the user's images are not closed by mistake.
        make_active : {3}
            Whether the image should be made active in the frontend. This only applies if an image is being appended. The default is ``True``.
        update_directory : {4}
            Whether the starting directory of the frontend file browser should be updated to the parent directory of the image. The default is ``False``.

        Returns
        -------
        :obj:`carta.image.Image`
            The opened image.
        """
        append = self._resolve_append(append, "open_complex_image")
        directory, file_name = split_server_path(path)
        expression = f'{component}("{file_name}")'
        return Image.new(
            self, directory, expression, "", append, True, make_active=make_active, update_directory=update_directory
        )

    @validate(String(), String(), NoneOr(Boolean()), Boolean(), Boolean())
    def open_lel_image(
        self,
        expression: str,
        directory: str = ".",
        append: bool | None = None,
        make_active: bool = True,
        update_directory: bool = False,
    ) -> Image:
        """Open or append a new image via the Lattice Expression Language (LEL) interface.

        Parameters
        ----------
        expression : {0}
            The LEL arithmetic expression.
        directory : {1}
            The base directory for the LEL expression, either relative to the session's current directory or an absolute path relative to the CARTA backend's root directory. Defaults to the session's current directory.
        append : {2}
            Whether the image should be appended to existing images. If this is ``False``, any open images are closed. If it is omitted, it is ``False`` in a session whose browser carta-python started; in a session attached to the user's browser or the desktop app it must be given when images are already open, so that the user's images are not closed by mistake.
        make_active : {3}
            Whether the image should be made active in the frontend. This only applies if an image is being appended. The default is ``True``.
        update_directory : {4}
            Whether the starting directory of the frontend file browser should be updated to the base directory of the LEL expression. The default is ``False``.

        Returns
        -------
        :obj:`carta.image.Image`
            The opened image.
        """
        append = self._resolve_append(append, "open_lel_image")
        return Image.new(
            self, directory, expression, "", append, True, make_active=make_active, update_directory=update_directory
        )

    @deprecated("Session.open_LEL_image() is deprecated; use Session.open_lel_image() instead.")
    def open_LEL_image(
        self,
        expression: str,
        directory: str = ".",
        append: bool | None = None,
        make_active: bool = True,
        update_directory: bool = False,
    ) -> Image:
        """Open or append a new image via the Lattice Expression Language (LEL) interface.

        This method is deprecated and will be removed in 3.0. Use :obj:`carta.session.Session.open_lel_image`, which takes the same parameters.

        Returns
        -------
        :obj:`carta.image.Image`
            The opened image.
        """
        return self.open_lel_image(
            expression, directory, append=append, make_active=make_active, update_directory=update_directory
        )

    @validate(IterableOf(String()), NoneOr(Boolean()))
    def open_images(self, image_paths: Sequence[str], append: bool | None = None) -> list[Image]:
        """Open multiple images

        This is a utility function for adding multiple images in a single command. It assumes that the images are not complex-valued or LEL expressions, and that the default HDU can be used for each image. For more complicated use cases, the methods for opening individual images should be used.

        Parameters
        ----------
        image_paths : {0}
            The image paths, either relative to the session's current directory or absolute paths relative to the CARTA backend's root directory.
        append : {1}
            Whether the images should be appended to existing images. See ``append`` in :obj:`carta.session.Session.open_image` for the default.

        Returns
        -------
        list of :obj:`carta.image.Image` objects
            The list of opened images.
        """
        if not image_paths:
            return []
        append = self._resolve_append(append, "open_images")
        images = []
        for path in image_paths[:1]:
            images.append(self.open_image(path, append=append))
        for path in image_paths[1:]:
            images.append(self.open_image(path, append=True))
        return images

    @validate(
        Union(IterableOf(String(), min_size=2), MapOf(Constant(Polarization), String(), min_size=2)), NoneOr(Boolean())
    )
    def open_hypercube(self, image_paths: Sequence[str] | dict[Polarization, str], append: bool | None = None) -> Image:
        """Open multiple images merged into a polarization hypercube.

        Parameters
        ----------
        image_paths : {0}
            The image paths, either relative to the session's current directory or absolute paths relative to the CARTA backend's root directory. If this is a list of paths, the polarizations will be deduced from the image headers or names. If this is a dictionary, the polarizations must be used as keys.
        append : {1}
            Whether the hypercube should be appended to existing images. See ``append`` in :obj:`carta.session.Session.open_image` for the default.

        Returns
        -------
        :obj:`carta.image.Image`
            The opened hypercube.

        Raises
        ------
        CartaValidationFailed
            If explicit polarizations are not provided, and cannot be deduced from the image headers or names, or if the same polarization is deduced for more than one image.
        """
        append = self._resolve_append(append, "open_hypercube")
        stokes_images = []

        if isinstance(image_paths, dict):
            for stokes, path in image_paths.items():
                directory, file_name = split_server_path(path)
                directory = self.resolve_file_path(directory)
                stokes_images.append(
                    {"directory": directory, "file": file_name, "hdu": "", "polarizationType": stokes.proto_index}
                )
        else:
            stokes_guesses = set()

            for path in image_paths:
                directory, file_name = split_server_path(path)
                directory = self.resolve_file_path(directory)

                stokes_guess = self.call_action("fileBrowserStore.getStokesFile", directory, file_name, "")

                if not stokes_guess:
                    raise CartaValidationFailed(
                        f"Could not deduce polarization for {path}. Please use a dictionary to specify the polarization mapping explicitly."
                    )

                stokes_guesses.add(stokes_guess["polarizationType"])
                stokes_images.append(stokes_guess)

            if len(stokes_guesses) < len(stokes_images):
                raise CartaValidationFailed(
                    "Duplicate polarizations deduced for provided images. Please use a dictionary to specify the polarization mapping explicitly."
                )

        output_directory = self.pwd()
        output_hdu = ""
        command = "appendConcatFile" if append else "openConcatFile"
        image_id = self.call_action(command, stokes_images, output_directory, output_hdu)
        return Image(self, image_id)

    @validate(IterableOf(String(), min_size=1), NoneOr(Boolean()))
    def open_as_color_blending(self, files: Sequence[str], append: bool | None = None) -> ColorBlending:
        """Open files and combine them into a new color blending image.

        The files are opened with :obj:`carta.session.Session.open_images`, and the new images are combined with :obj:`carta.session.Session.create_color_blending`. The first image becomes the base layer and the spatial reference.

        Parameters
        ----------
        files : {0}
            The files to be blended.
        append : {1}
            Whether the files are opened in addition to the open images. If this is ``False``, the open images are closed first. If it is omitted, it is ``False`` in a session whose browser carta-python started; in a session attached to the user's browser or the desktop app it must be given when images are already open, as for :obj:`carta.session.Session.open_image`.

        Returns
        -------
        :obj:`carta.color_blending.ColorBlending`
            The new color blending object.
        """
        images = self.open_images(files, append=self._resolve_append(append, "open_as_color_blending"))
        return self.create_color_blending(images)

    # VIEWS

    @validate(NoneOr(IterableOf(Number.ID, unordered=True)))
    def views(self, view_indices: Collection[int] | None = None) -> list[View]:
        """Return all or selected currently open views.

        When no indices are supplied, all open views are returned. When
        indices are supplied, the views at those positions are returned in
        the requested order, or in ascending order if a set is given.

        Unsupported view types are skipped when no indices are supplied.

        Returns
        -------
        list of :obj:`carta.view.View`
            The requested heterogeneous views open in this session.

        Raises
        ------
        CartaBadIndex
            If any requested view index is out of range.
        NotImplementedError
            If an explicitly requested view type is unsupported.
        CartaValidationFailed
            If ``view_indices`` contains an invalid value.
        """
        summary = self.get_value("imageViewConfigStore.imageListSummary")
        remote_indices = range(len(summary))

        if view_indices is None:
            view_indices = remote_indices
            skip_unsupported = True
        else:
            view_indices = _ordered(view_indices)
            missing_indices = [i for i in view_indices if i not in remote_indices]
            if missing_indices:
                raise CartaBadIndex(f"No views with indices {missing_indices} are open.")
            skip_unsupported = False

        views = []
        for index in view_indices:
            entry = summary[index]
            try:
                views.append(View.view_class(entry["type"])(self, entry["id"]))
            except (CartaValidationFailed, NotImplementedError):
                if not skip_unsupported:
                    raise
                view_type = ImageType(entry["type"])
                logger.warning(f"Skipping unsupported {view_type.name} view at index {index}.")
        return views

    @validate(NoneOr(IterableOf(Number.ID, unordered=True)))
    def images(self, image_ids: Collection[int] | None = None) -> list[Image]:
        """Return images from the session.

        When no IDs are supplied, all open images are returned. When IDs are
        supplied, they are validated against the session's image map, and the
        images are returned in the given order, or in ascending order if a set
        is given.

        Parameters
        ----------
        image_ids : {0}
            The image IDs to return. By default, all open images are returned.

        Returns
        -------
        list of :obj:`carta.image.Image`
            The requested images.

        Raises
        ------
        CartaBadID
            If any requested image ID is not open.
        """
        remote_ids = self.get_value("frameNames", return_path="value")

        if image_ids is None:
            image_ids = remote_ids
        elif missing_ids := [i for i in image_ids if i not in remote_ids]:
            raise CartaBadID(f"No images with image_ids {missing_ids} are open.")
        return [Image(self, i) for i in _ordered(image_ids)]

    @deprecated(
        "Session.image_list() is deprecated; use Session.images() for images, "
        "Session.views() for all views, or Session.color_blendings() for color blendings."
    )
    def image_list(self) -> list[Image]:
        """Return all open images.

        .. warning::
            Deprecated. Use :meth:`images` for images, :meth:`views` for all
            views, or :meth:`color_blendings` for color blendings instead.

        Returns
        -------
        list of :obj:`carta.image.Image`
            The list of images open in this session.
        """
        return self.images()

    @validate(NoneOr(IterableOf(Number.ID, unordered=True)))
    def color_blendings(self, color_blending_ids: Collection[int] | None = None) -> list[ColorBlending]:
        """Return color blending images from the session.

        When no IDs are supplied, all open color blending images are
        returned. When IDs are supplied, they are validated against the
        session's color blending map, and the images are returned in the given
        order, or in ascending order if a set is given.

        Parameters
        ----------
        color_blending_ids : {0}
            The IDs of the color blending images to return. By default, all
            open color blending images are returned.

        Returns
        -------
        list of :obj:`carta.color_blending.ColorBlending`
            The requested color blending images.

        Raises
        ------
        CartaBadID
            If any requested color blending ID is not open.
        """
        remote_ids = self.call_action(
            "imageViewConfigStore.getImageIdsByType", ImageType.COLOR_BLENDING, response_expected=True
        )

        if color_blending_ids is None:
            color_blending_ids = remote_ids
        elif missing_ids := [i for i in color_blending_ids if i not in remote_ids]:
            raise CartaBadID(f"No color blendings with color_blending_ids {missing_ids} are open.")
        return [ColorBlending(self, i) for i in _ordered(color_blending_ids)]

    def _find_view_index(self, view_type, stable_id):
        """Return the view index of an item identified by a stable id.

        Parameters
        ----------
        view_type : :obj:`carta.constants.ImageType`
            The view type.
        stable_id : integer
            The stable id for that type (``image_id`` for images,
            ``color_blending_id`` for color blendings).

        Returns
        -------
        integer
            The view index of the matching entry.

        Raises
        ------
        CartaBadID
            If no matching entry exists in the views.
        """
        view_index = self.call_action(
            "imageViewConfigStore.getImageListIndex",
            view_type,
            stable_id,
            response_expected=True,
        )
        if view_index == -1:
            raise CartaBadID(f"Could not find a view of type {view_type!r} with id {stable_id} in the views.")
        return view_index

    @overload
    def view_by_id(self, *, image_id: int) -> Image: ...
    @overload
    def view_by_id(self, *, color_blending_id: int) -> ColorBlending: ...
    @overload
    def view_by_id(self, *, view_index: int) -> Image | ColorBlending: ...

    @validate(NoneOr(Number.ID), NoneOr(Number.ID), NoneOr(Number.ID))
    def view_by_id(
        self, *, view_index: int | None = None, image_id: int | None = None, color_blending_id: int | None = None
    ) -> Image | ColorBlending:
        """Return the view identified by exactly one supported identifier.

        Parameters
        ----------
        view_index : integer, optional
            The index of the item in the views.
            Returns whichever concrete wrapper (:obj:`carta.image.Image`
            or :obj:`carta.color_blending.ColorBlending`) matches the
            entry type at that position. Raises :obj:`NotImplementedError`
            for any future entry type that is not yet wrapped on the
            Python side.
        image_id : integer, optional
            The stable id of an image.
        color_blending_id : integer, optional
            The stable id of a color blending.

        Returns
        -------
        :obj:`carta.view.View`
            The matching view.

        Raises
        ------
        CartaValidationFailed
            If zero or more than one of the keyword arguments is provided.
            The error message lists the three accepted keyword names so
            the API is discoverable from the exception alone.
        CartaBadIndex
            If ``view_index`` is out of range.
        CartaBadID
            If no matching entry exists for the given ``image_id`` or
            ``color_blending_id``. There is no cross-type fallback.
        """
        provided = {"view_index": view_index, "image_id": image_id, "color_blending_id": color_blending_id}
        provided_values = {k: v for k, v in provided.items() if v is not None}

        if len(provided_values) != 1:
            raise CartaValidationFailed(
                "view_by_id requires exactly one of the keyword arguments "
                "`view_index`, `image_id`, or `color_blending_id`; "
                f"got {len(provided_values)} with values {provided_values!r}."
            )

        if view_index is not None:
            try:
                entry = self.get_value(f"imageViewConfigStore.imageListSummary[{view_index}]")
            except (CartaActionFailed, CartaBadResponse) as e:
                raise CartaBadIndex(f"view_index {view_index} is out of range for the views.") from e
            return View.view_class(entry["type"])(self, entry["id"])

        if image_id is not None:
            try:
                resolved_image_id = self.get_value(f"frameMap[{image_id}]", return_path="frameInfo.fileId")
            except (CartaActionFailed, CartaBadResponse) as e:
                raise CartaBadID(f"No image with image_id={image_id} is open.") from e
            return Image(self, resolved_image_id)

        # color_blending_id is not None
        try:
            resolved_color_blending_id = self.get_value(
                f"imageViewConfigStore.colorBlendingImageMap[{color_blending_id}]", return_path="id"
            )
        except (CartaActionFailed, CartaBadResponse) as e:
            raise CartaBadID(f"No color blending with color_blending_id={color_blending_id} is open.") from e
        return ColorBlending(self, resolved_color_blending_id)

    @deprecated("Session.image_by_id() is deprecated; use Session.view_by_id(image_id=image_id) instead.")
    @validate(Number.ID)
    def image_by_id(self, image_id: int) -> Image:
        """Return an image object with the specified ID.

        .. warning::
            Deprecated. Use :meth:`view_by_id` with ``image_id`` instead.

        This is a helper function which returns the open image with the
        specified ID.

        Parameters
        ----------
        image_id : integer
            The ID of the image to return.

        Returns
        -------
        :obj:`carta.image.Image`
            The image with the specified ID.

        Raises
        ------
        CartaBadID
            If no image with the specified ID is open.
        """
        return self.view_by_id(image_id=image_id)

    @property
    def active_view(self) -> Image | ColorBlending | None:
        """The currently active view.

        This is the image or color blending image that is currently active.

        Returns
        -------
        :obj:`carta.image.Image`, :obj:`carta.color_blending.ColorBlending` or ``None``
            The currently active view, or ``None`` if no image is open.

        Raises
        ------
        NotImplementedError
            If the active view is of a type that is not yet wrapped on
            the Python side.
        """
        active_view = none_if_null(
            lambda: self.get_value("activeImage", return_path={"type": "type", "id": "store.id"})
        )
        if active_view is None:
            return None
        return View.view_class(active_view["type"])(self, active_view["id"])

    @deprecated("Session.active_frame() is deprecated; use Session.active_view instead.")
    def active_frame(self) -> Image:
        """Return the currently active image.

        .. warning::
            Deprecated. Use :obj:`active_view` instead.

        Returns
        -------
        :obj:`carta.image.Image`
            The currently active image.

        Raises
        ------
        TypeError
            If the currently active view is not an image.
        """
        active = self.active_view
        if not isinstance(active, Image):
            raise TypeError("The currently active view is not an image.")
        return active

    # TIME SERIES

    @property
    def time_series(self) -> list[Image]:
        """The images of the time series, sorted by their first time.

        The user can choose them in the GUI too, in the Image List.

        Returns
        -------
        list of :obj:`carta.image.Image`
            The images, or an empty list if there is no time series. :obj:`carta.session.Session.time_series_steps` gives their times.
        """
        state = self.call_action("scripting.getTimeSeries", response_expected=True)
        try:
            return [Image(self, int(image_id)) for image_id in state["fileIds"]]
        except (KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The frontend returned a time series which cannot be read: {state!r}.") from e

    @property
    def time_series_steps(self) -> tuple[TimeSeriesStep, ...]:
        """The times of the time series, in the order in which they are played.

        An image gives one step, and a cube with a time axis one for each of its times.

        Returns
        -------
        tuple of :obj:`carta.axes.TimeSeriesStep`
            The steps, each with its ``image``, ``index`` and ``time``. It is empty if there is no time series.
        """
        state = self.call_action("scripting.getTimeSeries", response_expected=True)
        try:
            return tuple(
                TimeSeriesStep(Image(self, int(step["fileId"])), step["timeIndex"], _time_of_mjd(step["mjdUtc"]))
                for step in state["steps"]
            )
        except (KeyError, TypeError, ValueError, OverflowError) as e:
            raise CartaBadResponse(f"The frontend returned a time series which cannot be read: {state!r}.") from e

    @validate(IterableOf(InstanceOf(Image), unordered=True))
    def set_time_series(self, images: Collection[Image]) -> None:
        """Make these images the time series, in place of the present one.

        The order in the list does not matter, because the series is sorted by time. An image gives one step, at the time of its observation. A cube with a time axis gives one step for each of its times, and the steps of the images are between them where their times are. ``session.animator.play("time series")`` plays the series.

        Parameters
        ----------
        images : {0}
            The open images. An empty list ends the time series.

        Raises
        ------
        CartaValidationFailed
            If an image belongs to another session, or if CARTA does not know its times: an image needs a valid ``DATE-OBS`` or ``MJD-OBS`` in its header, and a time axis needs a date on which it begins. The time series does not change then.
        CartaActionFailed
            If an image is no longer open, or if an animation is playing. The time series does not change then.
        """
        if any(image.session is not self for image in images):
            raise CartaValidationFailed("The images must belong to this session.")
        self.call_action("scripting.setTimeSeries", [image.image_id for image in images], response_expected=True)

    # COLOR BLENDING

    @validate(NoneOr(IterableOf(InstanceOf(Image), min_size=1)))
    def create_color_blending(self, images: Sequence[Image] | None = None) -> ColorBlending:
        """Create a color blending from open images.

        There are two ways to choose the images for the new color blending:

        * If ``images`` is provided, it must contain one or more
          :obj:`carta.image.Image` objects from this session. The first image
          becomes the base layer and spatial reference. The remaining images
          become secondary layers in the same order as the input. The result
          contains exactly these images; other open images are left open but
          are not included.
        * If ``images`` is omitted, the current spatial reference and all
          currently spatially matched images are used.

        This method creates a color blending from images that are already
        open. It does not open files or close other open images.

        Parameters
        ----------
        images : {0}
            An iterable of open images to combine, in the desired layer order.
            The first image is used as the base layer. By default, use the
            current spatial reference and spatially matched images.

        Returns
        -------
        :obj:`carta.color_blending.ColorBlending`
            The new color blending object.

        Raises
        ------
        CartaActionFailed
            If an image is no longer open, or the frontend cannot create or
            update the color blending.
        CartaValidationFailed
            If ``images`` is not given and no images are open, or if
            ``images`` is empty, contains duplicates, or contains an image
            from another session.
        """
        if images is not None:
            if any(i.session is not self for i in images):
                raise CartaValidationFailed("images must belong to the current session.")

            image_ids = [i.image_id for i in images]
            if len(set(image_ids)) != len(image_ids):
                raise CartaValidationFailed("images must not contain duplicate images.")

            images[0].make_spatial_reference()
            for image in images[1:]:
                image.set_spatial_matching(True)
        else:
            image_count = self.get_value("frames.length")
            if image_count <= 0:
                raise CartaValidationFailed("No images are open, so there is nothing to blend.")

        color_blending_id = self.call_action("imageViewConfigStore.createColorBlending", return_path="id")
        cb = ColorBlending(self, color_blending_id)

        if images is not None:
            # The frontend action includes every currently spatially matched
            # image, so normalize the created blending to the requested
            # sequence before applying the final colormap set.
            for layer_index in range(cb.depth - 1, 0, -1):
                cb.delete_layer(layer_index)
            for image in images[1:]:
                cb.add_layer(image)

        if cb.depth <= 3:
            cb.set_colormap_set(ColormapSet.RGB)
        else:
            cb.set_colormap_set(ColormapSet.RAINBOW)
        return cb

    @property
    def spatial_reference(self) -> Image | None:
        """The spatial reference image.

        Returns
        -------
        :obj:`carta.image.Image` or ``None``
            The spatial reference, or ``None`` if there is none.
        """
        image_id = none_if_null(lambda: self.get_value("spatialReference", return_path="frameInfo.fileId"))
        return None if image_id is None else Image(self, image_id)

    @property
    def spectral_reference(self) -> Image | None:
        """The spectral reference image.

        Returns
        -------
        :obj:`carta.image.Image` or ``None``
            The spectral reference, or ``None`` if there is none.
        """
        image_id = none_if_null(lambda: self.get_value("spectralReference", return_path="frameInfo.fileId"))
        return None if image_id is None else Image(self, image_id)

    @property
    def raster_scaling_reference(self) -> Image | None:
        """The raster scaling reference image.

        Returns
        -------
        :obj:`carta.image.Image` or ``None``
            The raster scaling reference, or ``None`` if there is none.
        """
        image_id = none_if_null(lambda: self.get_value("rasterScalingReference", return_path="frameInfo.fileId"))
        return None if image_id is None else Image(self, image_id)

    def clear_spatial_reference(self) -> None:
        """Clear the spatial reference."""
        self.call_action("clearSpatialReference")

    def clear_spectral_reference(self) -> None:
        """Clear the spectral reference."""
        self.call_action("clearSpectralReference")

    def clear_raster_scaling_reference(self) -> None:
        """Clear the raster scaling reference."""
        self.call_action("clearRasterScalingReference")

    # VIEWER MODES

    @property
    def viewer_mode(self) -> PanelMode:
        """The panel mode of the image viewer.

        Returns
        -------
        a member of :obj:`carta.constants.PanelMode`
            The panel mode.
        """
        panel_mode = self.get_value("imageViewConfigStore.imagePanelMode")
        return PanelMode.SINGLE if panel_mode == GridMode.NONE else PanelMode.MULTIPLE

    @property
    def viewer_grid(self) -> tuple[int, int, GridMode]:
        """The grid of the image viewer in multiple-panel mode.

        The grid and the panel mode belong to the session, and a workspace saves them. A setting that the session has not set follows the user's preference. :obj:`carta.session.Session.set_viewer_grid` and :obj:`carta.session.Session.set_viewer_mode` set the session, and also keep the values as the user's preferences.

        Returns
        -------
        tuple of two integers and a member of :obj:`carta.constants.GridMode`
            The number of rows, the number of columns and the grid mode.
        """
        return (
            self.get_value("imageViewConfigStore.panelRows"),
            self.get_value("imageViewConfigStore.panelColumns"),
            GridMode(self.get_value("imageViewConfigStore.multiPanelMode")),
        )

    @validate(Constant(PanelMode))
    def set_viewer_mode(self, panel_mode: PanelMode) -> None:
        """
        Switch between single-panel mode and multiple-panel mode.

        Parameters
        ----------
        panel_mode : {0}
            The panel mode to adopt.
        """
        if panel_mode == PanelMode.SINGLE:
            multiple = False
        elif panel_mode == PanelMode.MULTIPLE:
            multiple = True
        self.call_action("imageViewConfigStore.setMultiPanelEnabled", multiple)

    def previous_page(self) -> None:
        """Go to previous page in viewer."""
        self.call_action("widgetsStore.onPreviousPageClick")

    def next_page(self) -> None:
        """Go to next page in viewer."""
        self.call_action("widgetsStore.onNextPageClick")

    @validate(Number(1, 10, step=1), Number(1, 10, step=1), Constant(GridMode, exclude=(GridMode.NONE,)))
    def set_viewer_grid(self, rows: int, columns: int, grid_mode: GridMode = GridMode.FIXED) -> None:
        """Set the number of rows and columns in the viewer grid.

        ``set_viewer_grid(rows=1, columns=2)`` shows two images side by side.

        Parameters
        ----------
        rows : {0}
            Number of rows.
        columns : {1}
            Number of columns.
        grid_mode : {2}
            The grid mode to adopt. The default is :obj:`carta.constants.GridMode.FIXED`.
        """
        self.call_action("imageViewConfigStore.setMultiPanelEnabled", True)
        self.call_action("imageViewConfigStore.setPanelRows", rows)
        self.call_action("imageViewConfigStore.setPanelColumns", columns)
        self.call_action("imageViewConfigStore.setMultiPanelMode", grid_mode)

    # STATE

    @validate(Boolean())
    def describe(self, details: bool = False) -> dict[str, Any]:
        """The current state of the session, in one dictionary.

        By default this is a summary: the open images and color blendings with their IDs, view indices, file names and whether they are active, and the properties of the viewer, such as ``"viewer_grid"`` and ``"cursor"``, and whether the backend is ``"read_only"``. Each image has its ``"num_regions"`` and the IDs of its ``"selected_regions"``, which the user or a script has selected. ``"widgets"`` has the type and the place of each open widget, and ``"animator"`` the state of :obj:`carta.session.Session.animator`. With *details*, each image and color blending is described in full, as by :obj:`carta.image.Image.describe` and :obj:`carta.color_blending.ColorBlending.describe`. The values are converted to plain JSON values in the same way.

        Unlike the properties, the references and the active view are given by IDs: ``"spatial_reference"``, ``"spectral_reference"`` and ``"raster_scaling_reference"`` are image IDs or ``None``, and ``"active_view"`` is ``None`` or a dictionary with one key, ``"image_id"``, ``"color_blending_id"`` or ``"pv_preview_id"`` (a PV preview, which has no wrapper object).

        The current directory is left out, because the backend has to be asked for it; use :obj:`carta.session.Session.pwd`. The WCS overlay, pixel grid and channel map settings and the images of the time series are also left out.

        This reads the summary, or the details of all the images, in four requests, and two more for each color blending with *details*. A view which is opened or closed between the requests can give a ``"view_index"`` of ``None``, or a :obj:`carta.util.CartaBadID` error for a color blending.

        Parameters
        ----------
        details : {0}
            Whether to describe each image and color blending in full. The default is ``False``.

        Returns
        -------
        dict
            The state of the session.
        """
        app = self._app_state()
        script_state = self._script_state(details)
        regions = script_state["regions"]
        if details:
            images = [
                {**Image._state(frame, app), **regions.get(frame["frameInfo.fileId"], {})}
                for frame in self._frame_states()
            ]
        else:
            images = [
                {
                    "image_id": frame["frameInfo.fileId"],
                    "view_index": app["view_indices"].get((ImageType.FRAME, frame["frameInfo.fileId"])),
                    "file_name": frame["frameInfo.fileInfo.name"],
                    "is_active": app["active_view"] == (ImageType.FRAME, frame["frameInfo.fileId"]),
                    **regions.get(frame["frameInfo.fileId"], {}),
                }
                for frame in self.get_value("frames", return_path=["frameInfo.fileId", "frameInfo.fileInfo.name"])
            ]

        blendings = self.get_value("imageViewConfigStore.colorBlendingImageMap", return_path=["id", "filename"])
        color_blendings = []
        for blending in sorted(blendings.values(), key=lambda value: value["id"]):
            if details:
                values, layers = ColorBlending(self, blending["id"])._values()
                color_blendings.append(ColorBlending._state(values, layers, app))
            else:
                color_blendings.append(
                    {
                        "color_blending_id": blending["id"],
                        "view_index": app["view_indices"].get((ImageType.COLOR_BLENDING, blending["id"])),
                        "file_name": blending["filename"],
                        "is_active": app["active_view"] == (ImageType.COLOR_BLENDING, blending["id"]),
                    }
                )

        active = app["active_view"]
        state = {
            "images": images,
            "color_blendings": color_blendings,
            "active_view": None if active is None else {_ACTIVE_VIEW_KEYS[active[0]]: active[1]},
            "spatial_reference": app["spatial_reference"],
            "spectral_reference": app["spectral_reference"],
            "raster_scaling_reference": app["raster_scaling_reference"],
            "viewer_mode": app["viewer_mode"],
            "viewer_grid": app["viewer_grid"],
            "cursor": app["cursor"],
            "view_size": app["view_size"],
            "device_pixel_ratio": app["device_pixel_ratio"],
            "read_only": app["read_only"],
            "widgets": script_state["widgets"],
            "animator": script_state["animator"],
        }
        return json_value(state)

    def _script_state(self, details):
        """Read the regions and the selection of the images by image ID, the widgets and the animator, in one request."""
        raw = self.call_action("scripting.getState", bool(details), response_expected=True)
        return _read(
            "session state",
            lambda raw: {
                "regions": {image["fileId"]: _regions_state(image) for image in raw["images"]},
                "widgets": [{"type": widget["type"], "place": widget["place"]} for widget in raw["widgets"]],
                "animator": dataclasses.asdict(AnimatorState._from_frontend(raw["animation"])),
            },
            raw,
        )

    def _frame_states(self, image_id=None):
        """Read the values which :obj:`carta.image.Image.describe` needs from one image, or from all images if *image_id* is ``None``.

        Returns a dictionary keyed by the frontend paths, or a list of them.
        """
        path = "frames" if image_id is None else f"frameMap[{image_id}]"
        try:
            return self.get_value(
                path,
                return_path=[
                    "frameInfo.fileId",
                    "frameInfo.fileInfo.name",
                    "frameInfo.directory",
                    "frameInfo.fileInfoExtended.width",
                    "frameInfo.fileInfoExtended.height",
                    "frameInfo.fileInfoExtended.depth",
                    "frameInfo.fileInfoExtended.stokes",
                    "frameInfo.fileInfoExtended.dimensions",
                    "requiredUnit",
                    "beamProperties.majorAxis?",
                    "beamProperties.minorAxis?",
                    "beamProperties.angle?",
                    "restFreqStore.restFreqInHz?",
                    "requiredChannel",
                    "requiredPolarization",
                    "polarizations",
                    "stokesNumbers",
                    "masks",
                    "spectralSystem",
                    "spectralType",
                    "spectralUnit",
                    "isValidWcs",
                    "isPVImage",
                    "center",
                    "zoomLevel",
                    "requiredFrameView",
                    "isOffsetCoord",
                    "offsetCenter?",
                    "spatialReference.zoomLevel?",
                    "spatialReference.frameInfo.fileId?",
                    "spectralReference.frameInfo.fileId?",
                    "rasterScalingReference.frameInfo.fileId?",
                    "renderConfig.colorMap",
                    "renderConfig.isInverted",
                    "renderConfig.numColors",
                    "renderConfig.scaling",
                    "renderConfig.alpha",
                    "renderConfig.gamma",
                    "renderConfig.scaleMinVal",
                    "renderConfig.scaleMaxVal",
                    "renderConfig.selectedPercentileVal",
                    "renderConfig.clipRule",
                    "renderConfig.clipRegionId",
                    "renderConfig.bias",
                    "renderConfig.contrast",
                    "renderConfig.isVisible",
                    "contourConfig.isEnabled",
                    "contourConfig.levels",
                    "contourConfig.smoothingMode",
                    "contourConfig.smoothingFactor",
                    "contourConfig.dashMode",
                    "contourConfig.thickness",
                    "contourConfig.isColormapEnabled",
                    "contourConfig.color",
                    "contourConfig.colormap",
                    "contourConfig.colormapBias",
                    "contourConfig.colormapContrast",
                    "contourConfig.isVisible",
                    "vectorOverlayConfig.isEnabled",
                    "vectorOverlayConfig.angularSource",
                    "vectorOverlayConfig.intensitySource",
                    "vectorOverlayConfig.pixelAveraging",
                    "vectorOverlayConfig.isFractionalIntensity",
                    "vectorOverlayConfig.isThresholdEnabled",
                    "vectorOverlayConfig.threshold",
                    "vectorOverlayConfig.thresholdOption",
                    "vectorOverlayConfig.isDebiasing",
                    "vectorOverlayConfig.qError",
                    "vectorOverlayConfig.uError",
                    "vectorOverlayConfig.intensityMin",
                    "vectorOverlayConfig.intensityMax",
                    "vectorOverlayConfig.lengthMin",
                    "vectorOverlayConfig.lengthMax",
                    "vectorOverlayConfig.rotationOffset",
                    "vectorOverlayConfig.thickness",
                    "vectorOverlayConfig.isColormapEnabled",
                    "vectorOverlayConfig.color",
                    "vectorOverlayConfig.colormap",
                    "vectorOverlayConfig.colormapBias",
                    "vectorOverlayConfig.colormapContrast",
                    "vectorOverlayConfig.isVisible",
                ],
            )
        except CartaActionFailed as e:
            if image_id is not None and e.frontend_message == f"Missing macro target: frameMap[{image_id}]":
                raise CartaBadID(f"No image with image_id={image_id} is open.") from e
            raise

    def _app_state(self):
        """Read the session-wide values which the ``describe`` methods need, in one request.

        Returns a dictionary with the active view as a tuple of its type and ID (or ``None``), the view index of each view keyed by the same tuple, the reference image IDs, and the values of the viewer properties.
        """
        values = self.get_value(
            "@app",
            return_path={
                "active_type": "activeImage.type?",
                "active_id": "activeImage.store.id?",
                "views": "imageViewConfigStore.imageListSummary",
                "spatial_reference": "spatialReference.frameInfo.fileId?",
                "spectral_reference": "spectralReference.frameInfo.fileId?",
                "raster_scaling_reference": "rasterScalingReference.frameInfo.fileId?",
                "panel_mode": "imageViewConfigStore.imagePanelMode",
                "rows": "imageViewConfigStore.panelRows",
                "columns": "imageViewConfigStore.panelColumns",
                "grid_mode": "imageViewConfigStore.multiPanelMode",
                "cursor": "activeFrame.cursorInfo.posImageSpace?",
                "view_width": "fullViewWidth",
                "view_height": "fullViewHeight",
                "pixel_ratio": "pixelRatio",
                "image_ratio": "imageRatio",
                "read_only": "isReadOnly",
            },
        )
        active_type = values["active_type"]
        cursor = values["cursor"]
        return {
            "active_view": None if active_type is None else (ImageType(active_type), values["active_id"]),
            "view_indices": {
                (ImageType(view["type"]), view["id"]): index for index, view in enumerate(values["views"])
            },
            "spatial_reference": values["spatial_reference"],
            "spectral_reference": values["spectral_reference"],
            "raster_scaling_reference": values["raster_scaling_reference"],
            "viewer_mode": PanelMode.SINGLE if values["panel_mode"] == GridMode.NONE else PanelMode.MULTIPLE,
            "viewer_grid": (values["rows"], values["columns"], GridMode(values["grid_mode"])),
            "cursor": None if cursor is None else (cursor["x"], cursor["y"]),
            "view_size": (values["view_width"], values["view_height"]),
            "device_pixel_ratio": values["pixel_ratio"] / values["image_ratio"],
            "read_only": bool(values["read_only"]),
        }

    # CURSOR

    @property
    def cursor(self) -> tuple[float, float] | None:
        """The cursor position on the active image.

        Returns
        -------
        tuple of two floats or None
            The cursor position, in image coordinates (pixels), or ``None`` if there is no active image. The frontend places the cursor at the center of an image when it is loaded.
        """
        position = none_if_null(lambda: self.get_value("activeFrame", return_path="cursorInfo.posImageSpace"))
        return None if position is None else (position["x"], position["y"])

    @validate(Number(), Number())
    def set_cursor(self, x: float, y: float) -> None:
        """Set the curson position.

        Parameters
        ----------
        x : {0}
            The X position.
        y : {1}
            The Y position.

        """
        self.call_action("activeFrame.setCursorPosition", Pt(x, y))

    # CATALOGS

    @overload
    def search_vizier_tables(
        self,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        keywords: str | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> list[VizierTable]: ...
    @overload
    def search_vizier_tables(
        self,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        keywords: str | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def search_vizier_tables(
        self,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        keywords: str | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> list[VizierTable] | ScriptingJob: ...

    @validate(RADIUS, NoneOr(CENTER), NoneOr(String()), NoneOr(String()), Boolean(), NoneOr(Number.POSITIVE))
    def search_vizier_tables(
        self,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        keywords: str | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> list[VizierTable] | ScriptingJob:
        """Find the VizieR tables which have sources in a circle, as the table search of the Online Catalog Query dialog does.

        The dialog is not opened or changed. Pass the names of the tables to :obj:`carta.catalog.ImageCatalogs.query` to load their sources.

        Parameters
        ----------
        radius : {0}
            The radius of the circle, in degrees, or as a string with a unit such as ``"3arcmin"``, or an astropy quantity.
        center : {1}
            The center of the circle, in J2000.
        object_name : {2}
            The name of an object whose position SIMBAD knows, such as ``"M17"``, as the center instead of *center*.
        keywords : {3}
            Words which the tables must match, such as ``"2MASS"``.
        wait : {4}
            Whether to wait for the tables. The default is ``True``.
        timeout : {5}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        list of :obj:`carta.catalog.VizierTable` or :obj:`carta.jobs.ScriptingJob`
            The tables if *wait* is ``True``, otherwise the job.

        Raises
        ------
        CartaValidationFailed
            If neither or both of *center* and *object_name* are given, if *object_name* is blank, if the declination of *center* is not from -90 to 90 degrees, or if the radius is not a positive finite angle.
        CartaActionFailed
            If the frontend cannot start the search, for example if the browser is offline.
        CartaJobFailed
            If the search fails, with the codes of :obj:`carta.catalog.ImageCatalogs.query`.
        CartaJobTimeout
            If the tables are not found after *timeout* seconds.
        """
        return _search_vizier_tables(self, radius, center, object_name, keywords, wait, timeout)

    # PROFILE SMOOTHING AND FITTING

    @validate(
        IterableOf(AnyParameter()),
        IterableOf(AnyParameter()),
        OneOf(*SMOOTHING_METHODS),
        NoneOr(Number(min=2, step=1)),
        NoneOr(Number(min=1)),
        NoneOr(Number(min=0, max=4, step=1)),
    )
    def smooth_profile(
        self,
        x: Sequence[float],
        y: Sequence[float | None],
        method: str,
        *,
        width: int | None = None,
        sigma: float | None = None,
        order: int | None = None,
    ) -> tuple[Any, Any]:
        """Smooth a profile, as the smoothing of the spectral profiler does.

        The frontend smooths the profile with the code of the GUI, so the result is the same as in the spectral profiler, but no widget is used or changed. :obj:`carta.results.SpectralProfile.smooth` smooths a spectral profile.

        Parameters
        ----------
        x : list or array of numbers
            The x values. They must all be finite.
        y : list or array of numbers
            The y values. NaN or ``None`` is a missing value.
        method : {2}
            The smoothing method.
        width : {3}
            The width in values, for the boxcar, hanning, decimation, binning and savitzky_golay methods. The hanning and savitzky_golay widths are odd, at least 3 and 5. The default is the default of the GUI: 2 for boxcar and binning, 3 for hanning and decimation, and 5 for savitzky_golay.
        sigma : {4}
            The standard deviation in values, for the gaussian method. The default is 1.
        order : {5}
            The order of the polynomial, for the savitzky_golay method, from 0 to 4. The default is 0.

        Returns
        -------
        tuple of two arrays
            The smoothed x and y, as numpy arrays if numpy is installed and as lists otherwise. Decimation and binning return fewer values.

        Raises
        ------
        CartaValidationFailed
            If x and y have different lengths, if an x value is missing, if a parameter does not belong to the method, if a number is not finite, or if CARTA refuses a setting, for example an even hanning width.
        """
        return _smooth(self, x, y, method, width, sigma, order)

    @validate(
        IterableOf(AnyParameter()),
        IterableOf(AnyParameter()),
        NoneOr(IterableOf(InstanceOf(Line), min_size=1)),
        OneOf(*FIT_FUNCTIONS),
        NoneOr(OneOf(*CONTINUA)),
        NoneOr(Number()),
        NoneOr(Number()),
        AnyParameter(),
        Boolean(),
        NoneOr(IterableOf(Number(), min_size=2, max_size=2)),
        String(),
        String(),
    )
    def fit_profile(
        self,
        x: Sequence[float],
        y: Sequence[float | None],
        components: Sequence[Line] | None = None,
        *,
        function: str = "gaussian",
        continuum: str | None = None,
        y_intercept: float | None = None,
        slope: float | None = None,
        fixed_continuum: Collection[str] = (),
        detect_continuum: bool = False,
        x_range: tuple[float, float] | None = None,
        x_unit: str = "",
        y_unit: str = "",
    ) -> ProfileFit:
        """Fit Gaussian or Lorentzian components, and a continuum, to a profile, as the fitting of the spectral profiler does.

        The frontend fits the profile with the code of the GUI, so the result is the same as in the spectral profiler, but no widget is used or changed. :obj:`carta.results.SpectralProfile.fit` fits a spectral profile.

        Parameters
        ----------
        x : list or array of numbers
            The x values. They must all be finite.
        y : list or array of numbers
            The y values. NaN or ``None`` is a missing value. As in the GUI, if the profile starts with *k* missing values, *k* values are left out at each end.
        components : {2}
            The initial values of the components, as :obj:`carta.profiles.Line` objects. By default the components and their initial values are detected automatically, as with the Auto detect button of the GUI.
        function : {3}
            The function of the components. The default is ``"gaussian"``.
        continuum : {4}
            The continuum, ``"constant"`` or ``"linear"``. By default the fit has no continuum, unless *detect_continuum* is set.
        y_intercept : {5}
            The initial continuum at x = 0. The default is 0.
        slope : {6}
            The initial slope of a linear continuum. The default is 0.
        fixed_continuum : collection of strings
            The continuum parameters which keep their initial values: ``"y_intercept"`` and ``"slope"``. With *detect_continuum*, they keep the detected values.
        detect_continuum : {8}
            Whether the automatic detection also detects the continuum: its order (none, constant or linear, as in *continuum* of the result) and its initial values, as with the Auto detect button of the GUI when it includes the continuum. It needs no *components*, and no *continuum*, *y_intercept* or *slope*. The default is ``False``.
        x_range : {9}
            The range of x values to fit, as ``(min, max)`` including both ends. Both ends must be finite. The default is the whole profile.
        x_unit : {10}
            The unit of x, for the units of the result and the log.
        y_unit : {11}
            The unit of y, for the units of the result and the log.

        Returns
        -------
        :obj:`carta.profiles.ProfileFit`
            The fitted components, the continuum, the model, the residual and the log.

        Raises
        ------
        CartaValidationFailed
            If the profile or the settings are not valid, for example if *x_range* has fewer than 3 values or if every value is fixed.
        CartaActionFailed
            If the frontend cannot fit, for example if the fit has more free parameters than values, or if the automatic detection finds no component.
        """
        settings = _fit_settings(
            components,
            function,
            continuum,
            y_intercept,
            slope,
            fixed_continuum,
            detect_continuum,
            x_range,
            x_unit,
            y_unit,
        )
        return _fit(self, x, y, settings)

    # LINE SEARCH

    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue],
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> LineList: ...
    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue],
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue],
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> LineList | ScriptingJob: ...

    @validate(
        IterableOf(PhysicalQuantity(FREQUENCY), min_size=2, max_size=2),
        NoneOr(Number()),
        NoneOr(Number(min=1, step=1)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def search_lines(
        self,
        frequency_range: tuple[PhysicalValue, PhysicalValue],
        *,
        intensity_limit: float | None = None,
        max_rows: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> LineList | ScriptingJob:
        """Search Splatalogue for the spectral lines in a range of rest frequencies.

        This is the search of the Spectral Line Query widget of the GUI, but the widget is not opened or changed. The frontend sends the query, so the browser which runs CARTA must be able to reach Splatalogue. :obj:`carta.image.Image.search_lines` searches the frequency range of an image.

        Parameters
        ----------
        frequency_range : {0}
            The lowest and the highest rest frequency, as numbers in Hz, strings with a unit such as ``"230.5 GHz"``, or astropy quantities. The range is at most 20 GHz wide.
        intensity_limit : {1}
            The lowest CDMS/JPL intensity, as log10(nm^2 MHz). By default lines of every intensity are listed, from every line list, as the Spectral Line Query widget does without a limit.
        max_rows : {2}
            The largest number of lines to return. The default is 10000. :obj:`carta.lines.LineList.truncated` says whether there were more.
        wait : {3}
            Whether to wait for the line list. The default is ``True``.
        timeout : {4}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.lines.LineList` or :obj:`carta.jobs.ScriptingJob`
            The lines if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns them.

        Raises
        ------
        CartaValidationFailed
            If the range is not valid or wider than 20 GHz, or if the intensity limit is not finite.
        CartaActionFailed
            If the frontend cannot start the search, for example if the browser is offline.
        CartaJobFailed
            If the search fails. The exception's ``reason`` is ``"offline"`` if the browser goes offline during the search, and ``"request_failed"`` if Splatalogue cannot be reached or refuses the query.
        CartaJobTimeout
            If the lines are not ready after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        low, high = (FREQUENCY.value_in_unit(f) for f in frequency_range)
        return _search(self, low, high, intensity_limit, max_rows, wait, timeout)

    # WIDGETS

    @validate()
    def widgets(self) -> list[Widget]:
        """Return the open widgets: those docked in the layout, and the floating ones.

        Returns
        -------
        list of :obj:`carta.widgets.Widget`
            The widgets.
        """
        items = self.call_action("scripting.listWidgets", response_expected=True)
        if not isinstance(items, list):
            raise CartaBadResponse(f"The frontend returned a list of widgets which cannot be read: {items!r}.")
        return [Widget._from_frontend(self, item) for item in items]

    @validate(String(), Boolean(), Boolean())
    def show_widget(self, widget_type: str, *, new: bool = False, floating: bool = False) -> Widget:
        """Show a widget, for example before a screenshot of the whole window.

        If a widget of this type is open, its tab is selected, or it is brought above the other floating widgets. Otherwise a widget is opened beside the image. :obj:`carta.widgets.Widget.move` puts it elsewhere.

        Parameters
        ----------
        widget_type : {0}
            The type, such as ``"spatial-profiler"``, ``"spectral-profiler"``, ``"histogram"`` or ``"animator"``. The error for an unknown type lists every type.
        new : {1}
            Whether to open another widget even if one of this type is open. The default is ``False``.
        floating : {2}
            Whether to open a new widget where the menu of the GUI opens it, above the layout, where it can cover the image. By default it is beside the image: a tab of the largest panel which has no image, or above the other panels if that panel is too small for it.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget.

        Raises
        ------
        CartaValidationFailed
            If CARTA cannot open a widget of this type.
        """
        raw = self.call_action(
            "scripting.showWidget",
            widget_type,
            {"isNew": bool(new), "isFloating": bool(floating)},
            response_expected=True,
        )
        return Widget._from_frontend(self, raw)

    # CHANGES

    @validate(String())
    def introduce(self, name: str) -> None:
        """Tell the user who uses the session, for example the name of an agent.

        While a script uses a session, the CARTA window shows a sign at the top right. A click on it shows this name and the last actions, and a button with which the user can stop the script. Then every request raises :obj:`carta.util.CartaStoppedByUser`.

        Parameters
        ----------
        name : {0}
            The name, such as ``"Claude"``. At most 40 characters are shown.
        """
        self.call_action("scripting.introduce", name)

    @validate(Number(0, step=1), NoneOr(OneOf(*SOURCES)), NoneOr(Number.POSITIVE))
    def changes(self, since: int = 0, *, source: str | None = None, timeout: float | None = None) -> SessionChanges:
        """Return what changed in the session, for example to find a region which the user has just drawn.

        CARTA starts to write down the changes with the first request of a script, so call this once before you ask the user to do something, and give the number of the latest change afterwards::

            start = session.changes().latest
            ...  # the user draws a region
            for change in session.changes(start, source="user", timeout=60):
                if change.event == "regionCreated":
                    region = image.regions.get(change.region_id)

        The zoom, the center of the view and the cursor are left out.

        Parameters
        ----------
        since : {0}
            Return the changes after this number. The default is all.
        source : {1}
            Return only the changes of the user, of scripts, or those which can be of either because a script was working. The default is all.
        timeout : {2}
            Wait up to this time, in seconds, if there is no such change yet. When the user drags something, this waits until it stands still. By default this does not wait.

        Returns
        -------
        :obj:`carta.changes.SessionChanges`
            The changes, which are empty if none came in time, and the number of the latest one.
        """
        options: dict[str, Any] = {}
        if source is not None:
            options["source"] = source
        if timeout is not None:
            options["waitMs"] = round(timeout * 1000)
        raw = self.call_action(
            "scripting.getChanges",
            int(since),
            options,
            response_expected=True,
            timeout=(timeout or 0) + self._default_timeout,
        )
        return SessionChanges._from_frontend(raw)

    @validate()
    def added(self) -> list[AddedObject]:
        """Return what scripts have added to this session and is still there: images, regions, contours, vector overlays, catalogs, color blendings and widgets.

        This has the objects of every script which has used the session since the page was loaded. Contours and vector overlays are listed only if the image had none before, and if the user has not changed them.

        Returns
        -------
        list of :obj:`carta.changes.AddedObject`
            The objects.
        """
        return _added_objects(self.call_action("scripting.listAdded", response_expected=True))

    @validate(NoneOr(IterableOf(OneOf(*KINDS), unordered=True)))
    def remove_added(self, kinds: Collection[str] | None = None) -> RemovedObjects:
        """Remove what scripts have added, for example when the user does not want the result.

        This leaves what belongs to the user: a region which the user has changed since, and an image on which the user has drawn a region, or which another image, a color blending or a catalog of the user needs. It does not put back settings which a script has changed, such as the channel or the colormap.

        Parameters
        ----------
        kinds : {0}
            Remove only these kinds. By default everything is removed, also the images which a script has opened.

        Returns
        -------
        :obj:`carta.changes.RemovedObjects`
            What was removed, and what is left with the reason.
        """
        names = None if kinds is None else [KINDS[kind] for kind in kinds]
        raw = self.call_action("scripting.removeAdded", names, response_expected=True)
        return _read(
            "list of removed objects",
            lambda raw: RemovedObjects(_added_objects(raw["removed"]), _added_objects(raw["kept"])),
            raw,
        )

    # SKY SURVEYS

    @overload
    def open_hips_image(
        self,
        survey: str,
        *,
        width: int,
        height: int,
        fov: PhysicalValue,
        object_name: str | None = None,
        center: Any = None,
        projection: HipsProjection = HipsProjection.TAN,
        coordinate_system: str = "icrs",
        rotation: PhysicalValue = 0,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> Image: ...

    @overload
    def open_hips_image(
        self,
        survey: str,
        *,
        width: int,
        height: int,
        fov: PhysicalValue,
        object_name: str | None = None,
        center: Any = None,
        projection: HipsProjection = HipsProjection.TAN,
        coordinate_system: str = "icrs",
        rotation: PhysicalValue = 0,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...

    @overload
    def open_hips_image(
        self,
        survey: str,
        *,
        width: int,
        height: int,
        fov: PhysicalValue,
        object_name: str | None = None,
        center: Any = None,
        projection: HipsProjection = HipsProjection.TAN,
        coordinate_system: str = "icrs",
        rotation: PhysicalValue = 0,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Image | ScriptingJob: ...

    @validate(
        String(),
        Number(1, step=1, enforced=False),
        Number(1, step=1, enforced=False),
        PhysicalQuantity(ANGLE),
        NoneOr(String()),
        NoneOr(CENTER),
        Constant(HipsProjection),
        OneOf("icrs", "galactic"),
        PhysicalQuantity(ANGLE),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def open_hips_image(
        self,
        survey: str,
        *,
        width: int,
        height: int,
        fov: PhysicalValue,
        object_name: str | None = None,
        center: Any = None,
        projection: HipsProjection = HipsProjection.TAN,
        coordinate_system: str = "icrs",
        rotation: PhysicalValue = 0,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Image | ScriptingJob:
        """Open an image of a sky survey (HiPS), and add it to the open images.

        This is the HiPS query of the Online Data Query dialog. The CARTA backend gets the image from the service hips2fits of the CDS, so it must be able to reach the internet. The new image becomes the active one.

        Parameters
        ----------
        survey : {0}
            The ID of the survey, such as ``"CDS/P/DSS2/red"``. The dialog and https://aladin.cds.unistra.fr/hips/list list the surveys. Only those with FITS files work.
        width : {1}
            The width in pixels, at least 5. The image can have 50 million pixels.
        height : {2}
            The height in pixels, at least 5.
        fov : {3}
            The size of the longer side on the sky, in degrees, or as a string with a unit such as ``"30arcmin"``, or an astropy quantity. At most 360 degrees.
        object_name : {4}
            The name of an object at the center, such as ``"M 51"``. The service looks up its position.
        center : {5}
            The center, instead of *object_name*.
        projection : {6}
            The projection. The default is :obj:`carta.constants.HipsProjection.TAN`.
        coordinate_system : {7}
            The system of the coordinates of the image. The default is ``"icrs"``. The *center* is in ICRS in both cases.
        rotation : {8}
            The rotation of the image, from 0 to 360 degrees. The default is 0.
        wait : {9}
            Whether to wait for the image. The default is ``True``.
        timeout : {10}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.image.Image` or :obj:`carta.jobs.ScriptingJob`
            The image if *wait* is ``True``, otherwise the job. Cancelling the job ends the download.

        Raises
        ------
        CartaValidationFailed
            If neither or both of *object_name* and *center* are given, or if a value is outside its limits.
        CartaActionFailed
            If a workspace is loading.
        CartaJobFailed
            If the service does not know the survey or the object, or cannot be reached. The message is that of the service.
        CartaJobTimeout
            If the image is not open after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = {
            "survey": survey,
            "width": int(width),
            "height": int(height),
            "fov": ANGLE.value_in_unit(fov),
            "projection": projection,
            "coordinateSystem": coordinate_system,
            "rotationAngle": ANGLE.value_in_unit(rotation),
            **_place(center, object_name),
        }
        state = self.call_action("scripting.startHipsImage", settings, response_expected=True)

        def convert(result: Any) -> Image:
            return _read("HiPS image", lambda result: Image(self, result["fileId"]), result)

        job = ScriptingJob(self, _scripting_job_id(state), "HiPS image", convert_result=convert, delete_when_done=True)
        return finish(job, wait, timeout)

    # LAYOUTS AND THEME

    @validate()
    def layouts(self) -> list[Layout]:
        """Return the layouts of the widgets: those of CARTA first, then those which the user has saved.

        Returns
        -------
        list of :obj:`carta.widgets.Layout`
            The layouts.
        """
        raw = self.call_action("scripting.listLayouts", response_expected=True)
        return Layout._list_from_frontend(raw)

    @validate(String())
    def apply_layout(self, name: str) -> None:
        """Apply a layout. It replaces every widget, also the floating ones.

        This does not change what is stored for the user. The preference ``"layout"`` is the layout with which CARTA starts.

        Parameters
        ----------
        name : {0}
            The name, such as ``"Cube View"``.

        Raises
        ------
        CartaValidationFailed
            If there is no such layout.
        """
        self.call_action("scripting.applyLayout", name)

    @validate(String(), Boolean())
    def save_layout(self, name: str, *, overwrite: bool = False) -> None:
        """Save the present layout of the widgets for the user, who keeps it after this session.

        Parameters
        ----------
        name : {0}
            The name. Most punctuation is not allowed.
        overwrite : {1}
            Whether to replace a saved layout with this name. The default is ``False``.

        Raises
        ------
        CartaValidationFailed
            If the name is not allowed, or if there is already a layout with this name and *overwrite* is ``False``.
        CartaActionFailed
            If the user has 10 saved layouts, if an image view is in a window of its own, or if the layout cannot be stored.
        """
        self.call_action("scripting.saveLayout", name, {"canOverwrite": bool(overwrite)})

    @validate(String())
    def delete_layout(self, name: str) -> None:
        """Delete a layout which the user has saved. This cannot be undone.

        Parameters
        ----------
        name : {0}
            The name.

        Raises
        ------
        CartaValidationFailed
            If there is no such layout, or if it is a layout of CARTA.
        CartaActionFailed
            If the layout cannot be deleted from the storage.
        """
        self.call_action("scripting.deleteLayout", name)

    @property
    def theme(self) -> Theme:
        """The theme of the CARTA window.

        Returns
        -------
        :obj:`carta.constants.Theme`
            The theme.
        """
        return Theme(self.preferences.get("theme"))

    @validate(Constant(Theme))
    def set_theme(self, theme: Theme) -> None:
        """Set the theme of the CARTA window.

        This is a preference which is stored for the user, so the theme stays after this session.

        Parameters
        ----------
        theme : {0}
            The theme.
        """
        self.preferences.set("theme", theme)

    # JAVASCRIPT

    @overload
    def execute_js(self, code: str, *, wait: Literal[True] = True, timeout: float | None = None) -> Any: ...

    @overload
    def execute_js(self, code: str, *, wait: Literal[False], timeout: float | None = None) -> ScriptingJob: ...

    @overload
    def execute_js(self, code: str, *, wait: bool = True, timeout: float | None = None) -> Any: ...

    @validate(String(), Boolean(), NoneOr(Number.POSITIVE))
    def execute_js(self, code: str, *, wait: bool = True, timeout: float | None = None) -> Any:
        """Run JavaScript in the CARTA window, as the Code Snippet dialog does.

        This is for features which carta-python does not have. It is not stable: the objects of the frontend, such as ``app``, can change in any version of CARTA. The user must first enable code snippets in the preferences of CARTA.

        Parameters
        ----------
        code : {0}
            The code. It can use ``await``, and ``return`` gives the result.
        wait : {1}
            Whether to wait until the code has run. The default is ``True``.
        timeout : {2}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        object or :obj:`carta.jobs.ScriptingJob`
            What the code returned, as JSON data, if *wait* is ``True``, otherwise the job. A number which is not finite becomes ``None``. Cancelling the job drops the result, but does not stop the code.

        Raises
        ------
        CartaValidationFailed
            If the code has a syntax error. Then nothing was run.
        CartaActionFailed
            If code snippets are not enabled.
        CartaJobFailed
            If the code throws an error (the exception's ``reason`` is ``"code_failed"``), or if it returns something which is not data, such as a store or a function (``"invalid_result"``).
        CartaJobTimeout
            If the code has not finished after *timeout* seconds. It goes on running.
        """
        state = self.call_action("scripting.startCode", code, response_expected=True)
        job = ScriptingJob(self, _scripting_job_id(state), "JavaScript", delete_when_done=True)
        return finish(job, wait, timeout)

    # WORKSPACES

    @property
    def read_only(self) -> bool:
        """Whether the backend runs in read-only mode.

        This is for information. In read-only mode the backend does not write files, but where workspaces are stored depends on the setup: a controller keeps them in its own database, which the read-only mode of the backend does not affect. So :obj:`carta.session.Session.save_workspace` does not refuse to save because of it; the storage decides, and an error says why if it refuses.

        Returns
        -------
        boolean
            Whether the backend is read-only.
        """
        return bool(self.get_value("isReadOnly"))

    @validate()
    def list_workspaces(self) -> list[WorkspaceInfo]:
        """Return the stored workspaces.

        Returns
        -------
        list of :obj:`carta.workspace.WorkspaceInfo`
            The name of each workspace and when it was saved.
        """
        items = self.call_action("scripting.listWorkspaces", response_expected=True)
        if not isinstance(items, list):
            raise CartaBadResponse(f"The frontend returned a list of workspaces which cannot be read: {items!r}.")
        return [WorkspaceInfo._from_frontend(item) for item in items]

    @validate(String(_WORKSPACE_NAME), Boolean())
    def save_workspace(self, name: str, *, overwrite: bool = False) -> list[WorkspaceIssue]:
        """Save the session as a workspace, which the GUI and scripts can open later.

        The workspace has a thumbnail of the whole window. The paths of the images are relative to the top-level folder of the backend, so the same files must be there when the workspace is opened.

        Parameters
        ----------
        name : {0}
            The name of the workspace. Spaces around it are removed.
        overwrite : {1}
            Whether to replace a stored workspace with this name, which can be one of the user. The default is ``False``.

        Returns
        -------
        list of :obj:`carta.workspace.WorkspaceIssue`
            The items which the workspace leaves out, such as an image which was made by a script and not saved to a file. The list is empty if the workspace has everything.

        Raises
        ------
        CartaValidationFailed
            If there is already a workspace with this name and *overwrite* is not set. The ``reason`` is ``"workspace_exists"``.
        CartaActionFailed
            If the workspace cannot be saved. The ``code`` of the exception is ``"ERROR_NO_PERMISSION"`` if the server keeps the user data of CARTA, such as workspaces, but does not accept changes to it, ``"ERROR_INVALID_REQUEST"`` if the GUI would not save now (for example while an animation runs or a file is still loading) or if a setting has a value which a workspace cannot have (the ``reason`` is then ``"invalid_workspace"``, and the message names the setting), or ``"ERROR_INTERNAL"`` if the storage refuses the workspace. The message says more. Whether the server accepts changes does not depend on :obj:`carta.session.Session.read_only`, which is about the files of the backend.
        """
        result = self.call_action(
            "scripting.saveWorkspace",
            name,
            {"canOverwrite": bool(overwrite)},
            response_expected=True,
            timeout=self.DRAW_TIMEOUT + self._default_timeout,
        )
        try:
            issues = result["issues"]
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned a saved workspace which cannot be read: {result!r}.") from e
        return _issues(issues)

    @validate(NoneOr(LocalPath()), Boolean(), Boolean())
    def export_workspace(
        self, path: str | os.PathLike[str] | None = None, *, thumbnail: bool = False, overwrite: bool = False
    ) -> dict[str, Any]:
        """Return the session as a workspace, without storing it.

        This also works if the server does not accept changes to stored workspaces. The workspace can be opened with :obj:`carta.session.Session.import_workspace`, also in another session or on another server, and can be kept in a JSON file, for example to reproduce a figure.

        If the workspace leaves out some items, such as an image which was made by a script and not saved to a file, a warning lists them.

        Parameters
        ----------
        path : {0}
            A JSON file to write the workspace to, on the computer where Python runs. By default nothing is written.
        thumbnail : {1}
            Whether to add a thumbnail of the whole window. The default is ``False``, because the thumbnail makes the workspace much larger.
        overwrite : {2}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        dict
            The workspace.

        Raises
        ------
        CartaValidationFailed
            If the file exists and *overwrite* is not set, or if its directory does not exist.
        CartaActionFailed
            If the GUI would not save now (the exception's ``reason`` is ``"save_blocked"``), for example while an animation runs or a file is still loading, or if a setting has a value which a workspace cannot have (``"invalid_workspace"``). The message says why.
        """
        if path is not None:
            path = os.fspath(path)
            _check_output_file(path, overwrite)
        result = self.call_action(
            "scripting.exportWorkspace",
            {"thumbnail": bool(thumbnail)},
            response_expected=True,
            timeout=self.DRAW_TIMEOUT + self._default_timeout,
        )
        try:
            workspace, issues = result["workspace"], _issues(result["issues"])
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned a workspace which cannot be read: {result!r}.") from e
        if path is not None:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(workspace, f, indent=2)
        if issues:
            items = "; ".join(str(issue) for issue in issues)
            warnings.warn(f"The workspace leaves out some items: {items}", stacklevel=3)
        return workspace

    @validate(String(_WORKSPACE_NAME))
    def share_workspace(self, name: str) -> str:
        """Share a stored workspace, and return a link which opens it.

        This does what the Share Workspace dialog of the GUI does. Anyone who can sign in to the same server can open the workspace with the link. CARTA cannot stop sharing it, except by deleting the workspace, so ask the owner of the session first. The link gives no access to the image files: the other person must be allowed to read them.

        This needs a server which keeps the workspaces of its users, such as one with the CARTA controller. Elsewhere, give the other person the file which :obj:`carta.session.Session.export_workspace` writes.

        Parameters
        ----------
        name : {0}
            The name of the workspace, as :obj:`carta.session.Session.save_workspace` stored it. Save the session first, because the link opens the stored workspace, not the session.

        Returns
        -------
        string
            The link.

        Raises
        ------
        CartaValidationFailed
            If there is no workspace with this name.
        CartaActionFailed
            If the workspaces are not kept by a server, or if the server does not share them. The ``reason`` of the exception is then ``"sharing_unavailable"``.
        """
        result = self.call_action("scripting.shareWorkspace", name, response_expected=True)
        return _read("link of a workspace", lambda result: str(result["url"]), result)

    @validate(String(_WORKSPACE_NAME))
    def delete_workspace(self, name: str) -> None:
        """Delete a stored workspace.

        Parameters
        ----------
        name : {0}
            The name of the workspace.

        Raises
        ------
        CartaActionFailed
            If the workspace cannot be deleted. The ``code`` of the exception is ``"ERROR_NOT_FOUND"`` if there is no workspace with this name, ``"ERROR_NO_PERMISSION"`` if the server keeps the user data of CARTA but does not accept changes to it (see :obj:`carta.session.Session.save_workspace`), or ``"ERROR_INTERNAL"`` if the storage refuses it.
        """
        self.call_action("scripting.deleteWorkspace", name)

    def _workspace_load_job(self, state: Any) -> ScriptingJob:
        return ScriptingJob(
            self,
            _scripting_job_id(state),
            "workspace load",
            convert_result=WorkspaceLoadResult._from_frontend,
            delete_when_done=True,
        )

    @overload
    def load_workspace(
        self, name: str, *, check_window_size: bool = False, wait: Literal[True] = True, timeout: float | None = None
    ) -> WorkspaceLoadResult: ...
    @overload
    def load_workspace(
        self, name: str, *, check_window_size: bool = False, wait: Literal[False], timeout: float | None = None
    ) -> ScriptingJob: ...
    @overload
    def load_workspace(
        self, name: str, *, check_window_size: bool = False, wait: bool = True, timeout: float | None = None
    ) -> WorkspaceLoadResult | ScriptingJob: ...

    @validate(String(_WORKSPACE_NAME), Boolean(), Boolean(), NoneOr(Number.POSITIVE))
    def load_workspace(
        self, name: str, *, check_window_size: bool = False, wait: bool = True, timeout: float | None = None
    ) -> WorkspaceLoadResult | ScriptingJob:
        """Open a stored workspace. It replaces everything in the session.

        Items which cannot be opened, such as an image whose file is missing or a setting with a value which is not valid, are skipped without asking, and the result lists them.

        Parameters
        ----------
        name : {0}
            The name of the workspace.
        check_window_size : {1}
            Whether the result reports that the browser window does not have the size which the workspace was saved in. The default is ``False``. The views of a headless browser can then look different from the saved ones.
        wait : {2}
            Whether to wait until the workspace is open. The default is ``True``.
        timeout : {3}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.workspace.WorkspaceLoadResult` or :obj:`carta.jobs.ScriptingJob`
            What was not restored, if *wait* is ``True``, otherwise the job, whose :obj:`carta.jobs.Job.wait` returns it. Cancelling the job leaves the session empty, unless the load had not changed it yet.

        Raises
        ------
        CartaActionFailed
            If the load cannot start. The ``code`` of the exception is ``"ERROR_NOT_FOUND"`` if there is no workspace with this name, ``"ERROR_UNSUPPORTED"`` if a newer version of CARTA saved it in a form which this version cannot read, or ``"ERROR_INVALID_REQUEST"`` if the workspace is not valid or if another workspace is loading.
        CartaJobFailed
            If the load fails, or another workspace load starts.
        CartaJobTimeout
            If the workspace is not open after *timeout* seconds. The job is not cancelled; it is the ``job`` attribute of the exception.
        """
        settings = {"checkWindowSize": True} if check_window_size else {}
        state = self.call_action("scripting.startLoadWorkspace", name, settings, response_expected=True)
        return finish(self._workspace_load_job(state), wait, timeout)

    @overload
    def import_workspace(
        self,
        workspace: dict[str, Any] | str | os.PathLike[str],
        *,
        check_window_size: bool = False,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> WorkspaceLoadResult: ...
    @overload
    def import_workspace(
        self,
        workspace: dict[str, Any] | str | os.PathLike[str],
        *,
        check_window_size: bool = False,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def import_workspace(
        self,
        workspace: dict[str, Any] | str | os.PathLike[str],
        *,
        check_window_size: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> WorkspaceLoadResult | ScriptingJob: ...

    @validate(Union(InstanceOf(dict), LocalPath()), Boolean(), Boolean(), NoneOr(Number.POSITIVE))
    def import_workspace(
        self,
        workspace: dict[str, Any] | str | os.PathLike[str],
        *,
        check_window_size: bool = False,
        wait: bool = True,
        timeout: float | None = None,
    ) -> WorkspaceLoadResult | ScriptingJob:
        """Open a workspace which is not stored, such as one which :obj:`carta.session.Session.export_workspace` returned. It replaces everything in the session.

        The workspace is checked and upgraded in the same way as a stored workspace. It has no stored name, so the GUI cannot save changes back to it.

        Parameters
        ----------
        workspace : {0}
            The workspace, or a JSON file with the workspace on the computer where Python runs.
        check_window_size : {1}
            See :obj:`carta.session.Session.load_workspace`.
        wait : {2}
            Whether to wait until the workspace is open. The default is ``True``.
        timeout : {3}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.workspace.WorkspaceLoadResult` or :obj:`carta.jobs.ScriptingJob`
            See :obj:`carta.session.Session.load_workspace`.

        Raises
        ------
        FileNotFoundError
            If *workspace* is a file which does not exist. Other errors in reading the file are also raised as :obj:`OSError`.
        CartaValidationFailed
            If *workspace* is not a valid workspace, or a file which is not JSON, or whose JSON is not an object.
        CartaActionFailed
            If the load cannot start. See :obj:`carta.session.Session.load_workspace`.
        CartaJobFailed
            If the load fails, or another workspace load starts.
        CartaJobTimeout
            If the workspace is not open after *timeout* seconds.
        """
        if not isinstance(workspace, dict):
            path = os.fspath(workspace)
            with open(path, encoding="utf-8") as f:
                try:
                    workspace = json.load(f)
                except ValueError as e:
                    raise CartaValidationFailed(f"The file {path!r} is not a JSON file: {e}") from e
            if not isinstance(workspace, dict):
                raise CartaValidationFailed(f"The file {path!r} does not hold a workspace: it is not a JSON object.")
        settings = {"checkWindowSize": True} if check_window_size else {}
        state = self.call_action("scripting.startImportWorkspace", workspace, settings, response_expected=True)
        return finish(self._workspace_load_job(state), wait, timeout)

    # ALERTS

    @validate(NoneOr(Number.ID))
    def alerts(self, after_id: int | None = None) -> list[Alert]:
        """Return the alerts and notifications of the frontend.

        CARTA reports many problems, such as a file which cannot be opened, in an alert dialog or a notification. A script can read them here, also when they are not shown (see :obj:`carta.session.Session.set_alerts_shown`). The frontend keeps the latest 200.

        Parameters
        ----------
        after_id : {0}
            Return the alerts with a larger ID than this. By default the alerts since the previous call are returned.

            The frontend keeps one "previous call" pointer for the session, which every call moves to the latest alert, also a call with *after_id*. So alerts which a large *after_id* skips are not returned by the next call without it. Every client of the session, such as another script, shares the pointer.

        Returns
        -------
        list of :obj:`carta.alerts.Alert`
            The alerts, oldest first.
        """
        options = {} if after_id is None else {"afterId": after_id}
        result = self.call_action("scripting.alerts", options, response_expected=True)
        try:
            notices = list(result["notices"])
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned alerts which cannot be read: {result!r}.") from e
        return [Alert._from_frontend(notice) for notice in notices]

    @validate(Boolean())
    def set_alerts_shown(self, shown: bool) -> None:
        """Set whether the frontend shows alert dialogs.

        While alerts are not shown, they are only recorded for :obj:`carta.session.Session.alerts`, and an alert which asks a question is answered at once, so that nothing waits for a click. Most questions, such as whether to delete or replace something, are answered "No". A question whose "No" would undo what a script asked for is answered "Yes": this is the question whether to keep waiting when the channel map takes long to update. Notifications are still shown. A session in a headless browser which carta-python started does not show alerts, because nobody could close them.

        Parameters
        ----------
        shown : {0}
            Whether to show alert dialogs.
        """
        # The frontend compares the value with true, so 1 must be sent as a boolean.
        shown = bool(shown)
        self.call_action("scripting.setAlertsShown", shown)
        self._alerts_shown = shown

    @contextmanager
    def alerts_hidden(self) -> Iterator[None]:
        """Turn the alert dialogs off while a block of code runs, and back to the previous state afterwards.

        Use this in a session which a person also uses, so that the dialogs come back when the script ends, also if it fails. The frontend cannot tell when a script stops, so a dialog which :obj:`carta.session.Session.set_alerts_shown` turned off stays off until it is turned on again.

        The frontend cannot report whether it shows the dialogs, so this object remembers the last state which it set. The dialogs are turned on again only if they were on before the block: not in a headless browser which carta-python started, not after ``set_alerts_shown(False)``, and not at the end of a block inside another one. A session starts with the dialogs on, unless the headless browser turned them off, so a change made by another script in the same browser is not known.

        Read the alerts of the block with :obj:`carta.session.Session.alerts`.

        Examples
        --------
        .. code-block:: python

            with session.alerts_hidden():
                session.open_image("cube.fits", append=True)
            errors = [alert for alert in session.alerts() if alert.level == "error"]
        """
        shown = self._alerts_shown
        self.set_alerts_shown(False)
        try:
            yield
        finally:
            if shown:
                self.set_alerts_shown(True)

    def _hide_alerts_in_headless_browser(self, browser: Browser | None) -> None:
        """Turn the alert dialogs off if *browser* is headless, since nobody could close them there."""
        if not getattr(browser, "headless", False):
            return
        try:
            self.set_alerts_shown(False)
        except CartaActionFailed as e:
            logger.debug(f"Could not turn the alert dialogs off: {e}")

    def _wait_for_drawn(self, strict: bool = False) -> None:
        """Wait until everything in the image view is drawn, before an export.

        If not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds, this warns, or raises :obj:`carta.util.CartaTimeout` if *strict* is set. A reply which cannot be read raises :obj:`carta.util.CartaBadResponse`.
        """
        state = self.call_action(
            "scripting.waitForDrawn",
            {"timeoutMs": int(self.DRAW_TIMEOUT * 1000)},
            response_expected=True,
            timeout=self.DRAW_TIMEOUT + self._default_timeout,
        )
        if not isinstance(state, dict) or not isinstance(state.get("isComplete"), bool):
            raise CartaBadResponse(f"The frontend returned a drawing state which cannot be read: {state!r}.")
        if state["isComplete"]:
            return
        self._report_not_drawn(state.get("pending") or [], strict)

    def _report_not_drawn(self, pending: list[Any], strict: bool) -> None:
        """Warn, or raise :obj:`carta.util.CartaTimeout` if *strict* is set, that not everything was drawn."""
        pending = ", ".join(str(item) for item in pending) or "unknown"
        message = (
            f"Not everything was drawn after {self.DRAW_TIMEOUT} seconds, so the image may be incomplete. "
            f"The frontend was still waiting for: {pending}."
        )
        if strict:
            raise CartaTimeout(message)
        warnings.warn(message, stacklevel=_warning_stacklevel())

    # SAVE IMAGE

    @validate(
        NoneOr(LocalPath()),
        Boolean(),
        Number(min=0, step=1),
        OneOf("png", "jpeg"),
        NoneOr(Number(min=0, max=1)),
        Boolean(),
        Boolean(),
        Boolean(),
    )
    def screenshot(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        whole_window: bool = False,
        max_width: int = 1024,
        format: str = "png",
        quality: float | None = None,
        keep_overlays: bool = False,
        strict: bool = False,
        overwrite: bool = False,
    ) -> bytes:
        """Take a screenshot of the image viewer or of the whole window, as a person sees it.

        Unlike :obj:`carta.session.Session.export_png`, which draws the active view again for a figure, this shows the widgets around the images too, such as the colorbar, and with *whole_window* the docked widgets and dialogs. It is meant for checking what the GUI shows, for example by an agent; use :obj:`carta.session.Session.export_png` for figures. It works in every kind of session, also one attached to the user's own browser or the desktop app.

        The frontend first waits until everything in the image view is drawn, as an export does.

        Parameters
        ----------
        path : {0}
            A file to write the image to, on the computer where Python runs. By default nothing is written.
        whole_window : {1}
            Whether to take the whole window instead of the image viewer. The default is ``False``.
        max_width : {2}
            The width of the image, in pixels. ``0`` keeps the size on the screen. The default is ``1024``.
        format : {3}
            The image format. The default is ``"png"``.
        quality : {4}
            The JPEG quality, from 0 to 1. The default is ``0.92``.
        keep_overlays : {5}
            Whether to keep all dialogs, alerts, popovers and notifications. The default is ``False``, which leaves out the ones that a workspace would not keep open.
        strict : {6}
            Raise an error, instead of giving a warning, if not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds.
        overwrite : {7}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        bytes
            The image.

        Raises
        ------
        CartaValidationFailed
            If the file exists and *overwrite* is not set, or if its directory does not exist.
        CartaActionFailed
            If the browser cannot take the screenshot.
        CartaTimeout
            If *strict* is set and not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds.
        """
        if path is not None:
            path = os.fspath(path)
            _check_output_file(path, overwrite)
        options: dict[str, Any] = {
            "wholeApp": bool(whole_window),
            "maxWidth": max_width,
            "format": format,
            "keepOverlays": bool(keep_overlays),
            "timeoutMs": int(self.DRAW_TIMEOUT * 1000),
        }
        if quality is not None:
            options["quality"] = quality
        result = self.call_action(
            "scripting.screenshot",
            options,
            response_expected=True,
            timeout=self.DRAW_TIMEOUT + 2 * self._default_timeout,
        )
        try:
            data_url, pending = result["dataUrl"], result.get("pending") or []
            data = base64.b64decode(data_url.split(",", 1)[1])
        except (KeyError, TypeError, AttributeError, IndexError, ValueError) as e:
            raise CartaBadResponse("The frontend returned a screenshot which cannot be read.") from e
        # Raise before the file is written, but warn after it, so that a warning which is turned into an error does not lose the image.
        if pending and strict:
            self._report_not_drawn(pending, True)
        if path is not None:
            with open(path, "wb") as f:
                f.write(data)
        if pending and not strict:
            self._report_not_drawn(pending, False)
        return data

    @validate(NoneOr(Color()))
    def rendered_view_url(self, background_color: str | None = None) -> str:
        """Get a data URL of the rendered active view.

        Parameters
        ----------
        background_color : {0}
            The background color. By default the background will be transparent.

        Returns
        -------
        string
            A data URL for the rendered image in PNG format, base64-encoded.

        """
        args = ["getImageDataUrl"]
        if background_color:
            args.append(background_color)
        # The overlays leave no room for the cursor information, which is not in the picture.
        self.call_action("setIsExportingImage", True)
        try:
            self._wait_for_drawn()
            return self.call_action(*args, response_expected=True)
        finally:
            self.call_action("setIsExportingImage", False)

    @validate(NoneOr(Color()))
    def rendered_view_data(self, background_color: str | None = None) -> bytes:
        """Get the decoded data of the rendered active view.

        Parameters
        ----------
        background_color : {0}
            The background color. By default the background will be transparent.

        Returns
        -------
        bytes
            The decoded PNG image data.

        Raises
        ------
        CartaValidationFailed
            If there is no active view, or if the browser could not create the image because it would be too large.
        CartaBadResponse
            If the frontend returned image data which is not a PNG image.
        """
        return _png_from_data_url(self.rendered_view_url(background_color))

    @deprecated("Session.save_rendered_view() is deprecated; use Session.export_png() instead.")
    @validate(String(), NoneOr(Color()))
    def save_rendered_view(self, file_name: str, background_color: str | None = None) -> None:
        """Save the decoded data of the rendered active view to a file.

        This method is deprecated and will be removed in 3.0. Use :obj:`carta.session.Session.export_png`, which also sets the size, the resolution scale and the DPI of the image.

        Parameters
        ----------
        file_name : {0}
            The name of the file.
        background_color : {1}
            The background color. By default the background will be transparent.
        """
        with open(file_name, "wb") as f:
            f.write(self.rendered_view_data(background_color))

    @property
    def view_size(self) -> tuple[float, float]:
        """The size of the image view, in browser pixels (CSS pixels).

        The exported image is this size multiplied by the device pixel ratio and the resolution scale.

        Returns
        -------
        float
            The width.
        float
            The height.
        """
        return self.get_value("fullViewWidth"), self.get_value("fullViewHeight")

    @validate(Number.POSITIVE, Number.POSITIVE)
    def set_view_size(self, width: float, height: float) -> None:
        """Set the size of the image view.

        This replaces ``session.wcs.set_view_area``. In a session attached to the user's browser, the size is overwritten when the browser window is resized.

        Parameters
        ----------
        width : {0}
            The width, in browser pixels (CSS pixels): output pixels divided by the device pixel ratio.
        height : {1}
            The height, in browser pixels (CSS pixels).
        """
        self.call_action("setImageViewDimensions", width, height)

    @property
    def device_pixel_ratio(self) -> float:
        """The device pixel ratio of the browser.

        In a headless :obj:`carta.browser.Chrome` browser this is ``1`` by default. On a high-resolution screen it is usually ``2``.

        Returns
        -------
        float
            The device pixel ratio.
        """
        return self.get_value("pixelRatio") / self.get_value("imageRatio")

    @validate(
        LocalPath(),
        Number(min=1, max=10, step=1),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number.POSITIVE),
        NoneOr(Number.POSITIVE),
        NoneOr(Number.POSITIVE),
        NoneOr(Color()),
        Boolean(),
        Boolean(),
    )
    def export_png(
        self,
        path: str | os.PathLike[str],
        *,
        scale: int = 1,
        width: int | None = None,
        height: int | None = None,
        width_cm: float | None = None,
        height_cm: float | None = None,
        dpi: float | None = None,
        background: str | None = None,
        strict: bool = False,
        overwrite: bool = False,
    ) -> ExportResult:
        """Export the active view as a PNG file.

        The image has the size of the image view times the device pixel ratio times *scale*. *scale* works like the resolution options of the GUI's export: the frontend draws the view again at a higher resolution, so text and lines stay sharp. Give *width* and *height* (or *width_cm* and *height_cm* with *dpi*) to set the size of the image instead; the view size is then chosen for the requested size, and the zoom is changed with it, so that the image shows the same field as the view. If the new view has a different aspect ratio, the whole field stays visible and more is shown along the other axis. The zoom is restored afterwards.

        Text and line widths are fixed in browser pixels, so they look smaller in a larger view. For example, 8.5 cm at 300 dpi is 1004 pixels wide. With ``scale=1`` the view is 1004 browser pixels wide and the text is small in print; with ``scale=2`` the view is 502 browser pixels wide and the text is twice as large relative to the figure. Choose *scale* for the text size you want.

        The view size, the resolution scale and the export state of the frontend are restored afterwards, also when the export fails.

        Parameters
        ----------
        path : {0}
            The file to write, on the computer where Python runs, as a string or a path object.
        scale : {1}
            The resolution scale. The default is ``1``.
        width : {2}
            The width of the image, in pixels. If only one of *width* and *height* is given, the other follows the current aspect ratio of the view. The view size is rounded to whole browser pixels, so the image can be a few pixels smaller or larger when *width* is not a multiple of the device pixel ratio times *scale*; the result gives the size which was written. In a session attached to the user's browser or the desktop app, the view is not resized, so *width* and *height* are refused; use *scale*.
        height : {3}
            The height of the image, in pixels.
        width_cm : {4}
            The physical width of the image, in centimetres. This needs *dpi*, and cannot be combined with *width*.
        height_cm : {5}
            The physical height of the image, in centimetres. This needs *dpi*, and cannot be combined with *height*.
        dpi : {6}
            The resolution to write into the file, in dots per inch, so that journals and other programs show the image at the intended physical size.
        background : {7}
            The background color. By default the background is transparent.
        strict : {8}
            Raise an error, instead of giving a warning, if the frontend lowers the scale because the canvas would be too large, or if not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds.
        overwrite : {9}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        :obj:`carta.export.ExportResult`
            The path, the size in pixels, the device pixel ratio, the scale which was used, and the DPI.

        Raises
        ------
        CartaValidationFailed
            If the size parameters cannot be combined, if the file exists and *overwrite* is not set, if the directory of *path* does not exist, if the view would be smaller than one browser pixel or larger than the browser can draw, if the view has no room for the image inside the margins for the labels and the colorbar, if the browser could not create the image, if *width* or *height* is given in an attached session, or if *strict* is set and the frontend lowered the scale.
        CartaBadResponse
            If the frontend returned image data which is not a PNG image.
        """
        path = os.fspath(path)
        _check_output_file(path, overwrite)
        width, height = self._export_size(width, height, width_cm, height_cm, dpi)
        with self._export_view(scale, width, height) as device_pixel_ratio:
            return self._export_view_png(path, scale, dpi, background, strict, device_pixel_ratio)

    @validate(
        LocalPath(),
        Number(min=1, max=10, step=1),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Color()),
        Boolean(),
        Boolean(),
    )
    def export_svg(
        self,
        path: str | os.PathLike[str],
        *,
        scale: int = 1,
        width: int | None = None,
        height: int | None = None,
        background: str | None = None,
        strict: bool = False,
        overwrite: bool = False,
    ) -> ExportResult:
        """Export the active view as an SVG file.

        The axes, labels, contours, vectors, regions and catalogs are vector graphics, which stay sharp at every size and can be edited, for example with Inkscape. The image itself is a raster image inside the file; make it finer with *scale*. Many contours or sources make a large file; then use :obj:`carta.session.Session.export_png`.

        Parameters
        ----------
        path : {0}
            The file to write, on the computer where Python runs, as a string or a path object.
        scale : {1}
            The resolution scale of the raster image inside the file. The default is ``1``. The size of the drawing grows with it.
        width : {2}
            The width of the view, in pixels, as in :obj:`carta.session.Session.export_png`. It is refused in a session attached to the user's browser or the desktop app.
        height : {3}
            The height of the view, in pixels.
        background : {4}
            The background color. By default the background is transparent.
        strict : {5}
            Raise an error, instead of giving a warning, if the frontend lowers the scale, or if not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds.
        overwrite : {6}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        :obj:`carta.export.ExportResult`
            The path, the size in pixels, the device pixel ratio, and the scale which was used.

        Raises
        ------
        CartaValidationFailed
            If no image is active, if the file exists and *overwrite* is not set, if the directory of *path* does not exist, if *width* or *height* cannot be used, or if *strict* is set and the frontend lowered the scale.
        CartaBadResponse
            If the frontend returned something else than an SVG file.
        """
        return self._export_vector("svg", path, scale, width, height, background, strict, overwrite)

    @validate(
        LocalPath(),
        Number(min=1, max=10, step=1),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(Color()),
        Boolean(),
        Boolean(),
    )
    def export_pdf(
        self,
        path: str | os.PathLike[str],
        *,
        scale: int = 1,
        width: int | None = None,
        height: int | None = None,
        background: str | None = None,
        strict: bool = False,
        overwrite: bool = False,
    ) -> ExportResult:
        """Export the active view as a PDF file.

        The axes, labels, contours, vectors, regions and catalogs are vector graphics, as with :obj:`carta.session.Session.export_svg`, and the text can be searched. The image itself is a raster image inside the file; make it finer with *scale*. Set the size of the figure in the document which uses it, for example with ``\\includegraphics[width=\\columnwidth]`` in LaTeX.

        Parameters
        ----------
        path : {0}
            The file to write, on the computer where Python runs, as a string or a path object.
        scale : {1}
            The resolution scale of the raster image inside the file. The default is ``1``. The size of the page grows with it.
        width : {2}
            The width of the view, in pixels, as in :obj:`carta.session.Session.export_png`. It is refused in a session attached to the user's browser or the desktop app.
        height : {3}
            The height of the view, in pixels.
        background : {4}
            The background color. By default the background is transparent.
        strict : {5}
            Raise an error, instead of giving a warning, if the frontend lowers the scale, or if not everything is drawn after :obj:`carta.session.Session.DRAW_TIMEOUT` seconds.
        overwrite : {6}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        :obj:`carta.export.ExportResult`
            The path, the size in pixels, the device pixel ratio, and the scale which was used.

        Raises
        ------
        CartaValidationFailed
            If no image is active, if the file exists and *overwrite* is not set, if the directory of *path* does not exist, if *width* or *height* cannot be used, or if *strict* is set and the frontend lowered the scale.
        CartaBadResponse
            If the frontend returned something else than a PDF file.
        """
        return self._export_vector("pdf", path, scale, width, height, background, strict, overwrite)

    def _export_size(self, width, height, width_cm, height_cm, dpi):
        """Check the size parameters of an export, and return the width and height in pixels, or ``None``."""
        if width_cm is not None or height_cm is not None:
            if dpi is None:
                raise CartaValidationFailed("width_cm and height_cm need dpi, to convert centimetres to pixels.")
            if (width_cm is not None and width is not None) or (height_cm is not None and height is not None):
                raise CartaValidationFailed(
                    "Give the width (or the height) either in pixels or in centimetres, not both."
                )
            if width_cm is not None:
                width = pixels_from_cm(width_cm, dpi)
            if height_cm is not None:
                height = pixels_from_cm(height_cm, dpi)
            if (width is not None and width < 1) or (height is not None and height < 1):
                raise CartaValidationFailed("The physical size is less than one pixel at this dpi.")
        if (width is not None or height is not None) and self._browser is None:
            raise CartaValidationFailed(
                "This session is attached to a browser or desktop app which carta-python did not start, so the view is not resized. "
                "Leave out width and height, and use scale to change the resolution."
            )
        return width, height

    @contextmanager
    def _export_view(self, scale, width=None, height=None):
        """Prepare the image view for one or more exports, and restore it afterwards, also when an export fails.

        This sets the resolution scale and, if *width* or *height* is given, the view size and the zooms. It yields the device pixel ratio.
        """
        resize = width is not None or height is not None
        original_ratio = self.get_value("imageRatio")
        device_pixel_ratio = self.get_value("pixelRatio") / original_ratio
        original_size = self.view_size if resize else None
        zooms = []
        if resize:
            view_width, view_height = original_size
            if width is not None:
                new_width = width / (device_pixel_ratio * scale)
            if height is not None:
                new_height = height / (device_pixel_ratio * scale)
            if width is None:
                new_width = view_width * new_height / view_height
            if height is None:
                new_height = view_height * new_width / view_width
            # The frontend draws whole browser pixels; a fractional view size leaves an undrawn strip at the edge.
            new_width, new_height = round(new_width), round(new_height)
            if new_width < 1 or new_height < 1:
                raise CartaValidationFailed(
                    f"The view would be smaller than one browser pixel ({new_width} x {new_height}). Use a larger size or a smaller scale."
                )
            self._check_canvas_limit(max(new_width, new_height) * device_pixel_ratio)
            # The frontend keeps the zoom when the view is resized, which would crop or widen the field of view.
            # The zoom of every image which is not spatially matched to another is scaled, so that the field stays the same.
            images = self.images()
            matched = set()
            for image in images:
                # The IDs of the images which are spatially matched to this one and follow its zoom.
                matched.update(image.get_value("secondarySpatialImages", return_path="frameInfo.fileId"))
            zooms = [(image, _get_zoom(image)) for image in images if image.image_id not in matched]
            # The area in which images are drawn has the same size for every image.
            render_size = _render_size(zooms[0][0]) if zooms else None
            if render_size is not None and min(render_size) <= 1:
                raise CartaValidationFailed(
                    "The image view has no room for the image inside the margins for the labels and the colorbar, "
                    "so its field cannot be kept. Make the view larger with set_view_size first."
                )

        try:
            if resize:
                self.call_action("setImageViewDimensions", new_width, new_height)
                if zooms:
                    # The image is drawn inside the margins for the labels and the colorbar. The margins can change
                    # with the view size, so the area is read again after the resize.
                    new_render_size = _render_size(zooms[0][0])
                    if min(new_render_size) <= 1:
                        raise CartaValidationFailed(
                            f"The view of {new_width} x {new_height} browser pixels has no room for the image inside the margins "
                            "for the labels and the colorbar. Use a larger size or a smaller scale."
                        )
                    ratio = min(new / old for new, old in zip(new_render_size, render_size))
                    for image, zoom in zooms:
                        _set_zoom(image, zoom, ratio)

            self.call_action("setIsExportingImage", True)
            self.call_action("setImageRatio", scale)
            yield device_pixel_ratio
        finally:
            self._restore_export_state(original_ratio, original_size, zooms)

    def _export_view_png(self, path, scale, dpi, background, strict, device_pixel_ratio):
        """Write the active view, in a view prepared by :obj:`_export_view`, to a PNG file."""
        self._wait_for_drawn(strict)
        used_scale = self.get_value("imageRatio")
        args = ["getImageDataUrl"]
        if background:
            args.append(background)
        data = _png_from_data_url(self.call_action(*args, response_expected=True))
        if dpi is not None:
            data = png_with_dpi(data, dpi)
        image_width, image_height = png_size(data)
        self._check_scale(scale, used_scale, image_width, image_height, strict)

        with open(path, "wb") as f:
            f.write(data)

        return ExportResult(path, image_width, image_height, device_pixel_ratio, used_scale, dpi)

    @staticmethod
    def _check_scale(scale, used_scale, image_width, image_height, strict):
        """Warn, or raise an error if *strict* is set, when the frontend has lowered the scale of an export."""
        if used_scale != scale:
            message = (
                f"The frontend lowered the resolution scale from {scale} to {used_scale}, because the canvas would have been too large. "
                f"The image is {image_width} x {image_height} pixels. Use a smaller scale or size."
            )
            if strict:
                raise CartaValidationFailed(message)
            warnings.warn(message, stacklevel=_warning_stacklevel())

    def _export_vector(self, format, path, scale, width, height, background, strict, overwrite):
        """Write the active view to an SVG or PDF file. See :obj:`export_svg` and :obj:`export_pdf`."""
        path = os.fspath(path)
        _check_output_file(path, overwrite)
        width, height = self._export_size(width, height, None, None, None)
        with self._export_view(scale, width, height) as device_pixel_ratio:
            self._wait_for_drawn(strict)
            used_scale = self.get_value("imageRatio")
            args = [format] if background is None else [format, background]
            try:
                image = self.call_action(
                    "scripting.getVectorImage",
                    *args,
                    response_expected=True,
                    timeout=max(self.default_timeout, self.DRAW_TIMEOUT),
                )
            except CartaActionFailed as e:
                if e.reason == "image_not_open":
                    raise CartaValidationFailed(
                        "There is no active image in the image view, so nothing can be exported.", reason=e.reason
                    ) from e
                raise
            data, image_width, image_height = _read(
                "vector image",
                lambda image: (_vector_data(format, image["data"]), image["width"], image["height"]),
                image,
            )
            self._check_scale(scale, used_scale, image_width, image_height, strict)
            with open(path, "wb") as f:
                f.write(data)
            return ExportResult(path, image_width, image_height, device_pixel_ratio, used_scale)

    def _check_canvas_limit(self, device_pixels):
        """Refuse an export whose image view would be larger than the browser can draw with WebGL.

        The frontend lowers the resolution scale when the canvas is too large, but not below 1, so at scale 1 the raster would be drawn wrongly without a warning. The limit is only known for a browser which carta-python started.
        """
        driver = getattr(self._browser, "driver", None)
        if driver is None:
            return
        try:
            limit = driver.execute_script(
                "const gl = document.createElement('canvas').getContext('webgl2');"
                "if (!gl) { return null; }"
                "const dims = gl.getParameter(gl.MAX_VIEWPORT_DIMS);"
                "return Math.min(gl.getParameter(gl.MAX_RENDERBUFFER_SIZE), dims[0], dims[1]);"
            )
        except Exception:
            return
        if isinstance(limit, (int, float)) and limit > 0 and device_pixels > limit:
            raise CartaValidationFailed(
                f"The image view would be {device_pixels:.0f} device pixels wide or high, but this browser can draw at most {limit} with WebGL. "
                "Use a smaller width or height, and a larger scale for more pixels."
            )

    def _restore_export_state(self, image_ratio, view_size, zooms=()):
        """Restore the settings which an export changed. Every step is tried, even if an earlier one fails."""
        errors = []
        try:
            self.call_action("setImageRatio", image_ratio)
        except CartaScriptingException as e:
            errors.append(e)
        try:
            self.call_action("setIsExportingImage", False)
        except CartaScriptingException as e:
            errors.append(e)
        for image, zoom in zooms:
            try:
                _set_zoom(image, zoom)
            except CartaScriptingException as e:
                errors.append(e)
        if view_size is not None:
            try:
                self.call_action("setImageViewDimensions", *view_size)
            except CartaScriptingException as e:
                errors.append(e)
        if errors:
            logger.warning(f"Could not restore all settings after the export: {errors}")

    def close(self) -> None:
        """Close any browser sessions and backend processes controlled by this session object.

        If this session opened a CARTA frontend session in a headless browser, this method will close the browser together with that session. If this session is interacting with a session running in an external browser, that browser session will be unaffected. This includes the new CARTA frontend session which is started automatically when :obj:`carta.session.Session.start_and_interact` is used: that frontend session is opened in the user's browser, which is not controlled by this object.

        If this session started a new backend process, this method will stop that process. If this session is interacting with an externally started backend process, that process will be unaffected.

        This method also closes the HTTP connections that this session uses to send requests to the backend. Requests sent after this method is called open new connections.

        Calling this method more than once has no further effect. It is also called when the session object is garbage collected, which may happen some time after the last reference to it is removed.
        """

        # Clear the references first, so that a second call (for example from
        # __del__ at interpreter exit) does not close the browser or stop the
        # backend again.
        browser, self._browser = self._browser, None
        backend, self._backend = self._backend, None

        # Stop the backend even if closing the browser fails, so that the
        # backend process is not left running. The browser reference is
        # already cleared, so a failed browser close is not retried.
        try:
            if browser is not None:
                browser.close()
        finally:
            try:
                if backend is not None:
                    backend.stop()
            finally:
                # Close the HTTP connections even if the steps above fail.
                if self._protocol is not None:
                    self._protocol.close()
