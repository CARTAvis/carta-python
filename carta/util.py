"""This module provides miscellaneous utility classes and functions used by the wrapper."""

from __future__ import annotations

import numbers
import enum
import logging
import json
import functools
import inspect
import re
import warnings
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar, cast

from .units import AngularSize, is_angle_quantity, is_world_value, _is_number

if TYPE_CHECKING:
    from .jobs import Job


_F = TypeVar("_F", bound=Callable[..., Any])
"""A function or method, for decorators which keep its signature."""

logger = logging.getLogger("carta_scripting")
"""The logger of carta-python. As a library, carta-python sets no level and adds no handler; configure them with :obj:`logging.basicConfig` or on this logger."""


class CartaScriptingException(Exception):
    """The top-level exception for all scripting errors."""

    pass


class CartaBadSession(CartaScriptingException):
    """A session could not be constructed."""

    pass


class CartaBadID(CartaScriptingException):
    """An ID (such as a session, image, color blending, or view ID) is invalid or could not be found."""

    pass


class CartaBadIndex(CartaBadID, IndexError):
    """An index (such as a view index) is out of range.

    It is also an :obj:`IndexError`, so code which catches :obj:`IndexError` still works.
    """

    pass


class CartaBadToken(CartaScriptingException):
    """A token has expired or is invalid."""

    pass


class CartaBadUrl(CartaScriptingException):
    """An URL is invalid."""

    pass


class CartaLoginFailed(CartaScriptingException):
    """A login to a CARTA controller could not be completed or stored."""

    pass


class CartaValidationFailed(CartaScriptingException, ValueError):
    """A user-supplied parameter or requirement is invalid.

    Either carta-python refused it before anything was sent, or CARTA refused it. CARTA can also find out later that a parameter is wrong, while a job runs. If it refuses a request for another reason, for example because an image is busy, the exception is :obj:`carta.util.CartaActionFailed` or :obj:`carta.util.CartaJobFailed` instead.

    This is also a subclass of :obj:`ValueError`, so code which catches :obj:`ValueError` also catches it.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`Exception`.
    parameter : str, optional
        The name of the parameter which CARTA refused.
    reason : str, optional
        The reason, as a word which does not change.
    frontend_message : str, optional
        The error message returned by the frontend.
    job : :obj:`carta.jobs.Job`, optional
        The job which failed.

    Attributes
    ----------
    parameter : str or None
        The name of the parameter which CARTA refused, such as ``"x_column"``. It is ``None`` if carta-python refused it; then the message says more.
    reason : str or None
        The reason why CARTA refused it, such as ``"invalid_settings"``, or ``None`` if carta-python refused it.
    frontend_message : str or None
        The error message returned by the frontend, or ``None`` if carta-python refused it.
    job : :obj:`carta.jobs.Job` or None
        The job which failed, if CARTA found out while a job ran.
    """

    def __init__(
        self,
        *args: object,
        parameter: str | None = None,
        reason: str | None = None,
        frontend_message: str | None = None,
        job: Job | None = None,
    ) -> None:
        super().__init__(*args)
        self.parameter = parameter
        self.reason = reason
        self.frontend_message = frontend_message
        self.job = job


class CartaBadRequest(CartaScriptingException):
    """A request to the CARTA backend or controller could not be built or sent.

    Requests which time out raise :obj:`carta.util.CartaTimeout`, and requests which cannot reach the server raise :obj:`carta.util.CartaConnectionError`.
    """

    pass


class CartaTimeout(CartaScriptingException, TimeoutError):
    """A request to the CARTA backend or controller did not finish before its timeout.

    The frontend may still be working on the request. This is also a subclass of :obj:`TimeoutError`, so code which catches :obj:`TimeoutError` also catches it.
    """

    pass


class CartaConnectionError(CartaScriptingException, ConnectionError):
    """The CARTA backend or controller could not be reached.

    This is also a subclass of :obj:`ConnectionError`, so code which catches :obj:`ConnectionError` also catches it.
    """

    pass


