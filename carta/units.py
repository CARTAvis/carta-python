"""This module provides helper objects for unit conversion."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numbers
import re
import math
from decimal import Decimal

from .constants import NumberFormat, SpatialAxis

if TYPE_CHECKING:
    from astropy.units import Quantity
    from .constants import CoordinateSystem


def _fixed_point(value):
    """Format a number without an exponent, because the frontend does not accept strings such as ``"5e-05"``."""
    # Twelve significant digits hide the rounding errors of unit conversions.
    text = format(Decimal(f"{float(value):.12g}"), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


class AngularSize:
    """An angular size.

    This class provides methods for parsing angular sizes with any known unit, and should not be instantiated directly. Child classes can be used directly if the unit is known.

    Child class instances have a string representation in a normalized format which can be parsed by the frontend.

    Attributes
    ----------
    value : number
        The size, in the unit of the child class.
    """

    FORMATS = {}
    """A mapping of units to angular size subclasses."""
    NAME = "angular size"
    """A descriptive name."""
    SYMBOL_UNIT_REGEX = ""
    """All recognised input units which are a single character long."""
    WORD_UNIT_REGEX = ""
    """All recognised input units which are multiple characters long."""

    def __init__(self, value: float) -> None:
        self.value = value

    def __init_subclass__(cls, **kwargs):
        """Automatically register subclasses corresponding to size units."""
        super().__init_subclass__(**kwargs)
        cls._update_unit_regex(cls.INPUT_UNITS)

        for unit in cls.INPUT_UNITS:
            AngularSize.FORMATS[unit] = cls

        AngularSize._update_unit_regex(AngularSize.FORMATS.keys())

    @classmethod
    def _update_unit_regex(cls, units):
        """Update the unit regexes using the provided unit set."""
        symbols = {u for u in units if len(u) <= 1}
        words = units - symbols

        # A class without symbol units must not match a number without a unit.
        cls.SYMBOL_UNIT_REGEX = rf"^(-?\d+(?:\.\d+)?)({'|'.join(symbols)})\Z" if symbols else r"(?!)"
        cls.WORD_UNIT_REGEX = rf"^(-?\d+(?:\.\d+)?)\s*({'|'.join(words)})\Z"

    @classmethod
    def valid(cls, value: str) -> bool:
        """Whether the input string is a numeric value followed by an angular size unit.

        A number without a unit is not accepted. Permitted unit strings and their mappings to normalized units are stored in subclasses of :obj:`carta.units.AngularSize`. Whitespace is permitted after the number and before a unit which is a word, but not before a single-character unit.

        This method may also be used from child classes if a specific format is required.

        Parameters
        ----------
        value : string
            The input string.

        Returns
        -------
        boolean
            Whether the input string is an angular size.
        """
        return cls._match(value) is not None

    @classmethod
    def _match(cls, value):
        """Match a string with a finite number and a unit, or return None.

        Units are matched without regard to case, but only ASCII letters are folded, so that every matched unit is in :obj:`carta.units.AngularSize.FORMATS` when it is lowercased.
        """
        m = re.match(cls.WORD_UNIT_REGEX, value, re.IGNORECASE | re.ASCII) or re.match(
            cls.SYMBOL_UNIT_REGEX, value, re.IGNORECASE | re.ASCII
        )
        if m is None or not math.isfinite(float(m.group(1))):
            return None
        return m

    @classmethod
    def from_string(cls, value: str) -> AngularSize:
        """Construct an angular size object from a string.

        A number without a unit is not accepted. Permitted unit strings and their mappings to normalized units are stored in subclasses of :obj:`carta.units.AngularSize`. Whitespace is permitted after the number and before a unit which is a word, but not before a single-character unit.

        This method may also be used from child classes if a specific format is required.

        Parameters
        ----------
        value : string
            The string representation of the angular size.

        Returns
        -------
        :obj:`carta.units.AngularSize`
            The angular size object.

        Raises
        ------
        ValueError
            If the angular size string is not in a recognized format.
        """
        m = cls._match(value)
        if m is None:
            raise ValueError(f"{repr(value)} is not in a recognized {cls.NAME} format.")
        value, unit = m.groups()
        if cls is AngularSize:
            # The unit is matched without regard to case, but the units are stored in lowercase.
            return cls.FORMATS[unit.lower()](float(value))
        return cls(float(value))

    @classmethod
    def from_arcsec(cls, arcsec: float) -> AngularSize:
        """Construct an angular size object from a numeric value in arcseconds.

        If this method is called on the parent :obj:`carta.units.AngularSize` class, it will automatically guess the most appropriate unit subclass. If it is called on a unit subclass, it will return an instance of that subclass.

        Parameters
        ----------
        arcsec : float
            The angular size in arcseconds.

        Returns
        -------
        :obj:`carta.units.AngularSize` object
            The angular size object.
        """

        if cls is AngularSize:
            if arcsec < 0.002:
                unit = MilliarcsecSize
            elif arcsec < 120:
                unit = ArcsecSize
            elif arcsec < 7200:
                unit = ArcminSize
            else:
                unit = DegreesSize
        else:
            unit = cls

        return unit(arcsec / unit.ARCSEC_FACTOR)

    def __str__(self):
        """The canonical string representation of this size."""
        if type(self) is AngularSize:
            raise NotImplementedError()
        value = self.value * self.FACTOR
        return f"{_fixed_point(value)}{self.OUTPUT_UNIT}"

    @property
    def arcsec(self) -> float:
        """The numeric value in arcseconds.

        Returns
        -------
        float
            The numeric value of this angular size, in arcseconds.
        """
        if type(self) is AngularSize:
            raise NotImplementedError()
        return self.value * self.ARCSEC_FACTOR


class DegreesSize(AngularSize):
    """An angular size in degrees."""

    NAME = "degree"
    """A descriptive name."""
    INPUT_UNITS = {"deg", "degree", "degrees"}
    """All recognised input unit strings."""
    OUTPUT_UNIT = "deg"
    """The canonical output unit string."""
    FACTOR = 1
    """The scaling factor to use when representing the value using the output unit."""
    ARCSEC_FACTOR = 3600
    """The scaling factor to use when converting the value to arcseconds."""


class ArcminSize(AngularSize):
    """An angular size in arcminutes."""

    NAME = "arcminute"
    """A descriptive name."""
    INPUT_UNITS = {"'", "arcminutes", "arcminute", "arcmin", "amin", "′"}
    """All recognised input unit strings."""
    OUTPUT_UNIT = "'"
    """The canonical output unit string."""
    FACTOR = 1
    """The scaling factor to use when representing the value using the output unit."""
    ARCSEC_FACTOR = 60
    """The scaling factor to use when converting the value to arcseconds."""


class ArcsecSize(AngularSize):
    """An angular size in arcseconds."""

    NAME = "arcsecond"
    """A descriptive name."""
    INPUT_UNITS = {'"', "arcseconds", "arcsecond", "arcsec", "asec", "″"}
    """All recognised input unit strings."""
    OUTPUT_UNIT = '"'
    """The canonical output unit string."""
    FACTOR = 1
    """The scaling factor to use when representing the value using the output unit."""
    ARCSEC_FACTOR = FACTOR
    """The scaling factor to use when converting the value to arcseconds."""


class MilliarcsecSize(AngularSize):
    """An angular size in milliarcseconds."""

    NAME = "milliarcsecond"
    """A descriptive name."""
    INPUT_UNITS = {"milliarcseconds", "milliarcsecond", "milliarcsec", "mas"}
    """All recognised input unit strings."""
    OUTPUT_UNIT = '"'
    """The canonical output unit string."""
    FACTOR = 1e-3
    """The scaling factor to use when representing the value using the output unit."""
    ARCSEC_FACTOR = FACTOR
    """The scaling factor to use when converting the value to arcseconds."""


class MicroarcsecSize(AngularSize):
    """An angular size in microarcseconds."""

    NAME = "microarcsecond"
    """A descriptive name."""
    INPUT_UNITS = {"microarcseconds", "microarcsecond", "microarcsec", "µas", "μas", "uas"}
    """All recognised input unit strings."""
    OUTPUT_UNIT = '"'
    """The canonical output unit string."""
    FACTOR = 1e-6
    """The scaling factor to use when representing the value using the output unit."""
    ARCSEC_FACTOR = FACTOR
    """The scaling factor to use when converting the value to arcseconds."""


class WorldCoordinate:
    """A world coordinate."""

    FMT = None
    """The number format."""
    FORMATS = {}
    """A mapping of number formats to world coordinate subclasses."""

    def __init_subclass__(cls, **kwargs):
        """Automatically register subclasses corresponding to number formats."""
        super().__init_subclass__(**kwargs)
        if isinstance(cls.FMT, NumberFormat):
            super(cls, cls).FORMATS[cls.FMT] = cls

    @classmethod
    def valid(cls, value):
        """Whether the input string is a world coordinate string in any of the recognised formats.

        Coordinates may be provided in HMS or DMS format (with colons or letters as separators), or in degrees (with or without an explicit unit). Permitted degree unit strings are stored in :obj:`carta.units.DegreesCoordinate.DEGREE_UNITS`.

        Parameters
        ----------
        value : string
            The input string.

        Returns
        -------
        boolean
            Whether the input string is a valid world coordinate.
        """
        if cls is WorldCoordinate:
            return any(fmt.valid(value) for fmt in cls.FORMATS.values())
        return any(re.match(exp, value, re.IGNORECASE) for exp in cls.REGEX.values())

    @classmethod
    def with_format(cls, fmt):
        """Return the subclass of :obj:`carta.units.WorldCoordinate` corresponding to the specified format."""
        if isinstance(fmt, NumberFormat):
            return cls.FORMATS[fmt]
        raise ValueError(f"Unknown number format: {fmt}")

    @classmethod
    def from_string(cls, value, axis):
        """Construct a world coordinate object from a string.

        This is implemented in subclasses corresponding to different formats.

        Parameters
        ----------
        value : string
            The input string.
        axis : :obj:`carta.constants.SpatialAxis`
            The spatial axis of this coordinate.

        Returns
        -------
        :obj:`carta.units.WorldCoordinate`
            The coordinate object.
        """
        raise NotImplementedError()


class DegreesCoordinate(WorldCoordinate):
    """A world coordinate in decimal degree format.

    Attributes
    ----------
    degrees : number
        The coordinate, in degrees.
    """

    FMT = NumberFormat.DEGREES
    """The number format."""
    DEGREE_UNITS = DegreesSize.INPUT_UNITS
    """All recognised degree units."""
    REGEX = {
        "DEGREE_UNIT": rf"^(-?\d+(?:\.\d+)?)\s*({'|'.join(DEGREE_UNITS)})\Z",
        "DECIMAL": r"^-?\d+(\.\d+)?\Z",
    }
    """All recognised input string formats."""

    @classmethod
    def from_string(cls, value, axis):
        """Construct a world coordinate object in decimal degree format from a string.

        Coordinates may be provided with or without an explicit unit. Permitted degree unit strings are stored in :obj:`carta.units.DegreesCoordinate.DEGREE_UNITS`.

        Parameters
        ----------
        value : string
            The input string.
        axis : :obj:`carta.constants.SpatialAxis`
            The spatial axis of this coordinate.

        Returns
        -------
        :obj:`carta.units.DegreesCoordinate`
            The coordinate object.
        """
        m = re.match(cls.REGEX["DECIMAL"], value, re.IGNORECASE)
        if m is not None:
            fvalue = float(value)
        else:
            m = re.match(cls.REGEX["DEGREE_UNIT"], value, re.IGNORECASE)
            if m is not None:
                fvalue = float(m.group(1))
            else:
                raise ValueError(f"Coordinate string {value} does not match expected format {cls.FMT}.")

        if axis == SpatialAxis.X and not 0 <= fvalue < 360:
            raise ValueError(f"Degrees coordinate string {value} is outside the permitted longitude range [0, 360).")
        if axis == SpatialAxis.Y and not -90 <= fvalue <= 90:
            raise ValueError(f"Degrees coordinate string {value} is outside the permitted latitude range [-90, 90].")

        return cls(fvalue)

    def __init__(self, degrees):
        self.degrees = degrees

    def __str__(self):
        """The canonical string representation of this coordinate."""
        return f"{self.degrees:g}"


class SexagesimalCoordinate(WorldCoordinate):
    """A world coordinate in sexagesimal format.

    This class contains common functionality for parsing the HMS and DMS formats.

    Attributes
    ----------
    hours_or_degrees : number
        The hours of an HMS coordinate, or the degrees of a DMS coordinate.
    minutes : number
        The minutes.
    seconds : number
        The seconds.
    """

    @classmethod
    def from_string(cls, value, axis):
        """Construct a world coordinate object in sexagesimal format from a string.

        Coordinates may be provided in HMS or DMS format with colons or letters as separators. The value range will be validated for the provided spatial axis.

        Parameters
        ----------
        value : string
            The input string.
        axis : :obj:`carta.constants.SpatialAxis`
            The spatial axis of this coordinate.

        Returns
        -------
        :obj:`carta.units.SexagesimalCoordinate`
            The coordinate object.
        """

        def to_float(strs):
            return tuple(0 if s is None else float(s) for s in strs)

        m = re.match(cls.REGEX["COLON"], value, re.IGNORECASE)
        if m is not None:
            return cls(*to_float(m.groups()))

        m = re.match(cls.REGEX["LETTER"], value, re.IGNORECASE)
        if m is not None:
            return cls(*to_float(m.groups()))

        raise ValueError(f"Coordinate string {value} does not match expected format {cls.FMT}.")

    def __init__(self, hours_or_degrees, minutes, seconds):
        self.hours_or_degrees = hours_or_degrees
        self.minutes = minutes
        self.seconds = seconds

    def __str__(self):
        """The canonical string representation of this coordinate."""
        fractional_seconds, whole_seconds = math.modf(self.seconds)
        fraction_string = f"{fractional_seconds:g}".lstrip("0") if fractional_seconds else ""
        return f"{self.hours_or_degrees:g}:{self.minutes:0>2.0f}:{whole_seconds:0>2.0f}{fraction_string}"

    def as_tuple(self):
        """The tuple representation of this coordinate."""
        return self.hours_or_degrees, self.minutes, self.seconds


class HMSCoordinate(SexagesimalCoordinate):
    """A world coordinate in HMS format."""

    FMT = NumberFormat.HMS
    """The number format."""
    # Temporarily allow negative H values to account for frontend custom format oddity
    REGEX = {
        "COLON": r"^(-?(?:\d|[01]\d|2[0-3]))?:([0-5]?\d)?:([0-5]?\d(?:\.\d+)?)?\Z",
        "LETTER": r"^(?:(-?(?:\d|[01]\d|2[0-3]))h)?(?:([0-5]?\d)m)?(?:([0-5]?\d(?:\.\d+)?)s)?\Z",
    }
    """All recognised input string formats."""

    @classmethod
    def from_string(cls, value, axis):
        """Construct a world coordinate object in HMS format from a string.

        Coordinates may be provided in HMS format with colons or letters as separators. The value range will be validated for the provided spatial axis.

        Parameters
        ----------
        value : string
            The input string.
        axis : :obj:`carta.constants.SpatialAxis`
            The spatial axis of this coordinate.

        Returns
        -------
        :obj:`carta.units.HMSCoordinate`
            The coordinate object.
        """
        H, M, S = super().from_string(value, axis).as_tuple()

        if axis == SpatialAxis.X and not 0 <= H < 24:
            raise ValueError(
                f"HMS coordinate string {value} is outside the permitted longitude range [0:00:00, 24:00:00)."
            )

        if axis == SpatialAxis.Y:  # Temporary; we can make this whole option invalid
            if H < -6 or H > 6 or ((H in (-6, 6)) and (M or S)):
                raise ValueError(
                    f"HMS coordinate string {value} is outside the permitted latitude range [-6:00:00, 6:00:00]."
                )

        return cls(H, M, S)


class DMSCoordinate(SexagesimalCoordinate):
    """A world coordinate in DMS format."""

    FMT = NumberFormat.DMS
    """The number format."""
    REGEX = {
        "COLON": r"^(-?\d+)?:([0-5]?\d)?:([0-5]?\d(?:\.\d+)?)?\Z",
        "LETTER": r"^(?:(-?\d+)d)?(?:([0-5]?\d)m)?(?:([0-5]?\d(?:\.\d+)?)s)?\Z",
    }
    """All recognised input string formats."""

    @classmethod
    def from_string(cls, value, axis):
        """Construct a world coordinate object in DMS format from a string.

        Coordinates may be provided in DMS format with colons or letters as separators. The value range will be validated for the provided spatial axis.

        Parameters
        ----------
        value : string
            The input string.
        axis : :obj:`carta.constants.SpatialAxis`
            The spatial axis of this coordinate.

        Returns
        -------
        :obj:`carta.units.DMSCoordinate`
            The coordinate object.
        """
        D, M, S = super().from_string(value, axis).as_tuple()

        if axis == SpatialAxis.X and not 0 <= D < 360:
            raise ValueError(
                f"DMS coordinate string {value} is outside the permitted longitude range [0:00:00, 360:00:00)."
            )

        if axis == SpatialAxis.Y:
            if D < -90 or D > 90 or ((D in (-90, 90)) and (M or S)):
                raise ValueError(
                    f"DMS coordinate string {value} is outside the permitted latitude range [-90:00:00, 90:00:00]."
                )

        return cls(D, M, S)


# STRICT UNITS

_strict_units = False


def set_strict_units(enabled: bool = True) -> None:
    """Require a unit for every physical quantity.

    By default, a parameter which is documented with one fixed unit, such as a rotation in degrees, also accepts a plain number in that unit. In strict mode, plain numbers other than zero are refused for these parameters, and the value must be given as a string with a unit (for example ``"30deg"``) or as an :obj:`astropy.units.Quantity`. This avoids mistakes such as passing a value in the wrong unit. Pixel positions and pixel sizes are not physical quantities, and are still given as plain numbers.

    The setting applies to the whole Python process. It is available as ``carta.set_strict_units``.

    Parameters
    ----------
    enabled : boolean
        Whether strict mode is enabled. The default is ``True``.
    """
    global _strict_units
    _strict_units = bool(enabled)


def strict_units() -> bool:
    """Whether strict mode for units is enabled.

    See :obj:`carta.units.set_strict_units`. This is available as ``carta.strict_units``.

    Returns
    -------
    boolean
        Whether plain numbers are refused for physical quantities.
    """
    return _strict_units


# ASTROPY OBJECTS
#
# astropy is optional, so its objects are recognised by their attributes instead of their classes.


def is_quantity(value: object) -> bool:
    """Whether a value looks like an :obj:`astropy.units.Quantity` (or an :obj:`astropy.coordinates.Angle`).

    Parameters
    ----------
    value : object
        The value to check.

    Returns
    -------
    boolean
        Whether the value has a ``unit`` and a ``to_value`` method.
    """
    return not isinstance(value, (str, bytes)) and hasattr(value, "unit") and callable(getattr(value, "to_value", None))


def is_skycoord(value: object) -> bool:
    """Whether a value looks like a scalar :obj:`astropy.coordinates.SkyCoord`.

    Parameters
    ----------
    value : object
        The value to check.

    Returns
    -------
    boolean
        Whether the value has a ``frame``, a ``spherical`` representation and a ``transform_to`` method, and holds a single position.
    """
    if isinstance(value, (str, bytes)) or not all(hasattr(value, a) for a in ("frame", "spherical", "transform_to")):
        return False
    return getattr(value, "isscalar", True)


def is_angle_quantity(value: object) -> bool:
    """Whether a value looks like an astropy quantity with an angle unit.

    Parameters
    ----------
    value : object
        The value to check.

    Returns
    -------
    boolean
        Whether the value is a single finite quantity which can be converted to degrees.
    """
    if not is_quantity(value) or not getattr(value, "isscalar", True):
        return False
    try:
        _quantity_value(value, "deg")
    except ValueError:
        return False
    return True


def _is_number(value):
    """Whether a value is a real number, such as an int, a float or a numpy number, but not a boolean."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return False
    # numpy registers its time intervals (timedelta64) as integers.
    return getattr(getattr(value, "dtype", None), "kind", None) != "m"


