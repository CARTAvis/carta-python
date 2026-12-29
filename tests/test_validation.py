import math
import warnings

import pytest

from carta.units import WorldValue
from carta.util import CartaValidationFailed

from carta.constants import Colormap, CoordinateSystem, FileType, Polarization, SpatialAxis
from carta.validation import (
    Size,
    Coordinate,
    Point,
    validate,
    Number,
    Boolean,
    OneOf,
    Union,
    Constant,
    NoneOr,
    InstanceOf,
)
from tests.helpers import with_astropy, with_numpy, with_units


@pytest.mark.parametrize(
    "val",
    [
        123,
        "123arcmin",
        "123arcsec",
        "123deg",
        "123degree",
        "123degrees",
        "123 arcmin",
        "123 arcsec",
        "123 deg",
        "123 degree",
        "123 degrees",
        '123"',
        "123'",
        with_units(lambda u: 2 * u.arcsec),
        with_astropy(lambda u, coords: coords.Angle("1d")),
    ],
)
def test_size_valid(val):
    v = Size()
    v.validate(val, None)


@pytest.mark.parametrize(
    "val",
    [
        "123",
        "123abc",
        "abc",
        '123 "',
        "123 '",
        "",
        "123 px",
        "123 pix",
        "123 pixel",
        "123 pixels",
        "123px",
        "123pix",
        "123pixel",
        "123pixels",
        with_units(lambda u: 2 * u.Jy),
        with_units(lambda u: math.nan * u.arcsec),
        with_units(lambda u: math.inf * u.arcsec),
        with_units(lambda u: [1, 2] * u.arcsec),
    ],
)
def test_size_invalid(val):
    v = Size()
    with pytest.raises(ValueError) as e:
        v.validate(val, None)
    assert "not a finite number (pixels), a string with an angular size unit, or an astropy angle quantity" in str(
        e.value
    )


@pytest.mark.parametrize(
    "val",
    [
        123,
        123.4,
        "12:34:56",
        "12:34:56.7",
        "01:02:03",
        "1:02:03",
        "0:01:02",
        "00:12:34",
        "00:00:00",
        "-30:00:00",
        "12:34:5",
        "12:34:5.678",
        "12h34m56.789s",
        "1:2:3",
        "12h34m",
        "10h",
        "10d",
        "-10d30m",
        "100d",
        "10m",
        "10s",
        "1.2s",
        "1m2s",
        "1h2s",
        "123deg",
        "-30.5deg",
        "123 deg",
        "123 degree",
        "123 degrees",
        WorldValue(123, SpatialAxis.X),
        with_units(lambda u: 10 * u.deg),
        with_astropy(lambda u, coords: coords.Angle("12h30m")),
    ],
)
def test_coordinate_valid(val):
    v = Coordinate()
    v.validate(val, None)


@pytest.mark.parametrize(
    "val",
    [
        "123",
        "123.4",
        "",
        "::",
        ":1:2",
        "123abc",
        "abc",
        "12:34",
        "123:45:67",
        "hms",
        "hm",
        "ms",
        "h",
        "m",
        "s",
        "hs",
        "12hms",
        "12h34ms",
        "h12m34s",
        "100h",
        "12:34:56,7",
        with_units(lambda u: 2 * u.Jy),
    ],
)
def test_coordinate_invalid(val):
    v = Coordinate()
    with pytest.raises(ValueError) as e:
        v.validate(val, None)
    assert "is not a finite number (pixels), a world coordinate string with a unit" in str(e.value)


@pytest.mark.parametrize(
    "clazz,val",
    [
        (Point.NumericPoint, (123, 123)),
        (Point.WorldCoordinatePoint, ("123deg", "12deg")),
        (Point.WorldCoordinatePoint, (WorldValue(1, SpatialAxis.X), WorldValue(2, SpatialAxis.Y))),
        (Point.WorldCoordinatePoint, with_astropy(lambda u, coords: coords.SkyCoord(10 * u.deg, 20 * u.deg))),
        (Point.AngularSizePoint, ("123'", "123'")),
        (Point.AngularSizePoint, with_units(lambda u: (1 * u.arcsec, 2 * u.arcmin))),
        (Point.CoordinatePoint, (123, 123)),
        (Point.CoordinatePoint, ("123deg", "12deg")),
        (Point.CoordinatePoint, with_astropy(lambda u, coords: coords.SkyCoord(10 * u.deg, 20 * u.deg))),
        (Point.SizePoint, (123, 123)),
        (Point.SizePoint, ("123'", "123'")),
        (Point, (123, 123)),
        (Point, ("123'", "123'")),
        (Point, ("123deg", "12deg")),
    ],
)
def test_point_valid(clazz, val):
    clazz().validate(val, None)


