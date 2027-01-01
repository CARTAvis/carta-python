"""The spectral axis of an image, and the conversion of velocities and frequencies to channels."""

import math
from typing import NamedTuple

from .constants import SpectralSystem, SpectralType, SpectralUnit
from .util import CartaValidationFailed

SPEED_OF_LIGHT = 299792458.0
"""The speed of light, in m/s."""

_SI_FACTORS = {
    SpectralUnit.KMS: 1e3,
    SpectralUnit.MS: 1,
    SpectralUnit.GHZ: 1e9,
    SpectralUnit.MHZ: 1e6,
    SpectralUnit.KHZ: 1e3,
    SpectralUnit.HZ: 1,
    SpectralUnit.M: 1,
    SpectralUnit.MM: 1e-3,
    SpectralUnit.UM: 1e-6,
    SpectralUnit.NM: 1e-9,
    SpectralUnit.ANGSTROM: 1e-10,
}
"""The factors which convert a value in each spectral unit to m/s, Hz or m."""

_SQUARED_UNITS = {
    SpectralUnit.M_SQUARE: SpectralUnit.M,
    SpectralUnit.MM_SQUARE: SpectralUnit.MM,
    SpectralUnit.UM_SQUARE: SpectralUnit.UM,
    SpectralUnit.NM_SQUARE: SpectralUnit.NM,
    SpectralUnit.ANGSTROM_SQUARE: SpectralUnit.ANGSTROM,
}
"""The units of squared wavelengths, which the GUI offers for wavelengths, and the unit of the wavelength."""

_EDGE_TOLERANCE = 1e-9
"""The fraction of a channel by which a value may lie beyond the half channel outside the axis, for rounding errors."""

_CONVERTIBLE_TYPES = (SpectralType.VRAD, SpectralType.VOPT, SpectralType.FREQ, SpectralType.WAVE)


class SpectralAxis(NamedTuple):
    """The spectral axis of an image, in the spectral coordinate and system which the image uses.

    These are the values which the GUI shows for the channels, for example in the animator.
    """

    values: tuple
    """The value of each channel, in *unit*. If the spectral coordinate is the channel, or if the image has no spectral axis, these are the channel indices. A channel without a value has ``None``."""
    spectral_type: SpectralType | None
    """The spectral coordinate type, or ``None`` if the image uses the coordinate of its file because CARTA cannot convert it, or if the image has no spectral axis, for example a cube whose third axis has no spectral type."""
    unit: SpectralUnit | None
    """The unit of the values, or ``None`` for a type without units or if *spectral_type* is ``None``."""
    system: SpectralSystem | None
    """The spectral system, or ``None`` if the image has none which CARTA can convert."""
    rest_frequency: float | None
    """The rest frequency in Hz, which is used to convert between velocities and frequencies, or ``None`` if the image has none."""


