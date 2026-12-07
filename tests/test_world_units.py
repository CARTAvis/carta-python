import math

import pytest

from carta.constants import CoordinateSystem as CS, NumberFormat as NF, SpatialAxis as SA
from carta.units import (
    ANGLE,
    AngularSize,
    WorldValue,
    angular_size_arcsec,
    colon_is_hours,
    format_world_degrees,
    frontend_world_degrees,
    is_angle_quantity,
    is_quantity,
    is_skycoord,
    is_world_value,
    set_strict_units,
    skycoord_degrees,
    strict_units,
    world_string_degrees,
    world_value_degrees,
)
from carta.validation import SkyCoordParameter
from tests.helpers import with_units


@pytest.mark.parametrize(
    "value,axis,colon_hours,expected",
    [
        ("187.5deg", SA.X, False, 187.5),
        ("-30.5 degrees", SA.Y, False, -30.5),
        ("-10deg", SA.X, False, 350),
        ("12h30m", SA.X, False, 187.5),
        ("12h30m00.5s", SA.X, False, 187.5 + 0.5 * 15 / 3600),
        ("-30d30m", SA.Y, False, -30.5),
        ("-0d30m", SA.Y, False, -0.5),
        ("12:30:00", SA.X, True, 187.5),
        ("12:30:00", SA.X, False, 12.5),
        ("-00:30:00", SA.Y, False, -0.5),
    ],
)
def test_world_string_degrees(value, axis, colon_hours, expected):
    assert world_string_degrees(value, axis, colon_hours) == pytest.approx(expected)


@pytest.mark.parametrize(
    "value,axis,error",
    [
        ("187.5", SA.X, "has no unit"),
        ("abc", SA.X, "is not a world coordinate"),
        ("100deg", SA.Y, "outside the permitted latitude range"),
        ("12:60:00", SA.X, "less than 60"),
    ],
)
def test_world_string_degrees_invalid(value, axis, error):
    with pytest.raises(ValueError, match=error):
        world_string_degrees(value, axis, True)


@pytest.mark.parametrize(
    "axis,number_format,system,expected",
    [
        (SA.X, NF.HMS, CS.GALACTIC, True),
        (SA.X, NF.DMS, CS.ICRS, False),
        (SA.X, NF.DEGREES, CS.ICRS, True),
        (SA.X, NF.DEGREES, "FK5", True),
        (SA.X, NF.DEGREES, CS.GALACTIC, False),
        (SA.Y, NF.DEGREES, CS.ICRS, False),
        (SA.X, NF.DEGREES, None, False),
    ],
)
def test_colon_is_hours(axis, number_format, system, expected):
    assert colon_is_hours(axis, number_format, system) == expected


@pytest.mark.parametrize(
    "degrees,number_format,axis,expected",
    [
        (187.5, NF.DEGREES, SA.X, "187.5"),
        (187.5, NF.HMS, SA.X, "12:30:00"),
        (-30.5, NF.DMS, SA.Y, "-30:30:00"),
        (-0.5, NF.DMS, SA.Y, "-0:30:00"),
        (10.000277777777777, NF.DMS, SA.Y, "10:00:01"),
        (59.99999999999, NF.DMS, SA.Y, "60:00:00"),
        (187.5 + 0.5 * 15 / 3600, NF.HMS, SA.X, "12:30:00.5"),
    ],
)
def test_format_world_degrees(degrees, number_format, axis, expected):
    assert format_world_degrees(degrees, number_format, axis) == expected


@pytest.mark.parametrize(
    "value,number_format,axis,expected",
    [
        ("187.5", NF.DEGREES, SA.X, 187.5),
        ("12:30:00.000", NF.HMS, SA.X, 187.5),
        ("-30:30:00.00", NF.DMS, SA.Y, -30.5),
        ("12h30m00s", NF.HMS, SA.X, 187.5),
    ],
)
def test_frontend_world_degrees(value, number_format, axis, expected):
    assert frontend_world_degrees(value, number_format, axis) == pytest.approx(expected)


def test_frontend_world_degrees_invalid():
    with pytest.raises(ValueError, match="returned by the frontend"):
        frontend_world_degrees("nonsense", NF.HMS, SA.X)