@pytest.mark.parametrize(
    "clazz,val,error_contains",
    [
        (Point, (123, "123deg"), "not a pair of finite numbers, world coordinates, or angular sizes, or a SkyCoord"),
        (
            Point.CoordinatePoint,
            (123, "123deg"),
            "not a pair of finite numbers (pixels), a pair of world coordinates, or a SkyCoord",
        ),
        (Point.SizePoint, (123, "123'"), "not a pair of finite numbers (pixels) or a pair of angular sizes with units"),
        (Point.NumericPoint, ("123", "123"), "not a pair of finite numbers"),
        (Point.NumericPoint, (float("nan"), 1), "not a pair of finite numbers"),
        (Point.CoordinatePoint, (1, float("inf")), "not a pair of finite numbers (pixels)"),
        (Point.WorldCoordinatePoint, ("123'", "123'"), "not a pair of world coordinates, or a SkyCoord"),
        (Point.WorldCoordinatePoint, ("123", "12"), "not a pair of world coordinates, or a SkyCoord"),
        (Point.WorldCoordinatePoint, (123, 123), "not a pair of world coordinates, or a SkyCoord"),
        (
            Point.WorldCoordinatePoint,
            with_astropy(lambda u, coords: coords.SkyCoord([1, 2] * u.deg, [3, 4] * u.deg)),
            "not a pair of world coordinates, or a SkyCoord",
        ),
        (Point.AngularSizePoint, ("12:34", "12:34"), "not a pair of angular sizes with units"),
        (Point.AngularSizePoint, (123, 123), "not a pair of angular sizes with units"),
    ],
)
def test_point_invalid(clazz, val, error_contains):
    with pytest.raises(ValueError) as e:
        clazz().validate(val, None)
    assert error_contains in str(e.value)


@pytest.mark.parametrize(
    "value",
    [
        with_numpy(lambda np: np.int64(4)),
        with_numpy(lambda np: np.int32(4)),
        with_numpy(lambda np: np.float32(4.0)),
        with_numpy(lambda np: np.float64(4.0)),
    ],
)
def test_number_accepts_numpy_scalars(value):
    Number(0, 10, step=2).validate(value, None)
    with pytest.raises(ValueError, match="greater than upper bound"):
        Number(0, 3).validate(value, None)
    with pytest.raises(ValueError, match="not an increment"):
        Number(step=3).validate(value, None)


@pytest.mark.parametrize(
    "value", ["4", with_numpy(lambda np: np.array([4])), None, True, False, with_numpy(lambda np: np.True_)]
)
def test_number_refuses_values_which_are_not_numbers(value):
    with pytest.raises(TypeError, match="but a number was expected"):
        Number().validate(value, None)


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), -float("inf"), with_numpy(lambda np: np.float32("nan")), 10**400]
)
def test_number_refuses_values_which_are_not_finite(value):
    with pytest.raises(ValueError, match="is not a finite number"):
        Number().validate(value, None)


def test_number_accepts_infinity_on_request():
    Number(min=0, finite=False).validate(float("inf"), None)
    with pytest.raises(ValueError, match="smaller than lower bound"):
        Number(min=0, finite=False).validate(-float("inf"), None)
    with pytest.raises(ValueError, match="nan is not a number"):
        Number(min=0, finite=False).validate(float("nan"), None)
    assert Number(finite=False).description == "a number"
    assert (
        Number(0, 1).description == "a finite number greater than or equal to ``0`` and smaller than or equal to ``1``"
    )


def test_number_refuses_numpy_time_intervals():
    np = pytest.importorskip("numpy")
    with pytest.raises(TypeError, match="a number was expected"):
        Number().validate(np.timedelta64(5, "s"), None)


def test_number_compares_small_numpy_floats_without_overflow():
    np = pytest.importorskip("numpy")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        Number(0.1, 1000000).validate(np.float16(5), None)
        with pytest.raises(ValueError, match="greater than upper bound"):
            Number(0, 3).validate(np.float16(5), None)


def test_union_reports_a_number_which_is_not_finite():
    with pytest.raises(ValueError, match="nan is not a finite number"):
        Coordinate().validate(float("nan"), None)