def _is_finite(value):
    """Whether a number is finite. An integer which is too large for a float is not."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _quantity_value(value, unit, finite=True):
    """Convert a quantity-like value to a float in the given astropy unit string, or raise :obj:`ValueError`.

    The value must be finite unless *finite* is false.
    """
    try:
        result = float(value.to_value(unit))
    except Exception as e:
        raise ValueError(f"{value} cannot be converted to {unit}: {e}") from e
    if finite and not math.isfinite(result):
        raise ValueError(f"{value} is not finite.")
    return result


# PHYSICAL QUANTITIES


class QuantityKind:
    """A kind of physical quantity with one documented unit, such as an angle in degrees.

    This is used by :obj:`carta.validation.PhysicalQuantity` to validate parameters, and by :obj:`carta.units.QuantityKind.value_in_unit` to convert them.

    Parameters
    ----------
    name : string
        A descriptive name, such as ``"angle"``.
    unit : string
        The documented unit, as used in docstrings and sent to the frontend.
    astropy_unit : string
        The same unit as an astropy unit string.
    factors : dict
        A mapping of accepted unit strings (case-sensitive) to the factor which converts a value in that unit to the documented unit.
    example : string
        An example string with a unit, used in error messages.

    Attributes
    ----------
    name : string
        A descriptive name.
    unit : string
        The documented unit.
    astropy_unit : string
        The same unit as an astropy unit string.
    factors : dict
        A mapping of accepted unit strings to the factor which converts a value in that unit to the documented unit.
    example : string
        An example string with a unit.
    """

    def __init__(self, name, unit, astropy_unit, factors, example):
        self.name = name
        self.unit = unit
        self.astropy_unit = astropy_unit
        self.factors = factors
        self.example = example
        units = sorted(factors, key=len, reverse=True)
        self._regex = re.compile(
            r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*("
            + "|".join(re.escape(u) for u in units)
            + r")\s*$"
        )

    def parse_string(self, value):
        """Convert a string with a unit to a float in the documented unit.

        Parameters
        ----------
        value : string
            A number followed by one of the accepted units.

        Returns
        -------
        float
            The value in the documented unit.

        Raises
        ------
        ValueError
            If the string is not a number with an accepted unit.
        """
        m = self._regex.match(value)
        if m is None:
            raise ValueError(
                f"{value!r} is not {self.description}. Give a number with a unit, for example {self.example!r}."
            )
        number, unit = m.groups()
        return float(number) * self.factors[unit]

    def value_in_unit(self, value):
        """Convert an accepted value to a float in the documented unit.

        Parameters
        ----------
        value : number, string or quantity
            A plain number (in the documented unit), a string with a unit, or an astropy quantity.

        Returns
        -------
        float
            The value in the documented unit.

        Raises
        ------
        ValueError
            If the value cannot be converted, if it is not finite (NaN or infinity), or if it is a plain number and strict mode is enabled.
        """
        if _is_number(value):
            # Zero is the same in every unit, so it is accepted in strict mode too.
            if _strict_units and value != 0:
                raise ValueError(
                    f"{value!r} has no unit. Strict units are enabled, so give a unit, for example {self.example!r}."
                )
            result = float(value) if _is_finite(value) else math.nan
        elif isinstance(value, str):
            result = self.parse_string(value)
        elif is_quantity(value):
            # The check below gives a clearer message for a value which is not finite.
            result = _quantity_value(value, self.astropy_unit, finite=False)
        else:
            raise ValueError(f"{value!r} is not {self.description}.")
        if not math.isfinite(result):
            raise ValueError(f"{value!r} is not finite; give {self.description}.")
        return result

    @property
    def description(self):
        """A human-readable description of the accepted values.

        Returns
        -------
        string
            The description.
        """
        return f"a number in {self.unit}, a string with {('an' if self.name[0] in 'aeiou' else 'a')} {self.name} unit such as ``{self.example!r}``, or an astropy quantity"


ANGLE = QuantityKind(
    "angle",
    "degrees",
    "deg",
    {
        "deg": 1,
        "degree": 1,
        "degrees": 1,
        "°": 1,
        "rad": 180 / math.pi,
        "radian": 180 / math.pi,
        "radians": 180 / math.pi,
        "arcmin": 1 / 60,
        "arcminute": 1 / 60,
        "arcminutes": 1 / 60,
        "amin": 1 / 60,
        "'": 1 / 60,
        "′": 1 / 60,
        "arcsec": 1 / 3600,
        "arcsecond": 1 / 3600,
        "arcseconds": 1 / 3600,
        "asec": 1 / 3600,
        '"': 1 / 3600,
        "″": 1 / 3600,
        "mas": 1 / 3.6e6,
        "milliarcsec": 1 / 3.6e6,
        "milliarcsecond": 1 / 3.6e6,
        "milliarcseconds": 1 / 3.6e6,
        "uas": 1 / 3.6e9,
        "µas": 1 / 3.6e9,
        "μas": 1 / 3.6e9,
        "microarcsec": 1 / 3.6e9,
        "microarcsecond": 1 / 3.6e9,
        "microarcseconds": 1 / 3.6e9,
    },
    "30deg",
)
"""Angles, such as rotations, in degrees."""

VELOCITY = QuantityKind(
    "velocity",
    "km/s",
    "km/s",
    # "km / s" is how astropy writes km/s, for example in str(5 * u.km / u.s).
    {"km/s": 1, "km / s": 1, "km s-1": 1, "m/s": 1e-3, "m / s": 1e-3, "m s-1": 1e-3},
    "5 km/s",
)
"""Velocities, such as the velocity of a channel, in km/s."""

FREQUENCY = QuantityKind(
    "frequency",
    "Hz",
    "Hz",
    {"Hz": 1, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9, "THz": 1e12},
    "230.538 GHz",
)
"""Frequencies, such as the frequency of a channel, in Hz."""

# WORLD COORDINATES


class WorldValue:
    """One world coordinate value, such as a right ascension or a declination, in degrees.

    Methods which return world coordinates, such as :obj:`carta.image.Image.to_world_coordinate_points`, return pairs of these objects. They can be passed back to any method which accepts world coordinates, such as :obj:`carta.view.View.set_center`. They are deliberately not numbers, because a plain number is interpreted as a pixel position.

    The string representation is the value in degrees with a unit, for example ``"187.5deg"``, which is also accepted as input.

    Parameters
    ----------
    degrees : float
        The value in degrees.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.
    system : :obj:`carta.constants.CoordinateSystem` or ``None``
        The coordinate system in which the value is given, if known.

    Attributes
    ----------
    degrees : float
        The value in degrees.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.
    system : :obj:`carta.constants.CoordinateSystem` or ``None``
        The coordinate system in which the value is given, if known.
    """

    def __init__(self, degrees: float, axis: SpatialAxis, system: CoordinateSystem | None = None) -> None:
        self.degrees = float(degrees)
        self.axis = SpatialAxis(axis)
        self.system = system

    def __repr__(self):
        """A representation which shows the value, the axis and the coordinate system."""
        system = f", system={_system_name(self.system)!r}" if self.system is not None else ""
        return f"WorldValue({self.degrees!r}, axis={self.axis.value!r}{system})"

    def __str__(self):
        """The value in degrees with a unit, for example ``"187.5deg"``."""
        return f"{self.degrees:.12g}deg"

    def __eq__(self, other):
        """Compare the value, the axis and the coordinate system."""
        if not isinstance(other, WorldValue):
            return NotImplemented
        return (self.degrees, self.axis, self.system) == (other.degrees, other.axis, other.system)

    def __hash__(self):
        """Hash the value, the axis and the coordinate system."""
        return hash((self.degrees, self.axis, self.system))

    def to_quantity(self) -> Quantity:
        """The value as an :obj:`astropy.units.Quantity` in degrees.

        Returns
        -------
        :obj:`astropy.units.Quantity`
            The value in degrees.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        import astropy.units as u

        return self.degrees * u.deg