def _coordinate_value(axis, velocity=None, frequency=None):
    """Convert a velocity in km/s or a frequency in Hz to a value in the spectral coordinate and unit of *axis*.

    A velocity uses the convention of the coordinate if that is a velocity, and the radio convention otherwise.
    """
    kind = "velocity" if velocity is not None else "frequency"
    given = velocity if velocity is not None else frequency
    if not math.isfinite(given):
        raise CartaValidationFailed(f"The {kind} must be a finite number, not {given}.")
    spectral_type = axis.spectral_type
    if spectral_type not in _CONVERTIBLE_TYPES:
        coordinate = "the coordinate of its file" if spectral_type is None else spectral_type.description.lower()
        raise CartaValidationFailed(
            f"Cannot find a channel by {kind}, because the spectral coordinate of this image is {coordinate}. "
            "Set a velocity, frequency or vacuum wavelength coordinate with Image.set_spectral_coordinate first."
        )
    if _SQUARED_UNITS.get(axis.unit, axis.unit) not in _SI_FACTORS:
        raise CartaValidationFailed(
            f"Cannot find a channel by {kind}, because the spectral unit of this image is {axis.unit or 'not known'}."
        )

    def rest_frequency():
        rest = axis.rest_frequency
        if rest is None or not math.isfinite(rest) or rest <= 0:
            raise CartaValidationFailed(
                f"Cannot find a channel by {kind}, because this image has no rest frequency, "
                "which is needed to convert between velocities and frequencies."
            )
        return rest

    if velocity is not None:
        speed = velocity * 1e3
        if spectral_type in (SpectralType.VRAD, SpectralType.VOPT):
            value = speed
        else:
            freq = rest_frequency() * (1 - speed / SPEED_OF_LIGHT)
            if freq <= 0:
                raise CartaValidationFailed(f"A radio velocity of {velocity:g} km/s has no frequency.")
            value = freq if spectral_type == SpectralType.FREQ else SPEED_OF_LIGHT / freq
    else:
        if frequency <= 0:
            raise CartaValidationFailed(f"The frequency must be positive, not {frequency:g} Hz.")
        if spectral_type == SpectralType.FREQ:
            value = frequency
        elif spectral_type == SpectralType.WAVE:
            value = SPEED_OF_LIGHT / frequency
        elif spectral_type == SpectralType.VRAD:
            value = SPEED_OF_LIGHT * (1 - frequency / rest_frequency())
        else:
            value = SPEED_OF_LIGHT * (rest_frequency() / frequency - 1)
    if axis.unit in _SQUARED_UNITS:
        # Multiplied rather than raised to a power, so that a far too large wavelength becomes infinite and is refused
        # as outside the axis instead of raising OverflowError.
        wavelength = value / _SI_FACTORS[_SQUARED_UNITS[axis.unit]]
        return wavelength * wavelength
    return value / _SI_FACTORS[axis.unit]


def _frequency_text(frequency):
    """A frequency in Hz as a string in the largest unit up to GHz in which it is at least 1."""
    for unit, factor in (("GHz", 1e9), ("MHz", 1e6), ("kHz", 1e3)):
        if abs(frequency) >= factor:
            return f"{frequency / factor:g} {unit}"
    return f"{frequency:g} Hz"


def _nearest_channel(axis, velocity=None, frequency=None, plain_number=False):
    """The channel of *axis* whose value is nearest to a velocity in km/s or a frequency in Hz.

    A value which lies more than half a channel outside the axis is refused. If the frequency was given as a plain number (*plain_number*) and would be inside the axis in MHz or GHz, the message says so.
    """
    x = _coordinate_value(axis, velocity, frequency)
    channels = [(i, v) for i, v in enumerate(axis.values) if v is not None and math.isfinite(v)]
    if not channels:
        raise CartaValidationFailed("This image has no spectral values for its channels.")

    def half_channel(a, b):
        # Half the width of one channel, from two channels which can have channels without values between them.
        (i, u), (j, v) = a, b
        return abs(v - u) / (j - i) / 2 * (1 + _EDGE_TOLERANCE)

    first, last = channels[0][1], channels[-1][1]
    half_first = half_channel(channels[0], channels[1]) if len(channels) > 1 else 0
    half_last = half_channel(channels[-2], channels[-1]) if len(channels) > 1 else 0
    low, high = (first - half_first, last + half_last) if first <= last else (last - half_last, first + half_first)
    # Half of a narrow channel at a large value, such as a few kHz at 230 GHz, can be below the rounding error of the
    # value, so a few units in the last place are allowed too.
    rounding = 4 * math.ulp(max(abs(low), abs(high)))

    def inside(value):
        return low - rounding <= value <= high + rounding

    if not inside(x):
        requested = f"{velocity:g} km/s" if velocity is not None else _frequency_text(frequency)
        unit = f" {axis.unit}" if axis.unit else ""
        hint = ""
        if frequency is not None and plain_number:
            for factor, name in ((1e6, "MHz"), (1e9, "GHz")):
                try:
                    if inside(_coordinate_value(axis, None, frequency * factor)):
                        # The value is repeated exactly, so that the suggested string is the value which was given.
                        hint = (
                            f" A plain number is a frequency in Hz; if {frequency!r} is in {name}, "
                            f"give a string with a unit, such as '{frequency!r} {name}'."
                        )
                        break
                except CartaValidationFailed:
                    pass
        raise CartaValidationFailed(
            f"{requested} is outside the spectral axis of this image: it is {x:g}{unit} in the image's "
            f"{axis.spectral_type.description.lower()} coordinate, and the channels go from {first:g} to {last:g}{unit}.{hint}"
        )
    return min(channels, key=lambda channel: abs(channel[1] - x))[0]