def test_union_accepts_a_numpy_number():
    np = pytest.importorskip("numpy")
    Coordinate().validate(np.float32(1.5), None)


class KeywordOnlyExample:
    @validate(Number(), Boolean())
    def method(self, width, *, enabled=False):
        return width, enabled


class AllKeywordOnlyExample:
    @validate(Number())
    def method(self, *, width=None):
        return width


class PositionalExample:
    @validate(Number(), Number())
    def method(self, a, b=None):
        return a, b


def test_validate_rejects_surplus_positional_arguments_before_validation():
    with pytest.raises(
        TypeError,
        match="takes at most 1 positional argument but 2 were given; pass the remaining parameters by keyword",
    ):
        KeywordOnlyExample().method(1, True)


def test_validate_rejects_positional_arguments_when_all_are_keyword_only():
    with pytest.raises(TypeError, match="takes no positional arguments but 1 were given; pass"):
        AllKeywordOnlyExample().method(1)


def test_validate_omits_keyword_hint_without_keyword_only_parameters():
    with pytest.raises(TypeError) as e:
        PositionalExample().method(1, 2, 3)
    assert str(e.value) == "method() takes at most 2 positional arguments but 3 were given"


def test_validate_accepts_keyword_only_arguments():
    assert KeywordOnlyExample().method(1, enabled=True) == (1, True)


def test_one_of_names_enum_members():
    assert (
        OneOf(Polarization.I, Polarization.PLINEAR).description == "one of ``Polarization.I``, ``Polarization.PLINEAR``"
    )


def test_validate_reports_unexpected_keyword_once():
    with pytest.raises(CartaValidationFailed) as e:
        PositionalExample().method(1, unknown=2)
    assert str(e.value) == "Unexpected keyword parameter passed to method: unknown"


class MarkupExample:
    @validate(OneOf(Polarization.I, Polarization.PLINEAR))
    def one_of(self, value):
        pass

    @validate(Union(Constant(Polarization), Constant(FileType)))
    def union(self, value):
        pass


@pytest.mark.parametrize(
    "method, message",
    [
        ("one_of", "bad is not one of Polarization.I, Polarization.PLINEAR"),
        ("union", "bad is not a member of carta.constants.Polarization or a member of carta.constants.FileType."),
    ],
)
def test_validate_strips_each_markup_span_from_errors(method, message):
    with pytest.raises(CartaValidationFailed) as e:
        getattr(MarkupExample(), method)("bad")
    assert str(e.value).startswith(f"Invalid function parameter passed to {method}: {message}")
    assert "``" not in str(e.value)


class ConstantExample:
    @validate(Constant(Polarization, exclude=(Polarization.PANGLE,)))
    def constant(self, value):
        pass

    @validate(NoneOr(Constant(CoordinateSystem)))
    def optional(self, value=None):
        pass


def test_constant_error_lists_accepted_values():
    with pytest.raises(CartaValidationFailed) as e:
        ConstantExample().constant("bad")
    message = str(e.value)
    assert "Accepted values: Polarization." in message
    assert "Polarization.I," in message
    assert "Polarization.PANGLE" not in message.split("Accepted values:")[1]


def test_constant_error_suggests_member_with_different_case():
    with pytest.raises(CartaValidationFailed, match=r"Did you mean CoordinateSystem\.ICRS\?"):
        ConstantExample().optional("icrs")


def test_constant_error_suggests_similar_name():
    with pytest.raises(CartaValidationFailed, match=r"Did you mean Polarization\.PLINEAR"):
        ConstantExample().constant("plinaer")


def test_constant_error_without_close_match_has_no_suggestion():
    with pytest.raises(CartaValidationFailed) as e:
        ConstantExample().optional("nothing like it")
    assert "Did you mean" not in str(e.value)
    assert "Accepted values: CoordinateSystem." in str(e.value)


class ColormapExample:
    @validate(Constant(Colormap))
    def method(self, value):
        pass


def test_constant_error_shortens_long_lists():
    with pytest.raises(CartaValidationFailed) as e:
        ColormapExample().method("not a colormap")
    assert str(e.value).endswith(f"and {len(Colormap) - 30} more.")


class DocstringExample:
    @validate(OneOf(Polarization.I, Polarization.PLINEAR))
    def method(self, value):
        """Example.

        Parameters
        ----------
        value : {0}
            A value.
        """


def test_docstring_does_not_italicise_separators_between_markup():
    assert "value : *one of* ``Polarization.I``, ``Polarization.PLINEAR``\n" in DocstringExample.method.__doc__