# Names of astropy frames which correspond to CARTA coordinate systems. ECLIPTIC is not listed,
# because the frontend's ecliptic system has no exact astropy equivalent here.
_ASTROPY_FRAMES = {"ICRS": "icrs", "FK5": "fk5", "FK4": "fk4", "GALACTIC": "galactic"}

_EQUATORIAL_SYSTEMS = {"ICRS", "FK5", "FK4"}


def _article(axis):
    """The indefinite article for the name of a spatial axis: "an X" but "a Y"."""
    return "an" if axis == SpatialAxis.X else "a"


_AST_EPOCH = re.compile(r"^\s*([BJ])?\s*(\d+(?:\.\d*)?)\s*$", re.IGNORECASE)


def _ast_epoch(value):
    """Convert an equinox or epoch string from AST, such as ``"1950.0"`` or ``"J2010"``, to the form astropy reads.

    AST reports a value before 1984 as a Besselian epoch and a later value as a Julian epoch, without a prefix. For example, the equinox J1975 of an FK5 header is reported as ``"1975.0007435379207"``, which is B1975.00074.

    Parameters
    ----------
    value : string or ``None``
        The value from AST.

    Returns
    -------
    string or ``None``
        The value with a ``B`` or ``J`` prefix, such as ``"J1975.0"``, or ``None`` if the value cannot be read.
    """
    match = _AST_EPOCH.match(value) if isinstance(value, str) else None
    if match is None:
        return None
    prefix, year = match.groups()
    if prefix is None:
        prefix = "B" if float(year) < 1984 else "J"
    return f"{prefix.upper()}{year}"