@pytest.mark.parametrize("degrees", [0, 0.1, 187.5, 359.9999, 123.456789])
@pytest.mark.parametrize("number_format", [NF.DEGREES, NF.HMS, NF.DMS])
def test_format_and_parse_round_trip(degrees, number_format):
    text = format_world_degrees(degrees, number_format, SA.X)
    assert frontend_world_degrees(text, number_format, SA.X) == pytest.approx(degrees, abs=1e-9)


def test_world_value():
    value = WorldValue(187.5, SA.X, CS.ICRS)
    assert str(value) == "187.5deg"
    assert repr(value) == "WorldValue(187.5, axis='x', system='ICRS')"
    assert value == WorldValue(187.5, "x", CS.ICRS)
    assert value != WorldValue(187.5, SA.X, CS.FK5)
    assert len({value, WorldValue(187.5, SA.X, CS.ICRS)}) == 1
    assert is_world_value(str(value))
    assert not isinstance(value, (int, float))


def test_world_value_to_quantity():
    u = pytest.importorskip("astropy.units")
    assert WorldValue(187.5, SA.X, CS.ICRS).to_quantity() == 187.5 * u.deg


def test_world_value_degrees():
    assert world_value_degrees(WorldValue(10, SA.X, CS.ICRS), SA.X, NF.DEGREES, CS.ICRS) == 10
    assert world_value_degrees(WorldValue(10, SA.X), SA.X, NF.DEGREES, CS.GALACTIC) == 10
    with pytest.raises(ValueError, match="is in the FK5 system, but the session uses ICRS"):
        world_value_degrees(WorldValue(10, SA.X, CS.FK5), SA.X, NF.DEGREES, CS.ICRS)
    with pytest.raises(ValueError, match="is not a world coordinate"):
        world_value_degrees(10, SA.X)


def test_world_value_degrees_of_an_angle():
    coords = pytest.importorskip("astropy.coordinates")
    assert world_value_degrees(coords.Angle("1h"), SA.X) == pytest.approx(15)


def test_skycoord_degrees():
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import SkyCoord

    coord = SkyCoord(187.5 * u.deg, -30.5 * u.deg, frame="icrs")
    assert skycoord_degrees(coord, CS.ICRS) == pytest.approx((187.5, -30.5))
    galactic = coord.galactic
    assert skycoord_degrees(coord, "GALACTIC") == pytest.approx((galactic.l.deg, galactic.b.deg))
    with pytest.raises(ValueError, match="cannot be converted to the ECLIPTIC coordinate system"):
        skycoord_degrees(coord, CS.ECLIPTIC)


@pytest.mark.parametrize(
    "value",
    [
        WorldValue(math.nan, SA.X),
        WorldValue(math.inf, SA.Y),
        with_units(lambda u: math.nan * u.deg),
        with_units(lambda u: -math.inf * u.deg),
        with_units(lambda u: [1, 2] * u.deg),
    ],
)
def test_world_values_which_are_not_finite_or_not_single(value):
    assert not is_world_value(value)


def test_angle_quantities_must_be_single_values():
    u = pytest.importorskip("astropy.units")
    assert is_angle_quantity(1 * u.deg)
    assert not is_angle_quantity([1, 2] * u.deg)
    assert not is_angle_quantity(math.nan * u.deg)
    assert not is_angle_quantity(math.inf * u.arcsec)
    assert not is_angle_quantity(1 * u.m)


def test_skycoord_which_is_not_finite_is_refused():
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import SkyCoord

    with pytest.raises(ValueError, match="has a coordinate which is not finite"):
        SkyCoordParameter().validate(SkyCoord(math.nan * u.deg, 1 * u.deg), None)
    SkyCoordParameter().validate(SkyCoord(1 * u.deg, 2 * u.deg), None)


def test_astropy_objects_are_recognised():
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import Angle, SkyCoord

    assert is_quantity(1 * u.deg)
    assert is_quantity(Angle("1d"))
    assert not is_quantity("1deg")
    assert not is_quantity(1)
    assert is_skycoord(SkyCoord(1 * u.deg, 2 * u.deg))
    assert not is_skycoord(SkyCoord([1, 2] * u.deg, [3, 4] * u.deg))
    assert not is_skycoord((1, 2))


def test_angular_size_arcsec():
    assert angular_size_arcsec("2arcmin") == 120
    with pytest.raises(ValueError):
        angular_size_arcsec(2)


