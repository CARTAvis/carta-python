import math

import pytest

from carta.constants import SpectralSystem as SS, SpectralType as ST, SpectralUnit as SU
from carta.spectral import SPEED_OF_LIGHT as C, SpectralAxis, _coordinate_value, _nearest_channel, _value_velocity
from carta.util import CartaValidationFailed

REST = 230.538e9


def axis(spectral_type, unit, values=(0.0, 1.0), rest=REST):
    return SpectralAxis(tuple(values), spectral_type, unit, SS.LSRK, rest)


# CONVERSION TO THE COORDINATE OF THE IMAGE


@pytest.mark.parametrize(
    "spectral_type,unit,velocity,frequency,expected",
    [
        # Velocities in a velocity coordinate only change their unit.
        (ST.VRAD, SU.KMS, 5, None, 5),
        (ST.VRAD, SU.MS, 5, None, 5000),
        (ST.VOPT, SU.KMS, -3, None, -3),
        # A velocity in a frequency or wavelength coordinate is a radio velocity.
        (ST.FREQ, SU.GHZ, 0, None, REST / 1e9),
        (ST.FREQ, SU.HZ, 100, None, REST * (1 - 1e5 / C)),
        (ST.WAVE, SU.MM, 0, None, C / REST * 1e3),
        # Frequencies.
        (ST.FREQ, SU.MHZ, None, 230e9, 230e3),
        (ST.WAVE, SU.ANGSTROM, None, 3e14, C / 3e14 * 1e10),
        (ST.VRAD, SU.KMS, None, REST * (1 - 1e4 / C), 10),
        (ST.VOPT, SU.KMS, None, REST / (1 + 1e4 / C), 10),
        (ST.VRAD, SU.MS, None, REST, 0),
    ],
)
def test_coordinate_value(spectral_type, unit, velocity, frequency, expected):
    value = _coordinate_value(axis(spectral_type, unit), velocity, frequency)
    assert math.isclose(value, expected, rel_tol=1e-12, abs_tol=1e-9)


@pytest.mark.parametrize(
    "spectral_type,unit,coordinate",
    [
        (ST.CHANNEL, None, "channel"),
        (ST.AWAV, SU.MM, "air wavelength"),
        (None, None, "the coordinate of its file"),
    ],
)
def test_coordinate_value_refuses_other_coordinates(spectral_type, unit, coordinate):
    with pytest.raises(CartaValidationFailed) as e:
        _coordinate_value(axis(spectral_type, unit), velocity=5)
    assert f"is {coordinate}" in str(e.value)
    assert "set_spectral_coordinate" in str(e.value)


@pytest.mark.parametrize("rest", [None, 0, math.nan])
@pytest.mark.parametrize(
    "spectral_type,unit,velocity,frequency",
    [(ST.FREQ, SU.GHZ, 5, None), (ST.WAVE, SU.MM, 5, None), (ST.VRAD, SU.KMS, None, 1e9), (ST.VOPT, SU.KMS, None, 1e9)],
)
def test_coordinate_value_needs_rest_frequency(rest, spectral_type, unit, velocity, frequency):
    with pytest.raises(CartaValidationFailed, match="no rest frequency"):
        _coordinate_value(axis(spectral_type, unit, rest=rest), velocity, frequency)


@pytest.mark.parametrize(
    "spectral_type,unit,velocity,frequency",
    [(ST.VRAD, SU.KMS, 5, None), (ST.FREQ, SU.GHZ, None, 1e9), (ST.WAVE, SU.MM, None, 1e9)],
)
def test_coordinate_value_without_rest_frequency_when_none_is_needed(spectral_type, unit, velocity, frequency):
    _coordinate_value(axis(spectral_type, unit, rest=None), velocity, frequency)


def test_coordinate_value_refuses_velocity_without_frequency():
    with pytest.raises(CartaValidationFailed, match="has no frequency"):
        _coordinate_value(axis(ST.FREQ, SU.GHZ), velocity=C / 1e3)