def _astropy_frame(name, equinox=None, epoch=None):
    """An astropy frame object for a frame name, with the equinox and epoch which CARTA uses.

    A frame given only by name keeps the equinox and obstime of the SkyCoord being transformed, so an FK5 SkyCoord with ``equinox="J1975"`` would not be precessed. CARTA uses J2000 for FK5 and B1950 for FK4 when one of them is set for the session. In AUTO it uses the equinox and epoch from the image header, which are passed as *equinox* and *epoch* in the form AST reports them.

    Parameters
    ----------
    name : string
        The astropy name of the frame: ``"icrs"``, ``"fk5"``, ``"fk4"`` or ``"galactic"``.
    equinox : string, optional
        The equinox from the image header, as AST reports it. Used for FK5 and FK4.
    epoch : string, optional
        The epoch from the image header, as AST reports it. Used for FK4.
    """
    from astropy.coordinates import FK4, FK5, ICRS, Galactic

    if name == "fk5":
        return FK5(equinox=_ast_epoch(equinox) or "J2000")
    if name == "fk4":
        return FK4(
            equinox=_ast_epoch(equinox) or "B1950",
            obstime=_ast_epoch(epoch) or "B1950",
        )
    return {"icrs": ICRS(), "galactic": Galactic()}[name]


def _system_name(system):
    """The name of a coordinate system, such as ``"ICRS"``, for an enum member, a string or ``None``."""
    if system is None:
        return None
    return str(getattr(system, "value", system))