class CartaRequestFailed(CartaScriptingException):
    """A request received a failure response from the CARTA backend.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`Exception`.
    status_code : int, optional
        The HTTP status code returned by the CARTA backend.
    backend_message : str, optional
        A human-readable description of the backend failure.
    code : str, optional
        The error code of the backend, if it gave one. ``"ERROR_NOT_FOUND"`` means that there is no such session. ``"ERROR_CANCELLED"`` means that the page has gone without an answer, and may have done what the script asked for.
    reason : str, optional
        The reason, where several failures have the same code, such as ``"too_many_requests"``.
    """

    def __init__(
        self,
        *args: object,
        status_code: int | None = None,
        backend_message: str | None = None,
        code: str | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(*args)
        self.status_code = status_code
        self.backend_message = backend_message
        self.code = code
        self.reason = reason


class _CartaScriptingRefused(CartaRequestFailed):
    """The controller does not allow scripting for the user. *backend_message* says what the user can do."""


class CartaStoppedByUser(CartaScriptingException):
    """The user has stopped scripts with the Stop button in the CARTA window.

    CARTA has cancelled the jobs of scripts, and refuses every request until the user allows scripts again. What was made is still there. Do not try again: end the script, or ask the user first.

    This is not a :obj:`carta.util.CartaActionFailed`, so that code which tries a failed action again does not catch it.
    """


class CartaActionFailed(CartaScriptingException):
    """An action request received a failure response from the CARTA frontend.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`Exception`.
    path : str, optional
        The full path of the frontend action, for example ``"activeFrame.setZoom"``.
    parameters : tuple, optional
        The parameters which were passed to the action, with authentication tokens removed.
    frontend_message : str, optional
        The error message returned by the frontend, if any.
    code : str, optional
        The error code returned by the frontend, if any.
    reason : str, optional
        The reason returned by the frontend, if any.

    Attributes
    ----------
    path : str or None
        The full path of the frontend action.
    parameters : tuple or None
        The parameters which were passed to the action, with authentication tokens removed.
    frontend_message : str or None
        The error message returned by the frontend.
    code : str or None
        The error code returned by the frontend: ``"ERROR_INVALID_REQUEST"``, ``"ERROR_NOT_FOUND"``, ``"ERROR_NO_PERMISSION"``, ``"ERROR_FILE_EXISTS"``, ``"ERROR_UNSUPPORTED"``, ``"ERROR_READ_FAILED"``, ``"ERROR_WRITE_FAILED"``, ``"ERROR_OUT_OF_MEMORY"``, ``"ERROR_CANCELLED"`` or ``"ERROR_INTERNAL"``.
    reason : str or None
        The reason, as a word which does not change, such as ``"image_busy"`` or ``"workspace_loading"``. It says more than the code. It is ``None`` if the frontend gives none, for example for a path which does not exist.
    """

    def __init__(
        self,
        *args: object,
        path: str | None = None,
        parameters: Any = None,
        frontend_message: str | None = None,
        code: str | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(*args)
        self.path = path
        self.parameters = parameters
        self.frontend_message = frontend_message
        self.code = code
        self.reason = reason
        self._compatibility_suggestions = None

    def _add_compatibility_suggestions(self, suggestions):
        """Attach compatibility suggestions to this error once."""
        if self._compatibility_suggestions is None:
            self._compatibility_suggestions = tuple(suggestions)

    def __str__(self):
        """Return the error message with any compatibility suggestions."""
        message = super().__str__()
        if not self._compatibility_suggestions:
            return message

        return f"{message}\n\nCompatibility suggestions:\n" + "\n".join(
            f"- {suggestion}" for suggestion in self._compatibility_suggestions
        )


class CartaUnsupportedVersion(CartaScriptingException):
    """The connected CARTA version is not supported."""

    pass


class CartaBadResponse(CartaScriptingException):
    """An action request received an unexpected response from the CARTA frontend."""

    pass


class CartaMissingResponse(CartaBadResponse):
    """An action request expected a response but received none."""

    pass


class CartaJobFailed(CartaScriptingException):
    """A job which runs in the frontend failed. See :obj:`carta.jobs.Job`.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`Exception`.
    job : :obj:`carta.jobs.Job`, optional
        The job which failed.
    frontend_message : str, optional
        The error message given by the frontend, if any.
    code : str, optional
        The error code given by the frontend, if any.
    reason : str, optional
        The reason given by the frontend, if any.

    Attributes
    ----------
    job : :obj:`carta.jobs.Job` or None
        The job which failed.
    frontend_message : str or None
        The error message given by the frontend.
    code : str or None
        The error code, as in :obj:`carta.util.CartaActionFailed`, such as ``"ERROR_OUT_OF_MEMORY"``, or ``None`` if the frontend gives none.
    reason : str or None
        The reason, as a word which does not change, such as ``"image_closed"``, ``"connection_lost"`` or ``"file_exists"``. It is ``"request_failed"`` if the backend refused or could not do the work; *code* then says more. It is ``None`` if the frontend gives none.
    """

    def __init__(
        self,
        *args: object,
        job: Job | None = None,
        frontend_message: str | None = None,
        code: str | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(*args)
        self.job = job
        self.frontend_message = frontend_message
        self.code = code
        self.reason = reason


class CartaJobCancelled(CartaJobFailed):
    """A job which runs in the frontend was cancelled, by the script or by the user in the GUI. See :obj:`carta.jobs.Job`."""

    pass


class CartaJobTimeout(CartaTimeout):
    """A job which runs in the frontend was still running when the time given to wait for it ran out. See :obj:`carta.jobs.Job`.

    The job is not cancelled. A timeout of a single request, for example while reading the status of the job, raises :obj:`carta.util.CartaTimeout` instead, so the two cases can be told apart.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`Exception`.
    job : :obj:`carta.jobs.Job`, optional
        The job which is still running.

    Attributes
    ----------
    job : :obj:`carta.jobs.Job` or None
        The job which is still running, so that a script can wait for it again or cancel it.
    """

    def __init__(self, *args: object, job: Job | None = None) -> None:
        super().__init__(*args)
        self.job = job


class Macro:
    """A placeholder for a target and a variable which will be evaluated dynamically by the frontend.

    Parameters
    ----------
    target : str
        The target frontend object.
    variable : str
        The variable on the target object.

    Attributes
    ----------
    target : str
        The target frontend object.
    variable : str
        The variable on the target object.
    """

    def __init__(self, target: str, variable: str) -> None:
        self.target = target
        self.variable = variable

    def __repr__(self):
        """A human-readable representation of this macro."""
        return f"Macro('{self.target}', '{self.variable}')"

    def __eq__(self, other):
        """Check for equality by comparing representations."""
        return repr(self) == repr(other)

    def json(self):
        """The JSON serialization of this object."""
        return {"macroTarget": self.target, "macroVariable": self.variable}


Macro.UNDEFINED = Macro("", "undefined")
Macro.UNDEFINED.__doc__ = (
    """A :obj:`carta.util.Macro` instance which is deserialized as ``undefined`` by the frontend."""
)


def _plain_numbers(value):
    """Replace numpy booleans and numbers with plain ones, in lists, tuples and dictionaries too, keys included.

    Action parameters go through this before they are sent, so that a numpy number can be a dictionary key, and errors and logs show ``1.5`` instead of ``np.float32(1.5)``.
    """
    if type(value) in (list, tuple):
        return type(value)(_plain_numbers(v) for v in value)
    if type(value) is dict:
        return {_plain_numbers(k): _plain_numbers(v) for k, v in value.items()}
    if type(value).__module__ == "numpy" and getattr(value, "ndim", None) == 0:
        if value.dtype.kind == "b":
            return bool(value)
        if _is_number(value):
            return int(value) if isinstance(value, numbers.Integral) else float(value)
    return value


class CartaEncoder(json.JSONEncoder):
    """A custom encoder to JSON which correctly serialises custom objects with a ``json`` method, numpy arrays, and numpy booleans and numbers."""

    def default(self, obj):
        """This method is overridden from the parent class and performs the substitution."""
        if hasattr(obj, "json") and callable(obj.json):
            return obj.json()
        if type(obj).__module__ == "numpy" and type(obj).__name__ == "ndarray":
            # The condition is a workaround to avoid importing numpy
            return obj.tolist()
        # Numbers which json cannot encode, such as numpy.bool_, numpy.int64 and numpy.float32.
        if getattr(getattr(obj, "dtype", None), "kind", None) == "b":
            return bool(obj)
        if _is_number(obj):
            return int(obj) if isinstance(obj, numbers.Integral) else float(obj)
        return json.JSONEncoder.default(self, obj)


def deprecated(message: str) -> Callable[[_F], _F]:
    """Mark a callable as deprecated and warn when it is called.

    Parameters
    ----------
    message : string
        The message to include in the :obj:`DeprecationWarning`.
    """

    def decorator(func: _F) -> _F:
        @functools.wraps(func)
        def newfunc(*args, **kwargs):
            warnings.warn(message, DeprecationWarning, stacklevel=2)
            return func(*args, **kwargs)

        # The name which PEP 702 gives it. The capability manifest reads it.
        newfunc.__deprecated__ = message  # type: ignore[attr-defined]
        return cast(_F, newfunc)

    return decorator


def cached(func: _F) -> _F:
    """A decorator which transparently caches the return value of the decorated method on the parent object.

    This should only be used on methods with return values which are not expected to change for the lifetime of the object. The returned value is shared by every call, so it should be immutable. The cache is keyed by the name of the method only, so the method must have no parameters other than ``self``.

    Raises
    ------
    TypeError
        If the decorated method has parameters other than ``self``.
    """
    if len(inspect.signature(func).parameters) != 1:
        raise TypeError(
            f"@cached can only decorate a method without parameters other than self, not {func.__qualname__}."
        )

    @functools.wraps(func)
    def newfunc(self):
        if not hasattr(self, "_cache"):
            self._cache = {}

        if func.__name__ not in self._cache:
            self._cache[func.__name__] = func(self)

        return self._cache[func.__name__]

    if newfunc.__doc__ is not None:
        newfunc.__doc__ = re.sub(
            r"($|\n)", r" This value is transparently cached on the parent object.\1", newfunc.__doc__, count=1
        )

    return cast(_F, newfunc)


def rgba_hex(color):
    """Convert a color from the frontend, such as ``{"r": 255, "g": 0, "b": 0, "a": 1}``, to a hex string such as ``"#ff0000"``.

    The alpha channel is included, as in ``"#ff000080"``, only if the color is not opaque. The string can be passed to the methods which set colors.
    """
    hex_color = "#" + "".join(f"{round(color[c]):02x}" for c in "rgb")
    alpha = color.get("a", 1)
    return hex_color if alpha >= 1 else hex_color + f"{round(alpha * 255):02x}"


def json_value(value):
    """Convert a value returned by a property to plain JSON values, for the ``describe`` methods.

    An enum member becomes its name, such as ``"LOG"`` for :obj:`carta.constants.Scaling.LOG`; a named tuple becomes a dictionary; other tuples become lists. Dictionaries and lists are converted recursively.

    Parameters
    ----------
    value : object
        The value.

    Returns
    -------
    object
        The value, made only of dictionaries, lists, strings, numbers, booleans and ``None``.
    """
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return {key: json_value(item) for key, item in value._asdict().items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    return value


def sub_values(values, prefix):
    """Select the values of a list return path whose paths start with a prefix, and remove the prefix from the keys."""
    return {key[len(prefix) :]: value for key, value in values.items() if key.startswith(prefix)}


_NULL_RESPONSE_MESSAGE = "Cannot read response path from a non-object response"


def none_if_null(read):
    """Call a function which reads a value with a response path, and return ``None`` if the attribute is ``null``.

    The frontend refuses a response path on a ``null`` attribute with a message of its own, so a missing reference image, for example, can be told apart from a wrong path, which still raises an error.

    Parameters
    ----------
    read : function
        A function without parameters which calls ``get_value`` with a *return_path*.

    Returns
    -------
    object or None
        The value, or ``None`` if the attribute is ``null``.
    """
    try:
        return read()
    except CartaActionFailed as e:
        if (e.frontend_message or "").startswith(_NULL_RESPONSE_MESSAGE):
            return None
        raise


def split_action_path(path):
    """Extracts a path to a frontend object store and an action from a combined path."""
    parts = path.split(".")
    return ".".join(parts[:-1]), parts[-1]


class BasePathMixin:
    """A mixin which provides ``call_action`` and ``get_value`` methods which prepend the object's base path to the path before calling the corresponding :obj:`carta.session.Session` methods.

    It also provides a ``macro`` method which prepends the path when creating a :obj:`carta.util.Macro`.

    A class inheriting from this mixin must define a `_base_path` attribute (the string prefix) and a `session` attribute (a :obj:`carta.session.Session` object).
    """

    def call_action(self, path: str, *args: Any, **kwargs: Any) -> Any:
        """Convenience wrapper for the session object's generic action method.

        This method calls :obj:`carta.session.Session.call_action` after prepending this object's base path to the path parameter.

        Parameters
        ----------
        path : string
            The path to an action relative to this object's store.
        *args
            A variable-length list of parameters. These are passed unmodified to the session method.
        **kwargs
            Arbitrary keyword parameters. These are passed unmodified to the session method.

        Returns
        -------
        object or None
            The unmodified return value of the session method.
        """
        return self._call(path, *args, **kwargs)

    def _call(self, path: str, *args: Any, **kwargs: Any) -> Any:
        """Send an action. A class can send some of its actions in another way."""
        return self.session.call_action(f"{self._base_path}.{path}", *args, **kwargs)

    def get_value(self, path: str, return_path: str | list[str] | dict[str, str] | None = None) -> Any:
        """Convenience wrapper for the session object's generic method for retrieving attribute values.

        This method calls :obj:`carta.session.Session.get_value` after prepending this object's base path to the *path* parameter.

        Parameters
        ----------
        path : string
            The path to an attribute relative to this object's store.
        return_path : string, list of strings, or dictionary, optional
            Specifies a subobject of the attribute value which should be returned instead of the whole object. A list or dictionary is applied to every element of a returned list or every value of a returned map.

        Returns
        -------
        object
            The unmodified return value of the session method.
        """
        return self.session.get_value(f"{self._base_path}.{path}", return_path=return_path)

    def macro(self, target: str, variable: str) -> Macro:
        """Convenience wrapper for creating a :obj:`carta.util.Macro` for an object property.

        This method prepends this object's base path to the *target* parameter. If *target* is the empty string, the base path will be substituted.

        Parameters
        ----------
        target : str
            The target frontend object.
        variable : str
            The variable on the target object.

        Returns
        -------
        :obj:`carta.util.Macro`
            A placeholder for a variable which will be evaluated dynamically by the frontend.
        """
        target = f"{self._base_path}.{target}" if target else self._base_path
        return Macro(target, variable)


class Point:
    """A pair of coordinates or sizes.

    This object may have numeric or string values, and may be used to represent a pair of coordinates or a pair of sizes.

    Numbers should be interpreted as pixel values, and strings should be valid WCS coordinates or angular sizes. Different types of values should not be combined.

    Functions exposed to the user should accept pairs of points as two-item iterables, and use this object internally to ensure that the correct serialization is sent to the frontend. It is the responsibility of calling functions to ensure that the object is interpreted correctly.

    Parameters
    ----------
    x : number or string
        The *x* value.
    y : number or string
        The *y* value.
    """

    def __init__(self, x, y):
        self.x = x
        self.y = y

    def __eq__(self, other):
        """Check for equality by comparing x and y attributes."""
        return hasattr(other, "x") and hasattr(other, "y") and self.x == other.x and self.y == other.y

    @classmethod
    def is_pixel(cls, x, y):
        """Whether this is a pair of pixel values.

        Returns
        -------
        boolean
            Whether both values are numbers, which are interpreted as pixels. A boolean is not a number here.
        """
        return _is_number(x) and _is_number(y)

    @classmethod
    def is_wcs_coordinate(cls, x, y):
        """Whether this is a pair of world coordinates.

        Returns
        -------
        boolean
            Whether both values are world coordinates: strings with a unit, :obj:`carta.units.WorldValue` objects or angle quantities.
        """
        return is_world_value(x) and is_world_value(y)

    @classmethod
    def is_angular_size(cls, x, y):
        """Whether this is a pair of angular sizes.

        Returns
        -------
        boolean
            Whether both values are angular sizes: strings with a unit, or angle quantities.
        """
        return all((isinstance(v, str) and AngularSize.valid(v)) or is_angle_quantity(v) for v in (x, y))

    def json(self):
        """The JSON serialization of this object.

        This is the format in which these values should be sent to the frontend.

        Returns
        -------
        dict
            A dictionary which can be coerced to a 2D point object in the frontend after serialization and deserialization.
        """
        return {"x": self.x, "y": self.y}

    def as_tuple(self):
        """The tuple representation of this object.

        This is the format in which these values should be returned to the user.

        Returns
        -------
        number or string
            The X value.
        number or string
            The Y value.
        """
        return self.x, self.y


def camel(*parts):
    """Convert an iterable of strings to a camel case string."""
    parts = [p for p in parts if p]
    parts[1:] = [p.title() for p in parts[1:]]
    return "".join(parts)


def snake(*parts):
    """Convert an iterable of strings to a snake case string."""
    return "_".join([p for p in parts if p])