@pytest.mark.parametrize("frequency", [0, -1e9])
def test_coordinate_value_refuses_non_positive_frequency(frequency):
    with pytest.raises(CartaValidationFailed, match="must be positive"):
        _coordinate_value(axis(ST.FREQ, SU.GHZ), frequency=frequency)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("kind", ["velocity", "frequency"])
@pytest.mark.parametrize(
    "spectral_type,unit", [(ST.VRAD, SU.KMS), (ST.VOPT, SU.KMS), (ST.FREQ, SU.GHZ), (ST.WAVE, SU.MM)]
)
def test_coordinate_value_refuses_values_which_are_not_finite(value, kind, spectral_type, unit):
    with pytest.raises(CartaValidationFailed, match=f"{kind} must be a finite number"):
        _coordinate_value(axis(spectral_type, unit), **{kind: value})


@pytest.mark.parametrize(
    "unit,factor",
    [(SU.M_SQUARE, 1), (SU.MM_SQUARE, 1e-6), (SU.UM_SQUARE, 1e-12), (SU.NM_SQUARE, 1e-18), (SU.ANGSTROM_SQUARE, 1e-20)],
)
def test_coordinate_value_of_a_squared_wavelength(unit, factor):
    # The GUI can show a wavelength axis as squared wavelengths.
    wavelength = C / 230e9
    assert math.isclose(_coordinate_value(axis(ST.WAVE, unit), frequency=230e9), wavelength**2 / factor)


@pytest.mark.parametrize("spectral_type,unit", [(ST.VRAD, None), (ST.FREQ, "furlong"), (ST.WAVE, "furlong^2")])
def test_coordinate_value_refuses_unknown_units(spectral_type, unit):
    with pytest.raises(CartaValidationFailed, match="spectral unit of this image"):
        _coordinate_value(axis(spectral_type, unit), velocity=5)


# NEAREST CHANNEL


@pytest.mark.parametrize(
    "values,velocity,expected",
    [
        ((0.0, 1.0, 2.0, 3.0), 1.4, 1),
        ((0.0, 1.0, 2.0, 3.0), 1.6, 2),
        ((3.0, 2.0, 1.0, 0.0), 1.4, 2),
        # Up to half a channel outside the axis.
        ((0.0, 1.0, 2.0, 3.0), -0.5, 0),
        ((0.0, 1.0, 2.0, 3.0), 3.5, 3),
        ((3.0, 2.0, 1.0, 0.0), 3.5, 0),
        ((3.0, 2.0, 1.0, 0.0), -0.5, 3),
        # A non-uniform axis, and channels without a value.
        ((0.0, 1.0, 5.0), 3.5, 2),
        ((None, 1.0, 2.0, None), 2.2, 2),
        ((7.0,), 7.0, 0),
    ],
)
def test_nearest_channel(values, velocity, expected):
    assert _nearest_channel(axis(ST.VRAD, SU.KMS, values), velocity=velocity) == expected


@pytest.mark.parametrize(
    "values,velocity",
    [
        ((0.0, 1.0, 2.0), -0.51),
        ((0.0, 1.0, 2.0), 2.51),
        ((2.0, 1.0, 0.0), 2.51),
        ((2.0, 1.0, 0.0), -0.51),
        ((7.0,), 7.1),
    ],
)
def test_nearest_channel_refuses_values_outside_the_axis(values, velocity):
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.VRAD, SU.KMS, values), velocity=velocity)
    message = str(e.value)
    assert f"{velocity:g} km/s is outside the spectral axis" in message
    assert f"go from {values[0]:g} to {values[-1]:g} km/s" in message
    assert "radio velocity coordinate" in message


def test_nearest_channel_message_gives_the_converted_value():
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=100e9)
    assert "100 GHz is outside the spectral axis of this image: it is 100 GHz in the image's frequency" in str(e.value)


def test_nearest_channel_message_converts_a_velocity():
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), velocity=0)
    assert f"0 km/s is outside the spectral axis of this image: it is {REST / 1e9:g} GHz" in str(e.value)