_COLON = re.compile(r"^\s*([-+])?(\d+):(\d+):(\d+(?:\.\d*)?)\s*$")
_HMS_LETTERS = re.compile(r"^\s*([-+])?(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d*)?)s)?\s*$", re.IGNORECASE)
_DMS_LETTERS = re.compile(r"^\s*([-+])?(?:(\d+)d)?\s*(?:(\d+)m)?\s*(?:(\d+(?:\.\d*)?)s)?\s*$", re.IGNORECASE)
_DEGREES_WITH_UNIT = re.compile(
    r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(deg|degree|degrees|°)\s*$", re.IGNORECASE
)
_DEGREES = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*$")


def _sexagesimal(sign, a, b, c):
    if float(b or 0) >= 60 or float(c or 0) >= 60:
        raise ValueError("Minutes and seconds must be less than 60.")
    value = float(a or 0) + float(b or 0) / 60 + float(c or 0) / 3600
    return -value if sign == "-" else value


def _check_range(degrees, axis, original):
    if axis == SpatialAxis.Y and not -90 <= degrees <= 90:
        raise ValueError(f"{original!r} is outside the permitted latitude range [-90, 90] degrees.")
    if axis == SpatialAxis.X and not -360 < degrees < 360:
        raise ValueError(
            f"{original!r} is outside the permitted longitude range: it must be less than 360 degrees (24 hours) in size."
        )
    return degrees % 360 if axis == SpatialAxis.X else degrees