def _value_frequency(axis, value):
    """Convert a value in the spectral coordinate and unit of *axis* to a frequency in Hz."""
    spectral_type = axis.spectral_type
    if spectral_type not in _CONVERTIBLE_TYPES:
        coordinate = "the coordinate of its file" if spectral_type is None else spectral_type.description.lower()
        raise CartaValidationFailed(
            f"Cannot find the frequencies of the channels, because the spectral coordinate of this image is {coordinate}. "
            "Set a velocity, frequency or vacuum wavelength coordinate with Image.set_spectral_coordinate first."
        )
    unit = _SQUARED_UNITS.get(axis.unit, axis.unit)
    if unit not in _SI_FACTORS:
        raise CartaValidationFailed(
            f"Cannot find the frequencies of the channels, because the spectral unit of this image is {axis.unit or 'not known'}."
        )
    if axis.unit in _SQUARED_UNITS and value < 0:
        raise CartaValidationFailed(
            f"Cannot find the frequencies of the channels, because the squared wavelength {value:g} {axis.unit} is negative."
        )
    si = (math.sqrt(value) if axis.unit in _SQUARED_UNITS else value) * _SI_FACTORS[unit]
    if spectral_type == SpectralType.FREQ:
        return si
    if spectral_type == SpectralType.WAVE:
        if si <= 0:
            raise CartaValidationFailed(
                f"Cannot find the frequencies of the channels, because the wavelength {si:g} m is not positive."
            )
        return SPEED_OF_LIGHT / si
    rest = axis.rest_frequency
    if rest is None or not math.isfinite(rest) or rest <= 0:
        raise CartaValidationFailed(
            "Cannot find the frequencies of the channels, because this image has no rest frequency, "
            "which is needed to convert velocities to frequencies."
        )
    if spectral_type == SpectralType.VRAD:
        return rest * (1 - si / SPEED_OF_LIGHT)
    if si <= -SPEED_OF_LIGHT:
        raise CartaValidationFailed(
            f"Cannot find the frequencies of the channels, because the optical velocity {si / 1e3:g} km/s is not above -c."
        )
    return rest / (1 + si / SPEED_OF_LIGHT)


def _value_velocity(axis, value):
    """Convert a value in the spectral coordinate and unit of *axis* to a velocity in km/s, and say which kind it is.

    The kind is ``"optical"`` if the coordinate is the optical velocity, and otherwise ``"radio"``, as in :obj:`carta.image.Image.find_channel`. The velocity is ``None`` without a rest frequency, unless the coordinate is a velocity itself.
    """
    spectral_type = axis.spectral_type
    kind = "optical" if spectral_type == SpectralType.VOPT else "radio"
    if spectral_type in (SpectralType.VRAD, SpectralType.VOPT) and axis.unit in _SI_FACTORS:
        return value * _SI_FACTORS[axis.unit] / 1e3, kind
    frequency, rest = _value_frequency(axis, value), axis.rest_frequency
    if rest is None or not math.isfinite(rest) or rest <= 0:
        return None, kind
    return SPEED_OF_LIGHT * (1 - frequency / rest) / 1e3, kind


def _frequency_range(axis):
    """The range of frequencies in Hz which the channels of *axis* cover, including half a channel beyond the first and the last channel."""
    channels = [(i, v) for i, v in enumerate(axis.values) if v is not None and math.isfinite(v)]
    if len(channels) < 2:
        raise CartaValidationFailed("This image has fewer than two channels with spectral values.")
    (i, first), (j, second) = channels[0], channels[1]
    (k, before_last), (n, last) = channels[-2], channels[-1]
    start = first - (second - first) / (j - i) / 2
    end = last + (last - before_last) / (n - k) / 2
    frequencies = sorted((_value_frequency(axis, start), _value_frequency(axis, end)))
    return frequencies[0], frequencies[1]