class ExcludeExample:
    @validate(Constant(Polarization, exclude=(Polarization.I, Polarization.Q)))
    def method(self, value):
        """Example.

        Parameters
        ----------
        value : {0}
            A value.
        """


def test_constant_names_excluded_members():
    description = Constant(Polarization, exclude=(Polarization.I, Polarization.Q)).description
    assert (
        description
        == "a member of :obj:`carta.constants.Polarization` excluding ``Polarization.I``, ``Polarization.Q``"
    )
    assert "*excluding* ``Polarization.I``, ``Polarization.Q``\n" in ExcludeExample.method.__doc__


def test_iterable_of_refuses_iterators():
    from carta.validation import IterableOf, Number

    with pytest.raises(ValueError, match="can only be read once"):
        IterableOf(Number()).validate((x for x in [1, 2]), None)
    IterableOf(Number()).validate([1, 2], None)


@pytest.mark.parametrize(
    "value,kind",
    [
        ("ab", "a string"),
        (b"ab", "a bytes object"),
        (bytearray(b"ab"), "a bytes object"),
        ({1, 2}, "a set"),
        (frozenset({1, 2}), "a set"),
        ({1: 2}, "a dictionary"),
    ],
)
def test_iterable_of_refuses_strings_sets_and_dictionaries(value, kind):
    from carta.validation import IterableOf, Any as AnyParameter

    with pytest.raises(ValueError, match=f"is {kind}, but a list or tuple"):
        IterableOf(AnyParameter()).validate(value, None)


@pytest.mark.parametrize(
    "value",
    [[1, 2], (1, 2), range(1, 3), with_numpy(lambda np: np.array([1, 2])), with_numpy(lambda np: np.array([1.5, 2.5]))],
)
def test_iterable_of_accepts_ordered_collections(value):
    from carta.validation import IterableOf

    IterableOf(Number()).validate(value, None)


@pytest.mark.parametrize("value", [{1, 2}, frozenset({1, 2}), [1, 2], (1, 2)])
def test_unordered_iterable_of_accepts_sets(value):
    from carta.validation import IterableOf

    IterableOf(Number(), unordered=True).validate(value, None)


@pytest.mark.parametrize("value", ["12", b"12", {1: 2}])
def test_unordered_iterable_of_refuses_strings_and_dictionaries(value):
    from carta.validation import IterableOf

    with pytest.raises(ValueError):
        IterableOf(Number(), unordered=True).validate(value, None)


def test_iterable_of_checks_the_size_of_a_set():
    from carta.validation import IterableOf

    with pytest.raises(ValueError, match="at most 1"):
        IterableOf(Number(), max_size=1, unordered=True).validate({1, 2}, None)


def test_iterable_of_description_says_which_collections_are_accepted():
    from carta.validation import IterableOf

    assert IterableOf(Number.ID, min_size=1).description.startswith("a list or tuple with at least 1 elements in which")
    assert IterableOf(Number.ID, unordered=True).description.startswith("a list, tuple or set in which")


def test_iterable_advice_about_a_set_is_kept_by_a_union():
    from carta.validation import IterableOf

    option = Union(InstanceOf(range), IterableOf(Number(), min_size=2, max_size=2))
    with pytest.raises(ValueError, match="A set has no order"):
        option.validate({1, 2}, None)


def test_map_of_accepts_dictionaries():
    from carta.validation import MapOf, String

    descriptor = MapOf(String(), Number(), required_keys={"a"})
    descriptor.validate({"a": 1, "b": 2}, None)
    assert descriptor.description == ("a dictionary in which each key is a string and each value is a finite number")
    with pytest.raises(ValueError, match="Required keys"):
        descriptor.validate({"b": 2}, None)
    with pytest.raises(ValueError, match="not a dictionary"):
        descriptor.validate([("a", 1)], None)


def test_map_of_without_required_keys():
    from carta.validation import MapOf, String

    descriptor = MapOf(String(), Number(), min_size=1)
    assert descriptor.required_keys == set()
    descriptor.validate({"a": 1}, None)
    with pytest.raises(ValueError, match="at least 1"):
        descriptor.validate({}, None)


def test_map_of_instances_do_not_share_required_keys():
    from carta.validation import MapOf, String

    first = MapOf(String(), Number())
    first.required_keys.add("a")
    MapOf(String(), Number()).validate({"b": 1}, None)