def world_string_degrees(value, axis, colon_hours):
    """Parse a world coordinate string given by the user and return the value in degrees.

    The accepted forms do not depend on the number format of the session:

    * degrees with a unit, for example ``"187.5deg"`` or ``"-30.2 degrees"``;
    * hours, minutes and seconds with letters, for example ``"12h30m00.5s"``;
    * degrees, minutes and seconds with letters, for example ``"-30d12m00s"``. A value with only minutes or seconds and no ``h``, such as ``"30m"``, is in arcminutes or arcseconds of angle, also for a right ascension;
    * sexagesimal values with colons, for example ``"12:30:00.5"``.

    Strings without a unit, such as ``"187.5"``, are refused, because they are ambiguous.

    Parameters
    ----------
    value : string
        The input string.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis of the value.
    colon_hours : boolean
        Whether a value with colons is in hours (``True``) or in degrees (``False``).

    Returns
    -------
    float
        The value in degrees.

    Raises
    ------
    ValueError
        If the string is not in a recognised form, or outside the range of the axis.
    """
    m = _DEGREES_WITH_UNIT.match(value)
    if m:
        return _check_range(float(m.group(1)), axis, value)

    m = _COLON.match(value)
    if m:
        degrees = _sexagesimal(*m.groups())
        return _check_range(degrees * 15 if colon_hours else degrees, axis, value)

    if re.search(r"h", value, re.IGNORECASE):
        m = _HMS_LETTERS.match(value)
        if m and any(m.groups()[1:]):
            return _check_range(_sexagesimal(*m.groups()) * 15, axis, value)
    elif re.search(r"d", value, re.IGNORECASE) or re.search(r"[ms]", value, re.IGNORECASE):
        m = _DMS_LETTERS.match(value)
        if m and any(m.groups()[1:]):
            return _check_range(_sexagesimal(*m.groups()), axis, value)

    if _DEGREES.match(value):
        raise ValueError(
            f"{value!r} has no unit. Give a world coordinate with a unit, for example '187.5deg', "
            "'12h30m00s' or '-30d00m00s'. A plain number is a pixel position."
        )
    raise ValueError(
        f"{value!r} is not a world coordinate. Use degrees with a unit (for example '187.5deg'), "
        "hours or degrees with letters ('12h30m00s', '-30d00m00s'), or values with colons ('12:30:00')."
    )


