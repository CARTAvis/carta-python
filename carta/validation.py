"""This module provides a collection of descriptors of the permitted types and values of parameters passed to :obj:`carta.session.Session` and :obj:`carta.image.Image` methods. They are associated with methods through a decorator which performs the validation at runtime and also injects parameter descriptions into the methods' docstrings."""

import numbers
import difflib
import re
import functools
import inspect
import itertools
import os
from collections.abc import Callable as _Callable, Mapping
from enum import Enum
from typing import cast

from .util import CartaValidationFailed, _F
from .units import AngularSize, is_quantity, is_skycoord, is_world_value, _is_finite, _is_number, _quantity_value


def iter_is_self(value):
    """Whether a value is its own iterator, like a generator, so that iterating over it uses it up."""
    try:
        return iter(value) is value
    except TypeError:
        return False


class Parameter:
    """The top-level class for parameter validation."""

    def validate(self, value, parent):
        """Validate the value provided.

        Parameters
        ----------
        value
            The value to be validated.
        parent
            The object which owns the decorated method.

        Raises
        ------
        TypeError
            If the value provided is not of the correct type.
        ValueError
            If the value provided is of the correct type but has an invalid value.
        AttributeError
            If the check depends on an attribute on the parent object of the decorated method, and it does not exist.
        """
        raise NotImplementedError

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "UNKNOWN"


