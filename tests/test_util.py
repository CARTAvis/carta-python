import json
import warnings

import pytest

from carta.validation import Color
from carta.util import (
    CartaEncoder,
    CartaScriptingException,
    CartaValidationFailed,
    Point as Pt,
    deprecated,
    rgba_hex,
    _plain_numbers,
)


@pytest.mark.parametrize(
    "color,expected",
    [
        ({"r": 255, "g": 0, "b": 16, "a": 1}, "#ff0010"),
        ({"r": 255, "g": 0, "b": 16}, "#ff0010"),
        ({"r": 0, "g": 128, "b": 255, "a": 0.5}, "#0080ff80"),
        ({"r": 0, "g": 0, "b": 0, "a": 0}, "#00000000"),
        ({"r": 12.4, "g": 12.6, "b": 0, "a": 1}, "#0c0d00"),
    ],
)
def test_rgba_hex(color, expected):
    assert rgba_hex(color) == expected
    # The string can be passed back to the methods which set colors.
    Color().validate(expected, None)


def test_validation_failed_is_scripting_exception_and_value_error():
    assert issubclass(CartaValidationFailed, CartaScriptingException)
    assert issubclass(CartaValidationFailed, ValueError)

    with pytest.raises(ValueError):
        raise CartaValidationFailed("bad argument")


def test_deprecated_warns_and_preserves_function_metadata():
    message = "use replacement instead"

    @deprecated(message)
    def legacy(value, *, increment=0):
        """The legacy function."""
        return value + increment

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert legacy(2, increment=3) == 5
        assert legacy(4) == 4

    assert [warning.category for warning in caught] == [DeprecationWarning, DeprecationWarning]
    assert [str(warning.message) for warning in caught] == [message, message]
    assert legacy.__name__ == "legacy"
    assert legacy.__doc__ == "The legacy function."


def test_deprecated_preserves_exceptions():
    @deprecated("use replacement instead")
    def legacy():
        raise RuntimeError("failure")

    with pytest.warns(DeprecationWarning, match="use replacement instead"):
        with pytest.raises(RuntimeError, match="failure"):
            legacy()


def test_point_equality():
    assert Pt(1, 2) == Pt(1, 2)
    assert Pt("1", "2") == Pt("1", "2")
    assert Pt(1, 2) != Pt("1", "2")
    assert Pt(1, 2) != (1, 2)


def test_point_is_pixel():
    assert Pt.is_pixel(1, 2)
    assert not Pt.is_pixel(True, 2)
    assert not Pt.is_pixel("1", 2)
    assert not Pt.is_pixel("1", "2")


def test_point_is_pixel_with_numpy_numbers():
    np = pytest.importorskip("numpy")
    assert Pt.is_pixel(np.int64(1), np.float32(2))


def test_point_is_wcs():
    assert Pt.is_wcs_coordinate("123deg", "12deg")
    assert not Pt.is_wcs_coordinate("123", "12")
    assert Pt.is_wcs_coordinate("12:34:56", "12:34:56")
    assert not Pt.is_wcs_coordinate(1, 2)


def test_point_is_angular():
    assert not Pt.is_angular_size("123", "123")
    assert Pt.is_angular_size("123arcsec", "123arcsec")
    assert Pt.is_angular_size("123'", "123'")
    assert not Pt.is_angular_size(1, 2)


def test_point_is_angular_size_checks_quantity_units():
    u = pytest.importorskip("astropy.units")
    assert Pt.is_angular_size(2 * u.arcsec, 3 * u.deg)
    assert not Pt.is_angular_size(2 * u.Jy, 3 * u.m)


def test_encoder_writes_numpy_scalars_as_plain_numbers():
    np = pytest.importorskip("numpy")
    values = [np.int64(3), np.int32(-2), np.float32(1.5), np.float16(0.5), np.True_, np.array([1, 2]), np.array(4)]
    assert json.dumps(values, cls=CartaEncoder) == "[3, -2, 1.5, 0.5, true, [1, 2], 4]"


def test_encoder_refuses_numpy_time_intervals():
    np = pytest.importorskip("numpy")
    with pytest.raises(TypeError, match="is not JSON serializable"):
        json.dumps(np.timedelta64(5, "s"), cls=CartaEncoder)


def test_plain_numbers():
    np = pytest.importorskip("numpy")
    value = (np.int64(3), [np.float32(1.5), {np.int64(1): np.True_}], "a", np.array([1, 2]))
    plain = _plain_numbers(value)
    assert repr(plain[:3]) == "(3, [1.5, {1: True}], 'a')"
    assert type(plain[0]) is int and type(plain[1][0]) is float
    assert plain[3] is value[3]


def test_point_json():
    assert Pt(1, 2).json() == {"x": 1, "y": 2}
    assert Pt("1", "2").json() == {"x": "1", "y": "2"}


def test_point_tuple():
    assert Pt(1, 2).as_tuple() == (1, 2)
    assert Pt("1", "2").as_tuple() == ("1", "2")


def test_none_if_null():
    from carta.util import CartaActionFailed, none_if_null

    def fail(message):
        def read():
            raise CartaActionFailed("failed", frontend_message=message)

        return read

    assert none_if_null(lambda: 3) == 3
    assert none_if_null(fail("Cannot read response path from a non-object response: x")) is None
    with pytest.raises(CartaActionFailed):
        none_if_null(fail("Response path not found: x"))
    with pytest.raises(CartaActionFailed):
        none_if_null(fail(None))


def test_cached_refuses_a_method_with_parameters():
    from carta.util import cached

    with pytest.raises(TypeError, match="without parameters"):

        @cached
        def method(self, value):
            return value


def test_cached_calls_the_method_once():
    from carta.util import cached

    class Thing:
        calls = 0

        @cached
        def value(self):
            Thing.calls += 1
            return Thing.calls

    thing = Thing()
    assert (thing.value(), thing.value()) == (1, 1)


def test_logger_has_no_handler_and_no_level():
    import logging

    from carta.util import logger

    assert logger.name == "carta_scripting"
    assert logger.handlers == []
    assert logger.level == logging.NOTSET


def test_warning_reaches_the_root_logger_once(caplog):
    import logging

    from carta.util import logger

    with caplog.at_level(logging.WARNING):
        logger.warning("a warning from carta")

    assert [r.getMessage() for r in caplog.records] == ["a warning from carta"]
