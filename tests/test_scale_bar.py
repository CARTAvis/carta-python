import pytest

from carta.scale_bar import ScaleBar
from carta.util import CartaValidationFailed
from tests.helpers import with_units

BEFORE = {
    "isVisible": False,
    "lengthMode": "auto",
    "length": 1,
    "unit": "arcsec",
    "distance": None,
    "customLabel": "",
    "isLabelVisible": True,
}


@pytest.fixture
def frontend(image, mocker):
    """The scale bar of the frontend, which keeps the settings that it gets."""

    class Frontend:
        settings = dict(BEFORE)
        drawn = {"length": 100, "unit": "au", "label": "100 au", "widthPixels": 80}
        hidden = None
        calls = []

        def answer(self, path, *args, **kwargs):
            assert args[0] == image.image_id
            if path == "scripting.setScaleBar":
                self.calls.append(args[1])
                self.settings = {**self.settings, **args[1]}
            else:
                assert path == "scripting.getScaleBar"
            hidden = self.hidden if self.settings["isVisible"] else "off"
            return {"settings": self.settings, "drawn": None if hidden else self.drawn, "hiddenReason": hidden}

    frontend = Frontend()
    frontend.calls = []
    mocker.patch.object(image.session, "call_action", side_effect=frontend.answer)
    return frontend


@pytest.mark.parametrize(
    "length, distance, expected",
    [
        (None, None, {"lengthMode": "auto", "unit": "arcsec"}),
        (None, "8 kpc", {"lengthMode": "auto", "unit": "au", "distance": 8, "distanceUnit": "kpc"}),
        ("1arcsec", None, {"length": 1, "unit": "arcsec"}),
        ("0.5 arcmin", None, {"length": 0.5, "unit": "arcmin"}),
        ("50 mas", None, {"length": 50, "unit": "mas"}),
        ("2deg", None, {"length": 2, "unit": "deg"}),
        ("100uas", None, {"length": 0.1, "unit": "mas", "customLabel": "100 µas"}),
        (with_units(lambda u: 0.5 * u.deg), None, {"length": 0.5, "unit": "deg"}),
        ("100 AU", 140, {"length": 100, "unit": "au", "distance": 140, "distanceUnit": "pc"}),
        (
            "2 Mpc",
            "50 Mpc",
            {"length": 2000, "unit": "kpc", "customLabel": "2 Mpc", "distance": 50, "distanceUnit": "Mpc"},
        ),
        (
            with_units(lambda u: 50 * u.au),
            with_units(lambda u: 0.1 * u.kpc),
            {"length": 50, "unit": "au", "distance": 0.1, "distanceUnit": "kpc"},
        ),
        (
            with_units(lambda u: 1 * u.lyr),
            with_units(lambda u: 1000 * u.lyr),
            {"length": 63241.077, "unit": "au", "distance": 306.6014, "distanceUnit": "pc"},
        ),
    ],
)
def test_length_and_distance(image, frontend, length, distance, expected):
    assert isinstance(image.add_scale_bar(length, distance=distance), ScaleBar)
    default = {"isVisible": True, "isLabelVisible": True, "customLabel": ""}
    if length is not None:
        default["lengthMode"] = "fixed"
    (sent,) = frontend.calls
    assert set(sent) == {*default, *expected}
    for name, value in {**default, **expected}.items():
        assert sent[name] == (pytest.approx(value) if isinstance(value, float) else value), name


@pytest.mark.parametrize(
    "length, distance, error",
    [
        ("100 au", None, "needs a distance"),
        ("1arcsec", "100 pc", "only used with a physical length"),
        ("0arcsec", None, "positive"),
        ("0 au", "1 pc", "positive"),
        ("1 au", "0 pc", "distance must be a positive"),
        ("1 au", "1 m", "distance"),
        (10, None, "length"),
        ("10", None, "length"),
        ("10 m", None, "length"),
        (with_units(lambda u: float("nan") * u.arcsec), None, "not finite"),
        (with_units(lambda u: [1, 2] * u.arcsec), None, "length"),
    ],
)
def test_refused_lengths(image, frontend, length, distance, error):
    with pytest.raises(CartaValidationFailed, match=error):
        image.add_scale_bar(length, distance=distance)
    assert frontend.calls == []


def test_style(image, frontend):
    image.add_scale_bar("1arcsec", corner="top-left", label="a\nb", color="red", line_width=3, font_size=18)
    sent = frontend.calls[0]
    assert (sent["corner"], sent["customLabel"], sent["color"], sent["width"], sent["fontSize"]) == (
        "top-left",
        "a\nb",
        "red",
        3,
        18,
    )
    image.add_scale_bar("100uas", label="")
    assert (frontend.calls[1]["isLabelVisible"], "corner" in frontend.calls[1]) == (False, False)


@pytest.mark.parametrize(
    "style", [{"corner": "left"}, {"line_width": 0}, {"line_width": 11}, {"font_size": 5}, {"font_size": 41}]
)
def test_refused_style(image, frontend, style):
    with pytest.raises(CartaValidationFailed):
        image.add_scale_bar("1arcsec", **style)
    with pytest.raises(TypeError):
        image.add_scale_bar("1arcsec", "top-left")
    assert frontend.calls == []


def test_a_bar_which_does_not_fit_changes_nothing(image, frontend):
    frontend.hidden = "longer_than_panel"
    with pytest.raises(CartaValidationFailed, match="longer than the view"):
        image.add_scale_bar("1deg")
    assert frontend.settings == BEFORE and image.scale_bar is None


def test_scale_bar_of_an_image(image, frontend):
    assert image.scale_bar is None
    bar = image.add_scale_bar("100 au", distance=100)
    assert repr(image.scale_bar) == repr(bar) == f"ScaleBar(image_id={image.image_id})"
    assert (bar.length, bar.label) == ("100 au", "100 au")
    frontend.hidden = "longer_than_panel"
    assert (bar.length, bar.label) == (None, None)
    assert image.scale_bar is not None
    bar.delete()
    assert frontend.calls[-1] == {"isVisible": False}
    assert image.scale_bar is None