@pytest.mark.parametrize(
    "frequency,text", [(230.538e9, "230.538 GHz"), (1.5e6, "1.5 MHz"), (2e3, "2 kHz"), (12.0, "12 Hz")]
)
def test_frequency_text(frequency, text):
    from carta.spectral import _frequency_text

    assert _frequency_text(frequency) == text


def test_nearest_channel_without_values():
    with pytest.raises(CartaValidationFailed, match="no spectral values"):
        _nearest_channel(axis(ST.VRAD, SU.KMS, (None, None)), velocity=1)


def test_nearest_channel_with_a_missing_channel_at_the_edge():
    # A channel without a value does not make the half channel outside the axis wider.
    values = (10.0, None, 12.0, 13.0)
    assert _nearest_channel(axis(ST.VRAD, SU.KMS, values), velocity=9.6) == 0
    with pytest.raises(CartaValidationFailed, match="outside"):
        _nearest_channel(axis(ST.VRAD, SU.KMS, values), velocity=9.25)


def test_nearest_channel_at_the_edge_of_a_two_channel_axis():
    # The edge half a channel outside the axis is included despite rounding errors.
    assert _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=230.15e9) == 1
    assert _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=229.95e9) == 0


def test_nearest_channel_at_the_edge_of_a_narrow_channel():
    # Half of a 5 kHz channel at 230 GHz is below the rounding error of the frequency in GHz.
    narrow = axis(ST.FREQ, SU.GHZ, (230.0, 230.000005))
    assert _nearest_channel(narrow, frequency=230.0000075e9) == 1
    assert _nearest_channel(narrow, frequency=229.9999975e9) == 0
    with pytest.raises(CartaValidationFailed):
        _nearest_channel(narrow, frequency=230.00001e9)


def test_nearest_channel_refuses_a_far_too_large_squared_wavelength():
    with pytest.raises(CartaValidationFailed, match="outside the spectral axis"):
        _nearest_channel(axis(ST.WAVE, SU.MM_SQUARE), frequency=1e-160)


@pytest.mark.parametrize("frequency,unit", [(230050, "MHz"), (230.05, "GHz"), (230.0512345, "GHz")])
def test_nearest_channel_hints_at_mhz_or_ghz_for_a_plain_number(frequency, unit):
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=frequency, plain_number=True)
    assert f"if {frequency!r} is in {unit}, give a string with a unit, such as '{frequency!r} {unit}'" in str(e.value)


def test_nearest_channel_gives_no_hint_for_a_value_with_a_unit_or_far_away():
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=230.05, plain_number=False)
    assert "A plain number" not in str(e.value)
    with pytest.raises(CartaValidationFailed) as e:
        _nearest_channel(axis(ST.FREQ, SU.GHZ, (230.0, 230.1)), frequency=5, plain_number=True)
    assert "A plain number" not in str(e.value)


# THE VELOCITY OF A VALUE


@pytest.mark.parametrize(
    "spectral_type,unit,value,expected",
    [
        (ST.VRAD, SU.MS, 5000, (5, "radio")),
        (ST.VOPT, SU.KMS, 9000, (9000, "optical")),
        (ST.FREQ, SU.HZ, REST * (1 - 1e4 / C), (10, "radio")),
    ],
)
def test_the_velocity_of_a_value_is_the_one_which_find_channel_takes(spectral_type, unit, value, expected):
    velocity, kind = _value_velocity(axis(spectral_type, unit), value)
    assert (round(velocity, 6), kind) == expected
    assert math.isclose(_coordinate_value(axis(spectral_type, unit), velocity, None), value, rel_tol=1e-9)


def test_the_velocity_without_a_rest_frequency():
    assert _value_velocity(axis(ST.VOPT, SU.KMS, rest=None), 3) == (3, "optical")
    assert _value_velocity(axis(ST.FREQ, SU.HZ, rest=None), REST) == (None, "radio")