def is_world_string(value):
    """Whether a string is a world coordinate in one of the forms accepted by :obj:`carta.units.world_string_degrees`.

    Parameters
    ----------
    value : string
        The input string.

    Returns
    -------
    boolean
        Whether the string can be parsed for at least one of the two spatial axes.
    """
    for axis in (SpatialAxis.X, SpatialAxis.Y):
        for colon_hours in (False, True):
            try:
                world_string_degrees(value, axis, colon_hours)
                return True
            except ValueError:
                pass
    return False


def is_world_value(value):
    """Whether a value is a single world coordinate: a string accepted by :obj:`carta.units.world_string_degrees`, a :obj:`carta.units.WorldValue`, or an angle quantity.

    Parameters
    ----------
    value : object
        The value to check.

    Returns
    -------
    boolean
        Whether the value is a single world coordinate.
    """
    if isinstance(value, WorldValue):
        return math.isfinite(value.degrees)
    if isinstance(value, str):
        return is_world_string(value)
    if is_quantity(value):
        try:
            _quantity_value(value, "deg")
            return True
        except ValueError:
            return False
    return False


def colon_is_hours(axis, number_format, system):
    """Whether a world coordinate with colons is read as hours.

    Colons are read in the session's number format for the axis when it is sexagesimal. When the format is degrees, the right ascension of an equatorial system (ICRS, FK5 or FK4) is read as hours, and everything else as degrees.

    Parameters
    ----------
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.
    number_format : :obj:`carta.constants.NumberFormat` or ``None``
        The session's number format for the axis.
    system : string or ``None``
        The coordinate system used by the frontend.

    Returns
    -------
    boolean
        Whether the value is in hours.
    """
    if number_format == NumberFormat.HMS:
        return True
    if number_format == NumberFormat.DMS:
        return False
    return axis == SpatialAxis.X and _system_name(system) in _EQUATORIAL_SYSTEMS