class Any(Parameter):
    """Any value. This class is used to skip validation for a specific parameter."""

    def validate(self, value, parent):
        """Always pass.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        pass

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "any value"


class InstanceOf(Parameter):
    """A parameter which is an instance of the provided type or tuple of types.

    This validator uses ``isinstance``, and has the same behaviour. An instance of a child class is also an instance of a parent class.

    Parameters
    ----------
    types : type or tuple of types
    """

    def __init__(self, types):
        if not isinstance(types, tuple):
            types = (types,)
        self.types = types

    def validate(self, value, parent):
        """Check if the value is an instance of the provided type or types.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not isinstance(value, self.types):
            raise TypeError(f"{value} has type {type(value)} but {self.description} was expected.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        names = []
        for t in self.types:
            if t.__module__.startswith("carta."):
                names.append(f":obj:`{t.__module__}.{t.__name__}`")
            else:
                names.append(t.__name__)

        if len(names) == 1:
            return f"an instance of {names[0]}"

        names = names[:-2] + [" or ".join(names[-2:])]
        return f"an instance of {', '.join(names)}"


class Callable(Parameter):
    """A parameter which must be a function or another callable object."""

    def validate(self, value, parent):
        """Check if the value is callable.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not callable(value):
            raise TypeError(f"{value!r} is not callable.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "a function"


class String(Parameter):
    """A string parameter.

    Parameters
    ----------
    regex : str, optional
        A regular expression string which the parameter must match.
    flags : int, optional
        The flags to use when matching the regular expression. Set to zero (no flags) by default.

    Attributes
    ----------
    regex : str
        A regular expression string which the parameter must match.
    flags : int
        The flags to use when matching the regular expression.
    """

    def __init__(self, regex=None, flags=0):
        self.regex = regex
        self.flags = flags

    def validate(self, value, parent):
        """Check if the value is a string and if it matches a regex if one was provided.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not isinstance(value, str):
            raise TypeError(f"{value} has type {type(value)} but a string was expected.")

        if self.regex is not None and not re.search(self.regex, value, self.flags):
            raise ValueError(f"{value} does not match {self.regex}")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        if self.regex:
            return f"a string matching ``{self.regex}``"
        return "a string"


class Number(Parameter):
    """An integer or floating point scalar numeric parameter.

    Parameters
    ----------
    min : number, optional
        The lower bound.
    max : number, optional
        The upper bound.
    interval : int
        A bitmask which describes whether the bounds are included or excluded. The constant attributes defined on this class should be used. By default both bounds are included.
    step : number, optional
        A step size to which the value must conform. May be a fractional value. If this is unset, any value within the range is permitted.
    offset : number, optional
        A step offset. Ignored if a step size is not set. By default permitted values are aligned with the lower bound if it is set, otherwise with zero.
    enforced : bool, optional
        Whether a value outside the bounds is refused here. Set this to ``False`` for bounds which CARTA checks, so that there is one place which decides; then they are only in the description. The step is checked all the same.
    finite : bool, optional
        Whether the value must be finite. By default infinity is refused: the backend cannot read it in a request. Set this to ``False`` only for a value which is used in Python and never sent. NaN is always refused.

    Attributes
    ----------
    min : number
        The lower bound.
    max : number
        The upper bound.
    min_included : bool
        Whether the lower bound is included.
    max_included : bool
        Whether the upper bound is included.
    step : number, optional
        The step size.
    offset : number, optional
        The step offset.
    enforced : bool
        Whether a value outside the bounds is refused here.
    finite : bool
        Whether the value must be finite.
    """

    EXCLUDE, INCLUDE_MIN, INCLUDE_MAX, INCLUDE = range(4)

    def __init__(self, min=None, max=None, interval=INCLUDE, step=None, offset=None, finite=True, enforced=True):
        self.finite = finite
        self.enforced = enforced
        self.min = min
        self.max = max
        self.min_included = bool(interval & self.INCLUDE_MIN)
        self.max_included = bool(interval & self.INCLUDE_MAX)
        if step is not None:
            self.step = step
            if offset is not None:
                self.offset = offset
            elif min is not None:
                self.offset = min % step
            else:
                self.offset = 0
        else:
            self.step = None
            self.offset = None

    def validate(self, value, parent):
        """Check if the value is a number and falls within any bounds that were provided.

        Any real number is accepted, including numpy integer and floating point scalars such as ``numpy.int64`` and ``numpy.float32``. They are sent to the frontend as plain integers and floats by :obj:`carta.util.CartaEncoder`. Booleans are refused, although Python counts them as integers, and so is NaN. Infinity is refused unless *finite* is ``False``.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not _is_number(value):
            raise TypeError(f"{value} has type {type(value)} but a number was expected.")
        if value != value:
            raise ValueError(f"{value} is not a {'finite ' if self.finite else ''}number.")
        if self.finite and not _is_finite(value):
            raise ValueError(f"{value} is not a finite number.")
        # A numpy number is compared as a plain one: numpy would convert the bounds to its own type, which can overflow.
        if type(value).__module__ == "numpy":
            value = int(value) if isinstance(value, numbers.Integral) else float(value)

        if self.enforced and self.min is not None:
            if self.min_included:
                if value < self.min:
                    raise ValueError(f"{value} is smaller than lower bound {self.min}, but must be greater or equal.")
            else:
                if value == self.min:
                    raise ValueError(f"{value} is equal to lower bound {self.min}, but must be greater.")
                if value < self.min:
                    raise ValueError(f"{value} is smaller than lower bound {self.min}, but must be greater.")

        if self.enforced and self.max is not None:
            if self.max_included:
                if value > self.max:
                    raise ValueError(f"{value} is greater than upper bound {self.max}, but must be smaller or equal.")
            else:
                if value == self.max:
                    raise ValueError(f"{value} is equal to upper bound {self.max}, but must be smaller.")
                if value > self.max:
                    raise ValueError(f"{value} is greater than upper bound {self.max}, but must be smaller.")

        if self.step is not None:
            if (value - self.offset) % self.step:
                offset = f" offset by {self.offset}" if self.offset else ""
                raise ValueError(f"{value} is not an increment of {self.step}{offset}.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        desc = ["a finite number" if self.finite else "a number"]

        if self.min is not None:
            desc.append(f"greater than{' or equal to' if self.min_included else ''} ``{self.min}``")

            if self.max is not None:
                desc.append("and")

        if self.max is not None:
            desc.append(f"smaller than{' or equal to' if self.max_included else ''} ``{self.max}``")

        if self.step is not None:
            offset = f" offset by {self.offset}" if self.offset else ""
            desc.append(f", in increments of {self.step}{offset}")

        return " ".join(desc)


Number.POSITIVE = Number(min=0, interval=Number.EXCLUDE)
Number.PERCENTAGE = Number(0, 100)
Number.ID = Number(min=0, step=1)


def _is_bool(value):
    """Whether a value is ``True`` or ``False``, as a Python or a numpy boolean."""
    return isinstance(value, bool) or (
        getattr(getattr(value, "dtype", None), "kind", None) == "b" and getattr(value, "ndim", None) == 0
    )


class Boolean(Parameter):
    """A boolean parameter."""

    def validate(self, value, parent):
        """Check if the value is ``True`` or ``False``. A numpy boolean is also accepted, but a number such as 1 or 0 is not, because the frontend does not read it as a boolean.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not _is_bool(value):
            raise TypeError(f"{value!r} is not a boolean (True or False).")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "a boolean"


class NoneParameter(Parameter):
    """A parameter which must be ``None``. This is not intended to be used directly; it is used together with :obj:`carta.validation.Union` for optional parameters with a default value of ``None``."""

    def validate(self, value, parent):
        """Check if the value is ``None``.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if value is not None:
            raise ValueError(f"{value} is not None.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "``None``"


def _enum_member_name(member):
    """The name of an enum member, such as ``Polarization.I``, formatted as code for docstrings."""
    # Not str(member): str() of an IntEnum member is only its number.
    return f"``{type(member).__name__}.{member.name}``"


class _ParameterError(ValueError):
    """A validation error which carries extra advice, such as the accepted values.

    :obj:`carta.validation.Union` appends the advice of its options to its own message, so that the advice is not lost when a descriptor is wrapped, for example in :obj:`carta.validation.NoneOr`.
    """

    def __init__(self, message, advice=None):
        super().__init__(message if not advice else f"{message} {advice}")
        self.advice = advice


_MAX_LISTED_VALUES = 30


class AxisValue(Parameter):
    """A value on an axis of an image. The unit of the axis is known only later, so only the type is checked."""

    def validate(self, value, parent):
        """Check if the value is a number, a string or an astropy quantity.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not (_is_number(value) or isinstance(value, str) or is_quantity(value)):
            raise TypeError(f"{value!r} is not {self.description}.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "a number, a string with a unit or an astropy quantity"


class OneOf(Parameter):
    """A parameter which must be one of several discrete values.

    Parameters
    ----------
    *options : iterable
        An iterable of permitted values.
    normalize : function, optional
        A function for applying a transformation to the value before the comparison: for example, ``lambda x: x.lower()``.

    Attributes
    ----------
    options : iterable
        An iterable of permitted values.
    normalize : function, optional
        A function for applying a transformation to the value before the comparison.
    """

    def __init__(self, *options, normalize=None):
        self.options = options
        self.normalize = normalize

    def validate(self, value, parent):
        """Check if the value is equal to one of the provided options. If a normalization function is given, this is first used to transform the value.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if self.normalize is not None:
            value = self.normalize(value)

        # True and False are equal to 1 and 0, so they would match an integer option.
        if value not in self.options or (_is_bool(value) and not any(_is_bool(o) for o in self.options)):
            raise ValueError(f"{value} is not {self.description}")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return f"one of {', '.join(_enum_member_name(o) if isinstance(o, Enum) else str(o) for o in self.options)}"


class Union(Parameter):
    """A union of other parameter descriptors.

    Parameters
    ----------
    *options : iterable of :obj:`carta.validation.Parameter` objects
        An iterable of valid descriptors for this parameter.
    description : str, optional
        A custom description. The default is generated from the descriptions of the provided options.

    Attributes
    ----------
    options : iterable of :obj:`carta.validation.Parameter` objects
        An iterable of valid descriptors for this parameter.
    """

    def __init__(self, *options, description=None):
        self.options = options
        self._description = description

    def validate(self, value, parent):
        """Check if the value can be validated with one of the provided descriptors. The descriptors are evaluated in the order that they are given, and the function exits after the first successful validation.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        valid = False
        advice = []

        for option in self.options:
            try:
                option.validate(value, parent)
            except (ValueError, TypeError) as e:
                if getattr(e, "advice", None) and e.advice not in advice:
                    advice.append(e.advice)
            else:
                valid = True
                break

        if not valid:
            raise _ParameterError(f"{value} is not {self.description}.", " ".join(advice) or None)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return self._description or " or ".join(o.description for o in self.options)


class LocalPath(Union):
    """A path on the computer where Python runs: a string, or a path object such as :obj:`pathlib.Path`."""

    def __init__(self):
        super().__init__(
            String(), InstanceOf(os.PathLike), description="a string or a path object such as ``pathlib.Path``"
        )

    def validate(self, value, parent):
        """Check that the value is a string or a path object which gives a string.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        super().validate(value, parent)
        if not isinstance(os.fspath(value), str):
            # The advice is kept when this descriptor is wrapped, for example in NoneOr.
            raise _ParameterError(
                f"{value!r} is a path in bytes.",
                "A path object which gives a path in bytes is not accepted; give the path as a string or a path object with a text path.",
            )


class Constant(OneOf):
    """A parameter which must be a member of the given enum class. For consistency and compatibility, a parameter will be accepted if it evaluates as equal to a member of the enum, except a boolean, which the frontend reads differently from a number. Intended for use with the string and integer constants defined in :obj:`carta.constants`.

    Parameters
    ----------
    clazz : enum class
        The parameter must be a member of this enum class or have the same value as a member of this enum class.
    exclude : iterable, optional
        An iterable of members to exclude.

    Attributes
    ----------
    options : iterable
        An iterable of the permitted options.
    clazz : enum class
        The parameter must be a member of this enum class or have the same value as a member of this enum class.
    exclude : iterable
        An iterable of members which are excluded.
    """

    def __init__(self, clazz, exclude=()):
        options = set(e for e in clazz)
        options -= set(exclude)
        super().__init__(*options)
        self.clazz = clazz
        self.exclude = exclude

    def validate(self, value, parent):
        """Check if the value is equal to one of the permitted enum members.

        If it is not, the error lists the accepted members, and suggests a member whose name or value differs from a given string only in case, for example ``Scaling.LOG`` for ``"log"``.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        # True and False are equal to 1 and 0, so they would match an integer member.
        if value in self.options and not _is_bool(value):
            return

        accepted = [member for member in self.clazz if member in self.options]
        names = [f"{self.clazz.__name__}.{member.name}" for member in accepted]
        if len(names) > _MAX_LISTED_VALUES:
            listed = ", ".join(names[:_MAX_LISTED_VALUES]) + f", and {len(names) - _MAX_LISTED_VALUES} more"
        else:
            listed = ", ".join(names)
        advice = f"Accepted values: {listed}."

        if isinstance(value, str):
            folded = value.casefold()
            matches = [
                member
                for member in accepted
                if member.name.casefold() == folded
                or (isinstance(member.value, str) and member.value.casefold() == folded)
            ]
            if len(matches) != 1:
                # Fall back to names which are spelled similarly, for example Colormap.VIRIDIS for "virdis".
                by_name = {member.name.casefold(): member for member in accepted}
                close = difflib.get_close_matches(folded, list(by_name), n=3, cutoff=0.75)
                matches = [by_name[name] for name in close]
            if matches:
                suggestions = " or ".join(f"{self.clazz.__name__}.{member.name}" for member in matches)
                advice = f"Did you mean {suggestions}? " + advice

        raise _ParameterError(f"{value!r} is not {self.description}.", advice)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        if self.clazz.__module__ is None or self.clazz.__module__ == str.__class__.__module__:
            fullname = self.clazz.__name__  # Avoid reporting __builtin__
        else:
            fullname = self.clazz.__module__ + "." + self.clazz.__name__
        if self.exclude:
            exclude_list = ", ".join(_enum_member_name(e) for e in self.exclude)
            excluding = f" excluding {exclude_list}"
        else:
            excluding = ""
        return f"a member of :obj:`{fullname}`{excluding}"


class NoneOr(Union):
    """A union of other parameter descriptors as well as ``None``.

    In the most common use case, this is used with a single other parameter type for optional parameters which are ``None`` by default. In more complex cases this can be used as shorthand in place of a :obj:`carta.validation.Union` with an explicit :obj:`carta.validation.NoneParameter` option. Also see :obj:`carta.validation.all_optional` for a less verbose way to specify multiple sequential optional parameters.

    Parameters
    ----------
    *options : iterable of :obj:`carta.validation.Parameter` objects
        An iterable of valid descriptors for this parameter, in addition to ``None``.
    description : str, optional
        A custom description. The default is generated from the descriptions of the provided options.

    Attributes
    ----------
    options : iterable of :obj:`carta.validation.Parameter` objects
        An iterable of valid descriptors for this parameter, in addition to ``None``.
    """

    def __init__(self, *options, description=None):
        options = (
            *options,
            NoneParameter(),
        )
        super().__init__(*options, description=description)

    def validate(self, value, parent):
        """Check if the value is ``None`` or can be validated with one of the provided descriptors.

        ``None`` is accepted without checking the descriptors, so that a descriptor which reads a property of the parent object does not send a request. With a single descriptor, a value which is not ``None`` is checked with that descriptor alone, so that its own error message, such as the allowed range of a number, is kept.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if value is None:
            return
        if len(self.options) == 2:
            self.options[0].validate(value, parent)
        else:
            super().validate(value, parent)


class IterableOf(Parameter):
    """An ordered collection of values which must match the given descriptor, such as a list, a tuple or a numpy array.

    Strings, bytes, sets and dictionaries are refused: a string would be split into its characters, and a set has no order. Iterators, such as generators, are refused too, because checking them would use them up. If the order of the values does not matter, ``unordered=True`` also accepts sets.

    Parameters
    ----------
    param : :obj:`carta.validation.Parameter`
        The parameter descriptor.
    min_size : integer, optional
        The minimum size.
    max_size : integer, optional
        The maximum size.
    unordered : boolean, optional
        Whether sets are accepted too, because the order of the values does not matter. The default is ``False``.

    Attributes
    ----------
    param : :obj:`carta.validation.Parameter`
        The parameter descriptor.
    min_size : integer, optional
        The minimum size.
    max_size : integer, optional
        The maximum size.
    unordered : boolean
        Whether sets are accepted too.
    """

    def __init__(self, param, min_size=None, max_size=None, unordered=False):
        self.param = param
        self.min_size = min_size
        self.max_size = max_size
        self.unordered = unordered

    def _check_kind(self, value):
        """Refuse the kinds of iterable values which are not collections of separate values in an order."""
        if isinstance(value, str):
            message = f"{value!r} is a string, but {self.description} was expected."
            if self.min_size is not None and self.min_size > 1:
                raise ValueError(message)
            raise _ParameterError(
                message,
                f"A string is not split into values; put a single value in a list, for example [{value!r}].",
            )
        if isinstance(value, (bytes, bytearray)):
            raise _ParameterError(
                f"{value!r} is a bytes object, but {self.description} was expected.",
                "Bytes are not split into values; pass a list or a tuple instead.",
            )
        if isinstance(value, Mapping):
            # No advice: a union may accept a dictionary with another option, as MapOf does.
            raise ValueError(f"{value!r} is a dictionary, but {self.description} was expected.")
        if isinstance(value, (set, frozenset)) and not self.unordered:
            raise _ParameterError(
                f"{value!r} is a set, but {self.description} was expected.",
                "A set has no order; pass a list or a tuple instead.",
            )
        if iter_is_self(value):
            # Checking a generator or iterator would use it up, and the method would receive nothing.
            raise _ParameterError(
                f"{value!r} is an iterator.", "An iterator can only be read once. Pass a list or a tuple instead."
            )

    def validate(self, value, parent):
        """Check if each element of the collection can be validated with the given descriptor.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """

        self._check_kind(value)
        self._check_elements(value, parent)

    def _check_elements(self, value, parent):
        """Check each element and the size of an iterable value."""
        try:
            for v in value:
                self.param.validate(v, parent)
        except TypeError as e:
            if str(e).endswith("object is not iterable"):
                raise ValueError(f"{value} is not iterable, but {self.description} was expected.")
            raise e

        if self.min_size is not None:
            if len(value) < self.min_size:
                raise ValueError(f"{value} has {len(value)} elements, but must have at least {self.min_size}.")

        if self.max_size is not None:
            if len(value) > self.max_size:
                raise ValueError(f"{value} has {len(value)} elements, but may have at most {self.max_size}.")

    @property
    def _size_description(self):
        """The size limits as words, followed by a space, or an empty string if there are none."""
        size = []
        if self.min_size is not None:
            size.append(f"at least {self.min_size} elements")
        if self.max_size is not None:
            size.append(f"at most {self.max_size} elements")
        return f"with {' and '.join(size)} " if size else ""

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        kind = "a list, tuple or set" if self.unordered else "a list or tuple"
        return f"{kind} {self._size_description}in which each element is {self.param.description}"


class MapOf(IterableOf):
    """A dictionary of keys and values which must match the given descriptors.

    Parameters
    ----------
    key_param : :obj:`carta.validation.Parameter`
        The key parameter descriptor.
    value_param : :obj:`carta.validation.Parameter`
        The value parameter descriptor.
    min_size : integer, optional
        The minimum size.
    max_size : integer, optional
        The maximum size.
    required_keys : set, optional
        Keys which the dictionary must have. The default is no keys.
    exact_keys : boolean, optional
        Whether the dictionary must have exactly the required keys and no others. The default is ``False``.

    Attributes
    ----------
    value_param : :obj:`carta.validation.Parameter`
        The value parameter descriptor.
    required_keys : set
        Keys which the dictionary must have.
    exact_keys : boolean
        Whether the dictionary must have exactly the required keys and no others.
    """

    def __init__(self, key_param, value_param, min_size=None, max_size=None, required_keys=None, exact_keys=False):
        self.value_param = value_param
        self.required_keys = set() if required_keys is None else set(required_keys)
        self.exact_keys = exact_keys
        super().__init__(key_param, min_size, max_size)

    def validate(self, value, parent):
        """Check if each key and value of the dictionary can be validated with the given descriptors.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """

        try:
            for v in value.values():
                self.value_param.validate(v, parent)
        except AttributeError as e:
            if str(e).endswith("has no attribute 'values'"):
                raise ValueError(f"{value} is not a dictionary, but {self.description} was expected.")
            raise e

        if self.exact_keys:
            if self.required_keys != set(value):
                raise ValueError(f"Dictionary {value} does not have required exact keys {self.required_keys}.")
        else:
            if not self.required_keys <= set(value):
                raise ValueError(f"Required keys {self.required_keys} not found in dictionary {value}.")

        self._check_elements(value, parent)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """

        return (
            f"a dictionary {self._size_description}in which each key is {self.param.description} "
            f"and each value is {self.value_param.description}"
        )


COLORNAMES = (
    "aliceblue",
    "antiquewhite",
    "aqua",
    "aquamarine",
    "azure",
    "beige",
    "bisque",
    "black",
    "blanchedalmond",
    "blue",
    "blueviolet",
    "brown",
    "burlywood",
    "cadetblue",
    "chartreuse",
    "chocolate",
    "coral",
    "cornflowerblue",
    "cornsilk",
    "crimson",
    "cyan",
    "darkblue",
    "darkcyan",
    "darkgoldenrod",
    "darkgray",
    "darkgrey",
    "darkgreen",
    "darkkhaki",
    "darkmagenta",
    "darkolivegreen",
    "darkorange",
    "darkorchid",
    "darkred",
    "darksalmon",
    "darkseagreen",
    "darkslateblue",
    "darkslategray",
    "darkslategrey",
    "darkturquoise",
    "darkviolet",
    "deeppink",
    "deepskyblue",
    "dimgray",
    "dimgrey",
    "dodgerblue",
    "firebrick",
    "floralwhite",
    "forestgreen",
    "fuchsia",
    "gainsboro",
    "ghostwhite",
    "gold",
    "goldenrod",
    "gray",
    "grey",
    "green",
    "greenyellow",
    "honeydew",
    "hotpink",
    "indianred",
    "indigo",
    "ivory",
    "khaki",
    "lavender",
    "lavenderblush",
    "lawngreen",
    "lemonchiffon",
    "lightblue",
    "lightcoral",
    "lightcyan",
    "lightgoldenrodyellow",
    "lightgray",
    "lightgrey",
    "lightgreen",
    "lightpink",
    "lightsalmon",
    "lightseagreen",
    "lightskyblue",
    "lightslategray",
    "lightslategrey",
    "lightsteelblue",
    "lightyellow",
    "lime",
    "limegreen",
    "linen",
    "magenta",
    "maroon",
    "mediumaquamarine",
    "mediumblue",
    "mediumorchid",
    "mediumpurple",
    "mediumseagreen",
    "mediumslateblue",
    "mediumspringgreen",
    "mediumturquoise",
    "mediumvioletred",
    "midnightblue",
    "mintcream",
    "mistyrose",
    "moccasin",
    "navajowhite",
    "navy",
    "oldlace",
    "olive",
    "olivedrab",
    "orange",
    "orangered",
    "orchid",
    "palegoldenrod",
    "palegreen",
    "paleturquoise",
    "palevioletred",
    "papayawhip",
    "peachpuff",
    "peru",
    "pink",
    "plum",
    "powderblue",
    "purple",
    "red",
    "rosybrown",
    "royalblue",
    "saddlebrown",
    "salmon",
    "sandybrown",
    "seagreen",
    "seashell",
    "sienna",
    "silver",
    "skyblue",
    "slateblue",
    "slategray",
    "slategrey",
    "snow",
    "springgreen",
    "steelblue",
    "tan",
    "teal",
    "thistle",
    "tomato",
    "turquoise",
    "violet",
    "wheat",
    "white",
    "whitesmoke",
    "yellow",
    "yellowgreen",
)


class TupleColor(Parameter):
    """An HTML color tuple. Not intended to be used directly; you probably want :obj:`carta.validation.Color` instead."""

    def _assert_length(self, params, number):
        if len(params) != number:
            raise ValueError(f"expected {number} parameters but got {len(params)}.")

    def _assert_percentage(self, param):
        if not param.endswith("%") or not 0 <= float(param[:-1]) <= 100:
            raise ValueError(f"{param} is not a valid percentage.")

    def _assert_between(self, param, min, max):
        if not min <= float(param) <= max:
            raise ValueError(f"{param} is not a number between {min} and {max}.")

    def _validate_rgb(self, params):
        self._assert_length(params, 3)

        try:
            for p in params:
                self._assert_percentage(p)
        except ValueError:
            try:
                for p in params:
                    self._assert_between(p, 0, 255)
            except ValueError:
                raise ValueError("parameters must either all be percentages or all be numbers between 0 and 255.")

    def _validate_rgba(self, params):
        self._assert_length(params, 4)
        self._validate_rgb(params[:3])
        self._assert_between(params[3], 0, 1)

    def _validate_hsl(self, params):
        self._assert_length(params, 3)
        self._assert_between(params[0], 0, 360)
        self._assert_percentage(params[1])
        self._assert_percentage(params[2])

    def _validate_hsla(self, params):
        self._assert_length(params, 4)
        self._validate_hsl(params[:3])
        self._assert_between(params[3], 0, 1)

    def validate(self, value, parent):
        """Check if the value can be parsed as a color tuple, and validate the tuple elements.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        value = re.sub(r"\s", "", value)

        m = re.fullmatch(r"(hsla?|rgba?)\((.*)\)", value)
        if m is None:
            raise ValueError(f"{value} is not {self.description}.")

        func, params = m.groups()
        try:
            getattr(self, f"_validate_{func}")(params.split(","))
        except (TypeError, ValueError) as e:
            raise ValueError(f"{value} is not a valid {func.upper()} color tuple: {e}")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "an HTML color tuple"


class Color(Union):
    """Any valid HTML color specification: a 3-, 4-, 6- or 8-digit hex color (the 4- and 8-digit forms include the alpha channel), an RGB(A) or HSL(A) tuple, or one of the 147 named colors in any case."""

    def __init__(self):
        options = (
            OneOf(*COLORNAMES, normalize=lambda v: v.lower() if isinstance(v, str) else v),  # Named color
            String(r"^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\Z", re.IGNORECASE),  # Hex, with or without alpha
            TupleColor(),  # RGB, RGBA, HSL, HSLA
        )
        super().__init__(*options, description="an HTML color specification")


class Size(Union):
    """A representation of an angular size or a size in pixels. Can be a number, a numeric string with an angular size unit, or an astropy angle quantity. A number is a pixel size; a string without a unit is not accepted. Validates strings using :obj:`carta.units.AngularSize`."""

    class AngularSize(Parameter):
        """Helper validator class which accepts an angular size string or an astropy angle quantity."""

        def validate(self, value, parent):
            """Check if the value can be parsed as an angular size.

            See :obj:`carta.validation.Parameter.validate` for general information about this method.
            """
            if isinstance(value, str):
                if not AngularSize.valid(value):
                    raise ValueError(f"{value} is not an angular size with a unit.")
            elif is_quantity(value):
                _quantity_value(value, "arcsec")
            else:
                raise TypeError(f"{value} is not an angular size.")

        @property
        def description(self):
            """A human-readable description of this parameter descriptor.

            Returns
            -------
            string
                The description.
            """
            return "a string with an angular size unit, such as ``'2arcsec'``, or an astropy angle quantity"

    def __init__(self):
        options = (
            Number(),
            self.AngularSize(),
        )
        super().__init__(
            *options,
            description="a finite number (pixels), a string with an angular size unit, or an astropy angle quantity",
        )


class Coordinate(Union):
    """A representation of a world coordinate or image coordinate.

    A number is a pixel position. A world coordinate can be a string with a unit, such as ``"187.5deg"``, ``"12h30m00s"``, ``"-30d00m00s"`` or ``"12:30:00"``; a :obj:`carta.units.WorldValue` returned by another method; or an astropy angle quantity. Strings without a unit are not accepted. Validates strings using :obj:`carta.units.world_string_degrees`.
    """

    class WorldCoordinate(Parameter):
        """Helper validator class which accepts a single world coordinate."""

        def validate(self, value, parent):
            """Check if the value can be parsed as a world coordinate.

            See :obj:`carta.validation.Parameter.validate` for general information about this method.
            """
            if not is_world_value(value):
                raise ValueError(f"{value} is not a world coordinate.")

        @property
        def description(self):
            """A human-readable description of this parameter descriptor.

            Returns
            -------
            string
                The description.
            """
            return "a world coordinate string with a unit, a ``WorldValue``, or an astropy angle quantity"

    def __init__(self):
        options = (
            Number(),
            self.WorldCoordinate(),
        )
        super().__init__(
            *options,
            description="a finite number (pixels), a world coordinate string with a unit such as ``'12h30m00s'`` or ``'187.5deg'``, a ``WorldValue``, or an astropy angle quantity",
        )


class SkyCoordParameter(Parameter):
    """A scalar astropy ``SkyCoord``. astropy is optional, so the object is recognised by its attributes."""

    def validate(self, value, parent):
        """Check if the value is a scalar ``SkyCoord``.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        if not is_skycoord(value):
            raise TypeError(f"{value} is not a SkyCoord.")
        spherical = value.spherical
        if not all(_is_finite(float(c.to_value("deg"))) for c in (spherical.lon, spherical.lat)):
            raise ValueError(f"{value} has a coordinate which is not finite.")

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return "an astropy ``SkyCoord``"


class Point(Union):
    """A pair of numbers, world coordinates, or angular sizes, as an iterable with two values (which will be evaluated as ``x`` and ``y`` values in that order). Numbers will be interpreted as pixel values. A world coordinate point can also be a single astropy ``SkyCoord``.

    More fine-grained combinations of value options (numeric only, world coordinate only, angular size only, any coordinate, any size) are provided as local classes which may also be used individually.

    The two values must always match (pixel values, world coordinates and angular sizes can't be mixed).
    """

    class NumericPoint(Union):
        """A pair of numbers."""

        def __init__(self):
            options = (IterableOf(Number(), min_size=2, max_size=2),)
            super().__init__(*options, description="a pair of finite numbers")

    class WorldCoordinatePoint(Union):
        """A pair of world coordinates, or a single astropy ``SkyCoord``."""

        def __init__(self):
            options = (
                IterableOf(Coordinate.WorldCoordinate(), min_size=2, max_size=2),
                SkyCoordParameter(),
            )
            super().__init__(*options, description="a pair of world coordinates, or a SkyCoord")

    class AngularSizePoint(Union):
        """A pair of angular sizes."""

        def __init__(self):
            options = (IterableOf(Size.AngularSize(), min_size=2, max_size=2),)
            super().__init__(*options, description="a pair of angular sizes with units")

    class CoordinatePoint(Union):
        """A pair of coordinates."""

        def __init__(self):
            options = (
                Point.NumericPoint(),
                Point.WorldCoordinatePoint(),
            )
            super().__init__(
                *options, description="a pair of finite numbers (pixels), a pair of world coordinates, or a SkyCoord"
            )

    class SizePoint(Union):
        """A pair of angular sizes."""

        def __init__(self):
            options = (
                Point.NumericPoint(),
                Point.AngularSizePoint(),
            )
            super().__init__(
                *options, description="a pair of finite numbers (pixels) or a pair of angular sizes with units"
            )

    def __init__(self):
        options = (
            self.NumericPoint(),
            self.WorldCoordinatePoint(),
            self.AngularSizePoint(),
        )
        super().__init__(
            *options, description="a pair of finite numbers, world coordinates, or angular sizes, or a SkyCoord"
        )


class PhysicalQuantity(Parameter):
    """A physical quantity with one documented unit, such as a rotation in degrees.

    It accepts a plain number in the documented unit (unless strict units are enabled, see :obj:`carta.units.set_strict_units`), a string with a unit, or an astropy quantity. The method converts the value with :obj:`carta.units.QuantityKind.value_in_unit`.

    Parameters
    ----------
    kind : :obj:`carta.units.QuantityKind`
        The kind of quantity, such as :obj:`carta.units.ANGLE`.

    Attributes
    ----------
    kind : :obj:`carta.units.QuantityKind`
        The kind of quantity.
    """

    def __init__(self, kind):
        self.kind = kind

    def validate(self, value, parent):
        """Check if the value can be converted to the documented unit.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        self.kind.value_in_unit(value)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        return self.kind.description


class Attr(str):
    """A wrapper for arguments to be passed to the :obj:`carta.validation.Evaluate` descriptor. These arguments are string names of properties on the parent object of the decorated method, which will be evaluated at runtime."""

    pass


class Attrs(str):
    """A wrapper for arguments to be passed to the :obj:`carta.validation.Evaluate` descriptor. These arguments are string names of properties on the parent object of the decorated method, which will be evaluated at runtime. Unlike `carta.validation.Attr`, the wrapped property is assumed to be an iterable which should be unpacked."""

    pass


class Evaluate(Parameter):
    """A descriptor which is constructed at runtime using properties of the parent object of the decorated method.

    Parameters
    ----------
    paramclass : a :obj:`carta.validation.Parameter` class
        The class of the parameter descriptor to construct.
    *args : iterable
        Positional arguments to pass to the constructor; either literals or :obj:`carta.validation.Attr` objects which will be evaluated from properties on the parent object at runtime.
    **kwargs : iterable
        Keyword arguments to pass to the constructor; either literals or :obj:`carta.validation.Attr` objects which will be evaluated from properties on the parent object at runtime.

    Attributes
    ----------
    paramclass : a :obj:`carta.validation.Parameter` class
        The class of the parameter descriptor to construct.
    args : iterable
        Positional arguments to pass to the constructor.
    kwargs : iterable
        Keyword arguments to pass to the constructor.
    """

    def __init__(self, paramclass, *args, **kwargs):
        self.paramclass = paramclass
        self.args = args
        self.kwargs = kwargs

    def validate(self, value, parent):
        """Validate the value after constructing the parameter descriptor object.

        See :obj:`carta.validation.Parameter.validate` for general information about this method.
        """
        args = []
        for arg in self.args:
            if isinstance(arg, Attr):
                args.append(getattr(parent, arg))
            elif isinstance(arg, Attrs):
                args.extend(getattr(parent, arg))
            else:
                args.append(arg)

        kwargs = {}
        for key, arg in self.kwargs.items():
            if isinstance(arg, Attr):
                kwargs[key] = getattr(parent, arg)
            else:
                kwargs[key] = arg

        param = self.paramclass(*args, **kwargs)
        param.validate(value, parent)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor.

        Returns
        -------
        string
            The description.
        """
        args = list(self.args)
        for i, arg in enumerate(args):
            if isinstance(arg, Attr):
                args[i] = f"self.{arg}"
            elif isinstance(arg, Attrs):
                args[i] = f"*self.{arg}"

        kwargs = dict(self.kwargs)
        for key, arg in self.kwargs.items():
            if isinstance(arg, Attr):
                kwargs[key] = f"self.{arg}"

        # This is a bit magic, and relies on the lack of any kind of type checking in the constructors
        param = self.paramclass(*args, **kwargs)
        return f"{param.description}, evaluated at runtime"


def validate(*vargs: Parameter) -> _Callable[[_F], _F]:
    """The function which returns the decorator used to validate method parameters.

    It is assumed that the function to be decorated is an object method and the first parameter is ``self``; this parameter is therefore ignored by the decorator. The remaining positional and keyword-only parameters are validated in order using the provided descriptors. The descriptors are also combined pairwise with the parameter names in the signature of the original function to create a dictionary for validating keyword parameters.

    Functions with ``*args`` or ``**kwargs`` are not currently supported: use iterables and explicit keyword parameters instead.

    The decorator inserts the descriptions of the parameters into the docstring of the decorated function, if placeholders have been left for them in the original docstring. The descriptions are passed as positional parameters to :obj:`str.format`.

    The ``self`` parameter is passed into the validation method of each descriptor, so that checks can depend on properties to be evaluated at runtime (this is currently used by :obj:`carta.validation.Evaluate`).

    The decorated function raises a :obj:`carta.util.CartaValidationFailed` if one of the parameters fails to validate.

    Parameters
    ----------
    *vargs : iterable of :obj:`carta.validation.Parameter` objects
        Descriptors to be used to validate the function parameters, in the same order as the parameters.

    Returns
    -------
    function
        The decorator function.
    """

    def decorator(func: _F) -> _F:
        spec = inspect.getfullargspec(func)
        parameter_names = spec.args[1:] + spec.kwonlyargs
        kwvargs = {k: v for (k, v) in zip(parameter_names, vargs)}
        STRIP_OBJ = re.compile(":obj:`(.*?)`")
        STRIP_CODE = re.compile("``(.*?)``")
        PRESERVE = re.compile("(:obj:`.+?`|``.+?``)")
        ITALICISE = re.compile(r"^([\s.,]*)(.+?)([\s.,]*)$")

        positional_count = len(spec.args) - 1

        @functools.wraps(func)
        def newfunc(self, *args, **kwargs):
            if len(args) > positional_count:
                # Check this before validation, which would otherwise match surplus positional values against keyword-only descriptors.
                if positional_count == 0:
                    limit = "takes no positional arguments"
                else:
                    limit = f"takes at most {positional_count} positional argument{'s' if positional_count > 1 else ''}"
                hint = "; pass the remaining parameters by keyword" if spec.kwonlyargs else ""
                raise TypeError(f"{func.__name__}() {limit} but {len(args)} were given{hint}")
            try:
                for param, value in zip(vargs, args):
                    param.validate(value, self)
                for key, value in kwargs.items():
                    try:
                        param = kwvargs[key]
                        param.validate(value, self)
                    except KeyError:
                        raise CartaValidationFailed(f"Unexpected keyword parameter passed to {func.__name__}: {key}")
            except CartaValidationFailed:
                # This is also a ValueError, so re-raise it before the generic handler wraps it a second time.
                raise
            except (TypeError, ValueError, AttributeError) as e:
                # Strip out any documentation formatting from the descriptions
                msg = str(e)
                msg = STRIP_OBJ.sub(r"\1", msg)
                msg = STRIP_CODE.sub(r"\1", msg)
                raise CartaValidationFailed(f"Invalid function parameter passed to {func.__name__}: {msg}")
            return func(self, *args, **kwargs)

        # If descriptions contain formatting they are not formatted correctly by Sphinx
        def fix_description(s):
            parts = PRESERVE.split(s)
            if len(parts) == 1:
                return s
            for i, p in enumerate(parts):
                # Separators such as ", " between two preserved spans cannot be italicised.
                if PRESERVE.match(p) or not p.strip(" .,"):
                    continue
                parts[i] = ITALICISE.sub(r"\1*\2*\3", p)
            return "".join(parts)

        if newfunc.__doc__ is not None:
            newfunc.__doc__ = newfunc.__doc__.format(*(fix_description(p.description) for p in vargs))

        # Add a handle to the validation parameters to allow functions which call other functions to reuse parameters
        newfunc.VARGS = vargs

        return cast(_F, newfunc)

    return decorator


def all_optional(*vargs):
    """Wrapper to make all parameters in an iterable optional.

    For improved legibility in functions with many sequential optional parameters. Can also enable reuse of validation parameters in functions which call other functions.

    Parameters
    ----------
    *vargs : iterable of :obj:`carta.validation.Parameter` objects

    Returns
    -------
    iterable of :obj:`carta.validation.Parameter` objects
        The same parameters in the same order, but with all non-optional parameters made optional (that is, wrapped in a :obj:`carta.validation.NoneOr` parameter).
    """
    return tuple(NoneOr(param) if not isinstance(param, NoneOr) else param for param in vargs)


def requires_any_argument(*, ignore=()) -> _Callable[[_F], _F]:
    """The function which returns a decorator for methods whose parameters are all optional.

    A method which only changes the settings that it is given does nothing when it is called without any of them. The decorated method raises :obj:`carta.util.CartaValidationFailed` instead, so that a mistake in a script is reported instead of being ignored.

    The decorator must be placed above :obj:`carta.validation.validate`, so that it sees the signature of the original function.

    Parameters
    ----------
    ignore : iterable of strings, optional
        Names of parameters which do not select a setting, such as ``image_ids``. They are not counted.

    Returns
    -------
    function
        The decorator function.
    """

    def decorator(func: _F) -> _F:
        signature = inspect.signature(func)
        names = [name for name in list(signature.parameters)[1:] if name not in ignore]

        @functools.wraps(func)
        def newfunc(self, *args, **kwargs):
            try:
                bound = signature.bind(self, *args, **kwargs)
            except TypeError:
                # Let the method report the wrong arguments in the usual way.
                return func(self, *args, **kwargs)
            if all(bound.arguments.get(name) is None for name in names):
                raise CartaValidationFailed(
                    f"{type(self).__name__}.{func.__name__}() was called without any of its parameters, so it would change nothing. "
                    f"Pass at least one of: {', '.join(names)}."
                )
            return func(self, *args, **kwargs)

        return cast(_F, newfunc)

    return decorator


def vargs(*functions):
    """Helper function for extracting validation parameters from functions.

    For improved legibility in functions which reuse validation parameters from other functions.

    Parameters
    ----------
    *functions : iterable of functions

    Returns
    -------
    iterable of :obj:`carta.validation.Parameter` objects
        The validation parameters of the given functions, in order, unpacked into a 1D sequence.
    """
    return itertools.chain.from_iterable(f.VARGS for f in functions)