def test_angular_size_arcsec_of_a_quantity():
    u = pytest.importorskip("astropy.units")
    assert angular_size_arcsec(2 * u.arcmin) == pytest.approx(120)


@pytest.mark.parametrize(
    "kind,value,expected",
    [
        (ANGLE, 30, 30),
        (ANGLE, "30deg", 30),
        (ANGLE, "30 degrees", 30),
        (ANGLE, "-1.5e1deg", -15),
        (ANGLE, '3600"', 1),
        (ANGLE, "60arcmin", 1),
        (ANGLE, f"{math.pi}rad", 180),
        (ANGLE, with_units(lambda u: math.pi * u.rad), 180),
    ],
)
def test_quantity_kind_value_in_unit(kind, value, expected):
    assert kind.value_in_unit(value) == pytest.approx(expected)


@pytest.mark.parametrize("unit", sorted(AngularSize.FORMATS))
def test_angle_accepts_the_units_of_angular_sizes(unit):
    degrees = AngularSize.FORMATS[unit](2).arcsec / 3600
    assert ANGLE.value_in_unit(f"2{unit}") == pytest.approx(degrees)
    assert ANGLE.value_in_unit(f"2 {unit}") == pytest.approx(degrees)


@pytest.mark.parametrize(
    "kind,value",
    [
        (ANGLE, "30"),
        (ANGLE, "30Jy/beam"),
        (ANGLE, with_units(lambda u: 30 * u.Jy)),
        (ANGLE, True),
        (ANGLE, None),
    ],
)
def test_quantity_kind_rejects(kind, value):
    with pytest.raises(ValueError):
        kind.value_in_unit(value)


def test_strict_units(strict_mode):
    assert strict_units()
    with pytest.raises(ValueError, match="Strict units are enabled, so give a unit, for example '30deg'"):
        ANGLE.value_in_unit(30)
    assert ANGLE.value_in_unit(0) == 0
    assert ANGLE.value_in_unit("30deg") == 30


def test_strict_units_off_by_default():
    assert not strict_units()
    set_strict_units(True)
    try:
        assert strict_units()
    finally:
        set_strict_units(False)
    assert not strict_units()


@pytest.mark.parametrize(
    "degrees,expected", [(0.00005, "0.00005"), (-0.00003, "-0.00003"), (1e-12, "0"), (187.5, "187.5"), (-0.0, "0")]
)
def test_format_world_degrees_uses_fixed_point(degrees, expected):
    assert format_world_degrees(degrees, NF.DEGREES, SA.X) == expected


@pytest.mark.parametrize("value", ["36:00:00", "25h", "400d", "360deg", "-360deg"])
def test_longitudes_of_a_full_turn_or_more_are_refused(value):
    with pytest.raises(ValueError, match="outside the permitted longitude range"):
        world_string_degrees(value, SA.X, True)


@pytest.mark.parametrize(
    "coord,system,frame",
    [
        ({"frame": "fk5", "equinox": "J1975"}, "FK5", "fk5"),
        ({"frame": "fk4", "equinox": "B1900"}, "FK4", "fk4"),
        ({"frame": "icrs", "obstime": "J2020"}, "FK4", "fk4"),
    ],
)
def test_skycoord_is_precessed_to_the_equinox_carta_uses(coord, system, frame):
    u = pytest.importorskip("astropy.units")
    from astropy.coordinates import FK4, FK5, SkyCoord

    from carta.units import skycoord_degrees

    value = SkyCoord(83.8 * u.deg, -5.4 * u.deg, **coord)
    target = FK5(equinox="J2000") if frame == "fk5" else FK4(equinox="B1950", obstime="B1950")
    expected = value.transform_to(target)
    x, y = skycoord_degrees(value, system)
    assert x == pytest.approx(expected.ra.deg, abs=1e-9)
    assert y == pytest.approx(expected.dec.deg, abs=1e-9)


def test_world_value_on_the_wrong_axis_is_refused():
    from carta.constants import CoordinateSystem, NumberFormat, SpatialAxis
    from carta.units import WorldValue, world_value_degrees

    with pytest.raises(ValueError, match="Y coordinate, but it was given for the X axis"):
        world_value_degrees(
            WorldValue(-30, SpatialAxis.Y, CoordinateSystem.ICRS), SpatialAxis.X, NumberFormat.DEGREES, "ICRS"
        )