def test_none_or_accepts_none_without_checking_the_descriptor():
    from carta.validation import Evaluate, Attr

    class Parent:
        @property
        def depth(self):
            raise AssertionError("depth was read")

    NoneOr(Evaluate(Number, 0, Attr("depth"))).validate(None, Parent())


def test_iterator_advice_is_kept_inside_none_or():
    from carta.validation import IterableOf

    with pytest.raises(ValueError, match="Pass a list or a tuple instead"):
        NoneOr(IterableOf(Number())).validate((x for x in [1, 2]), None)


def test_iterator_advice_is_given_once_by_a_union():
    from carta.validation import IterableOf, String

    with pytest.raises(ValueError) as e:
        Union(IterableOf(Number()), IterableOf(String())).validate((x for x in [1, 2]), None)
    assert str(e.value).count("Pass a list or a tuple instead") == 1


@pytest.mark.parametrize(
    "value",
    [
        "#000000",
        "#ABCDEF",
        "#abc",
        "#abcd",
        "#0080ff80",
        "black",
        "Red",
        "WHITE",
        "rgb(10, 20, 30)",
        "hsla(10, 20%, 30%, 0.5)",
    ],
)
def test_color_accepts_html_colors(value):
    from carta.validation import Color

    Color().validate(value, None)


@pytest.mark.parametrize(
    "value",
    [
        "#00000",
        "#0000000",
        "#000000000",
        "#12345g",
        "x#000000",
        "#000000 ",
        "#000000\n",
        "#abc\n",
        "rgb(1,2,3)junk",
        "not a color",
        1,
        None,
    ],
)
def test_color_refuses_invalid_values(value):
    from carta.validation import Color

    with pytest.raises((TypeError, ValueError)):
        Color().validate(value, None)


@pytest.mark.parametrize(
    "value", [True, False, with_numpy(lambda np: np.True_), with_numpy(lambda np: np.bool_(False))]
)
def test_boolean_accepts_booleans(value):
    Boolean().validate(value, None)


@pytest.mark.parametrize(
    "value", [0, 1, 1.0, with_numpy(lambda np: np.int64(1)), "true", None, with_numpy(lambda np: np.array([True]))]
)
def test_boolean_refuses_values_which_are_not_booleans(value):
    with pytest.raises(TypeError, match=r"is not a boolean \(True or False\)"):
        Boolean().validate(value, None)


def test_constant_refuses_booleans_for_integer_members():
    import enum

    class Mask(enum.IntEnum):
        NONE = 0
        ABOVE = 1

    Constant(Mask).validate(1, None)
    Constant(Mask).validate(Mask.NONE, None)
    for value in (True, False):
        with pytest.raises(ValueError, match="is not a member of"):
            Constant(Mask).validate(value, None)


def test_one_of_refuses_booleans_for_integer_options():
    OneOf(FileType.CRTF, FileType.DS9_REG).validate(FileType.CRTF, None)
    OneOf(True, "auto").validate(True, None)
    for value in (True, False):
        with pytest.raises(ValueError, match="is not one of"):
            OneOf(FileType.CRTF, FileType.DS9_REG, 0).validate(value, None)


def test_constant_and_one_of_refuse_numpy_booleans_for_integer_members():
    import enum

    np = pytest.importorskip("numpy")

    class Mask(enum.IntEnum):
        NONE = 0
        ABOVE = 1

    with pytest.raises(ValueError, match="is not a member of"):
        Constant(Mask).validate(np.True_, None)
    with pytest.raises(ValueError, match="is not one of"):
        OneOf(FileType.CRTF, FileType.DS9_REG, 0).validate(np.True_, None)


def test_iterable_of_with_several_values_does_not_advise_a_single_value_in_a_list():
    from carta.validation import IterableOf

    with pytest.raises(ValueError) as e:
        IterableOf(Number(), min_size=2, max_size=2).validate("1 2", None)
    assert "is a string" in str(e.value)
    assert "single value" not in str(e.value)

    @validate(IterableOf(Number(), min_size=2, max_size=2))
    def f(self, pair):
        pass

    with pytest.raises(CartaValidationFailed) as e:
        f(None, "1 2")
    assert "single value" not in str(e.value)


def test_number_with_bounds_which_carta_checks():
    number = Number(1, 10, step=1, enforced=False)
    assert number.description == Number(1, 10, step=1).description
    for value in (0, 11, -3):
        number.validate(value, None)
    for value in (1.5, "2", float("nan"), float("inf")):
        with pytest.raises((TypeError, ValueError)):
            number.validate(value, None)