def world_value_degrees(value, axis, number_format=None, system=None):
    """Convert one world coordinate given by the user to degrees.

    Parameters
    ----------
    value : string, :obj:`carta.units.WorldValue` or angle quantity
        The world coordinate.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.
    number_format : :obj:`carta.constants.NumberFormat` or ``None``
        The session's number format for the axis. It is only used to read values with colons.
    system : string or ``None``
        The coordinate system used by the frontend. It is used to read values with colons, and to check the system of a :obj:`carta.units.WorldValue`.

    Returns
    -------
    float
        The value in degrees.

    Raises
    ------
    ValueError
        If the value cannot be converted.
    """
    if isinstance(value, WorldValue):
        if value.axis is not None and SpatialAxis(value.axis) != SpatialAxis(axis):
            raise ValueError(
                f"{value!r} is {_article(SpatialAxis(value.axis))} {SpatialAxis(value.axis).value.upper()} coordinate, but it was given for the {SpatialAxis(axis).value.upper()} axis. "
                "Check the order of the coordinates."
            )
        if value.system is not None and system is not None and _system_name(value.system) != _system_name(system):
            raise ValueError(
                f"{value!r} is in the {_system_name(value.system)} system, but the session uses {_system_name(system)}. "
                "Set the coordinate system with session.wcs.global_.set_coordinate_system, or convert the value."
            )
        return _check_range(value.degrees, axis, value)
    if isinstance(value, str):
        return world_string_degrees(value, axis, colon_is_hours(axis, number_format, system))
    if is_quantity(value):
        return _check_range(_quantity_value(value, "deg"), axis, value)
    raise ValueError(f"{value!r} is not a world coordinate.")


def skycoord_degrees(value, system, frame=None):
    """Convert an :obj:`astropy.coordinates.SkyCoord` to longitude and latitude in degrees in the session's coordinate system.

    Parameters
    ----------
    value : :obj:`astropy.coordinates.SkyCoord`
        The position.
    system : string or ``None``
        The coordinate system used by the frontend.
    frame : astropy frame object, optional
        The frame to convert to. The default is the frame for *system* with the equinox which CARTA uses by default.

    Returns
    -------
    float
        The longitude in degrees.
    float
        The latitude in degrees.

    Raises
    ------
    ValueError
        If the session's coordinate system has no astropy equivalent.
    """
    if frame is None:
        name = _ASTROPY_FRAMES.get(_system_name(system))
        if name is None:
            raise ValueError(
                f"A SkyCoord cannot be converted to the {_system_name(system)} coordinate system. "
                "Set an ICRS, FK5, FK4 or galactic system with session.wcs.global_.set_coordinate_system, or give the coordinates as strings."
            )
        frame = _astropy_frame(name)
    converted = value.transform_to(frame).spherical
    return float(converted.lon.to_value("deg")) % 360, float(converted.lat.to_value("deg"))


def format_world_degrees(degrees, number_format, axis):
    """Format a value in degrees as a string in the given number format, which is the form the frontend expects.

    Parameters
    ----------
    degrees : float
        The value in degrees.
    number_format : :obj:`carta.constants.NumberFormat`
        The number format.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.

    Returns
    -------
    string
        The formatted value.
    """
    if number_format == NumberFormat.DEGREES:
        # Fixed-point notation, because the frontend does not accept exponents such as "5e-05".
        text = f"{degrees:.10f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    value = degrees / 15 if number_format == NumberFormat.HMS else degrees
    sign = "-" if value < 0 else ""
    value = abs(value)
    whole = int(value)
    minutes_float = (value - whole) * 60
    minutes = int(minutes_float)
    seconds = (minutes_float - minutes) * 60
    seconds = round(seconds, 6)
    if seconds >= 60:
        seconds -= 60
        minutes += 1
    if minutes >= 60:
        minutes -= 60
        whole += 1
    seconds_string = f"{seconds:09.6f}".rstrip("0").rstrip(".")
    if len(seconds_string.split(".")[0]) < 2:
        seconds_string = "0" + seconds_string
    return f"{sign}{whole}:{minutes:02d}:{seconds_string}"


def frontend_world_degrees(value, number_format, axis):
    """Parse a world coordinate string returned by the frontend in the given number format.

    Parameters
    ----------
    value : string
        The formatted value.
    number_format : :obj:`carta.constants.NumberFormat`
        The number format in which the frontend formatted it.
    axis : :obj:`carta.constants.SpatialAxis`
        The spatial axis.

    Returns
    -------
    float
        The value in degrees.

    Raises
    ------
    ValueError
        If the string cannot be parsed.
    """
    if number_format == NumberFormat.DEGREES:
        m = _DEGREES.match(value) or _DEGREES_WITH_UNIT.match(value)
        if m:
            return float(m.group(1))
    else:
        m = _COLON.match(value)
        if m:
            degrees = _sexagesimal(*m.groups())
            return degrees * 15 if number_format == NumberFormat.HMS else degrees
        hours = number_format == NumberFormat.HMS
        m = (_HMS_LETTERS if hours else _DMS_LETTERS).match(value)
        if m and any(m.groups()[1:]):
            degrees = _sexagesimal(*m.groups())
            return degrees * 15 if hours else degrees
    raise ValueError(f"Could not read the world coordinate {value!r} returned by the frontend.")


def angular_size_arcsec(value):
    """Convert an angular size given by the user to arcseconds.

    Parameters
    ----------
    value : string or quantity
        A string with an angular size unit, as accepted by :obj:`carta.units.AngularSize`, or an angle quantity.

    Returns
    -------
    float
        The size in arcseconds.

    Raises
    ------
    ValueError
        If the value cannot be converted.
    """
    if isinstance(value, str):
        return AngularSize.from_string(value).arcsec
    if is_quantity(value):
        return _quantity_value(value, "arcsec")
    raise ValueError(f"{value!r} is not an angular size.")
