import pytest

from carta.util import CartaValidationFailed

from carta.constants import Colormap, CoordinateSystem, FileType, Polarization
from carta.validation import Size, Coordinate, Point, validate, Number, Boolean, OneOf, Union, Constant, NoneOr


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
        "123",
        '123"',
        "123'",
    ],
)
def test_size_valid(val):
    v = Size()
    v.validate(val, None)


@pytest.mark.parametrize(
    "val",
    [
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
    ],
)
def test_size_invalid(val):
    v = Size()
    with pytest.raises(ValueError) as e:
        v.validate(val, None)
    assert "not a number or a numeric string with valid size units" in str(e.value)


@pytest.mark.parametrize(
    "val",
    [
        123,
        123.4,
        "123",
        "123.4",
        "12:34:56",
        "12:34:56.7",
        "01:02:03",
        "1:02:03",
        "0:01:02",
        "00:12:34",
        "00:00:00",
        "12:34:5",
        "12:34:5.678",
        "12h34m56.789s",
        "1:2:3",
        ":1:2",
        ":12:34",
        "::1",
        "::",
        "1::",
        ":2:",
        "12h34m",
        "10h",
        "10d",
        "100d",
        "10m",
        "10s",
        "1.2s",
        "1m2s",
        "1h2s",
        "",
        "123 deg",
        "123 degree",
        "123 degrees",
    ],
)
def test_coordinate_valid(val):
    v = Coordinate()
    v.validate(val, None)


@pytest.mark.parametrize(
    "val",
    [
        "123abc",
        "abc",
        "12:345:67",
        "12:34:567",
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
    ],
)
def test_coordinate_invalid(val):
    v = Coordinate()
    with pytest.raises(ValueError) as e:
        v.validate(val, None)
    assert "not a number, a string in H:M:S or D:M:S format, or a numeric string with degree units" in str(e.value)


@pytest.mark.parametrize(
    "clazz,val",
    [
        (Point.NumericPoint, (123, 123)),
        (Point.WorldCoordinatePoint, ("123deg", "123deg")),
        (Point.AngularSizePoint, ("123'", "123'")),
        (Point.CoordinatePoint, (123, 123)),
        (Point.CoordinatePoint, ("123deg", "123deg")),
        (Point.SizePoint, (123, 123)),
        (Point.SizePoint, ("123'", "123'")),
        (Point, (123, 123)),
        (Point, ("123'", "123'")),
        (Point, ("123deg", "123deg")),
    ],
)
def test_point_valid(clazz, val):
    clazz().validate(val, None)


@pytest.mark.parametrize(
    "clazz,val,error_contains",
    [
        (Point, (123, "123"), "not a pair of numbers, coordinate strings, or size strings"),
        (Point.CoordinatePoint, (123, "123"), "not a pair of numbers or coordinate strings"),
        (Point.SizePoint, (123, "123"), "a pair of numbers or size strings"),
        (Point.NumericPoint, ("123", "123"), "not a pair of numbers"),
        (Point.WorldCoordinatePoint, ("123'", "123'"), "not a pair of coordinate strings"),
        (Point.WorldCoordinatePoint, (123, 123), "not a pair of coordinate strings"),
        (Point.AngularSizePoint, ("12:34", "12:34"), "not a pair of size strings"),
        (Point.AngularSizePoint, (123, 123), "not a pair of size strings"),
    ],
)
def test_point_invalid(clazz, val, error_contains):
    with pytest.raises(ValueError) as e:
        clazz().validate(val, None)
    assert error_contains in str(e.value)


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


def test_iterator_advice_is_kept_inside_none_or():
    from carta.validation import IterableOf

    with pytest.raises(ValueError, match="Pass a list or a tuple instead"):
        NoneOr(IterableOf(Number())).validate((x for x in [1, 2]), None)


def test_iterator_advice_is_given_once_by_a_union():
    from carta.validation import IterableOf, String

    with pytest.raises(ValueError) as e:
        Union(IterableOf(Number()), IterableOf(String())).validate((x for x in [1, 2]), None)
    assert str(e.value).count("Pass a list or a tuple instead") == 1
