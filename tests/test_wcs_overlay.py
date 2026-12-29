import pytest

from carta._refusals import python_parameter
from carta.util import CartaValidationFailed
from carta.wcs_overlay import RANGES, Grid
from carta.constants import (
    NumberFormat as NF,
    Overlay as O,
    CoordinateSystem as CS,
    PaletteColor as PC,
    FontFamily as FF,
    FontStyle as FS,
    LabelType as LT,
    ColorbarPosition as CP,
    BeamType as BT,
)


# FIXTURES


@pytest.fixture
def overlay(session):
    return session.wcs


@pytest.fixture
def get_value(overlay, mock_get_value):
    return mock_get_value(overlay)


@pytest.fixture
def component_get_value(overlay, mocker):
    def func(comp_enum, mock_value=None):
        return mocker.patch.object(overlay.get(comp_enum), "get_value", return_value=mock_value)

    return func


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def session_get_value(session, mock_get_value):
    return mock_get_value(session)


@pytest.fixture
def call_action(overlay, mock_call_action):
    return mock_call_action(overlay)


@pytest.fixture
def component_call_action(overlay, mock_call_action):
    def func(comp_enum):
        return mock_call_action(overlay.get(comp_enum))

    return func


@pytest.fixture
def method(overlay, mock_method):
    return mock_method(overlay)


@pytest.fixture
def component_method(overlay, mock_method):
    def func(comp_enum):
        return mock_method(overlay.get(comp_enum))

    return func


@pytest.fixture
def image_beam_method(image, mock_method):
    return mock_method(image.wcs.beam)


@pytest.fixture
def image_beam_property(mock_property):
    return mock_property("carta.wcs_overlay.ImageWCSOverlay.ImageBeam")


@pytest.fixture
def mock_images(image, mocker):
    return mocker.patch.object(image.session, "images", return_value=[image])


# TESTS


@pytest.mark.parametrize(
    "name,classname",
    [
        ("global_", "Global"),
        ("title", "Title"),
        ("grid", "Grid"),
        ("border", "Border"),
        ("ticks", "Ticks"),
        ("axes", "Axes"),
        ("numbers", "Numbers"),
        ("labels", "Labels"),
        ("colorbar", "Colorbar"),
        ("beam", "Beam"),
    ],
)
def test_subobjects(overlay, name, classname):
    assert getattr(overlay, name).__class__.__name__ == classname


@pytest.mark.parametrize(
    "name,classname",
    [
        ("border", "ColorbarBorder"),
        ("ticks", "ColorbarTicks"),
        ("numbers", "ColorbarNumbers"),
        ("label", "ColorbarLabel"),
        ("gradient", "ColorbarGradient"),
    ],
)
def test_colorbar_subobjects(overlay, name, classname):
    assert getattr(overlay.colorbar, name).__class__.__name__ == classname


@pytest.mark.parametrize("theme_is_dark,expected_rgb", [(True, "#f5498b"), (False, "#c22762")])
def test_palette_to_rgb(overlay, session_get_value, theme_is_dark, expected_rgb):
    session_get_value.side_effect = [theme_is_dark]
    rgb = overlay.palette_to_rgb(PC.ROSE)
    assert rgb == expected_rgb


@pytest.mark.parametrize(
    "color,theme_is_dark,expected_rgb",
    [
        (PC.BLUE, False, "#215db0"),
        (PC.BLUE, True, "#4c90f0"),
        (PC.CERULEAN, False, "#0f6894"),
        (PC.CERULEAN, True, "#3fa6da"),
    ],
)
def test_palette_to_rgb_uses_the_frontend_palette(overlay, session_get_value, color, theme_is_dark, expected_rgb):
    session_get_value.side_effect = [theme_is_dark]
    assert overlay.palette_to_rgb(color) == expected_rgb


def test_cobalt_is_cerulean():
    # The frontend has no cobalt colour; the old name gives cerulean.
    assert PC.COBALT is PC.CERULEAN
    assert PC.COBALT.value == "auto-cerulean"
    assert PC("auto-cerulean") is PC.CERULEAN


def test_set_view_area(overlay, session_call_action):
    with pytest.warns(DeprecationWarning, match="use session.set_view_size"):
        overlay.set_view_area(100, 200)
    session_call_action.assert_called_with("setImageViewDimensions", 100, 200)


# COMPONENT TESTS


# Each call, and the settings which it sends to CARTA in one request
CALLS = [
    (lambda w: w.global_.set_color(PC.ROSE), {"global": {"color": "auto-rose"}}),
    (lambda w: w.global_.set_tolerance(85), {"global": {"tolerance": 85}}),
    (lambda w: w.global_.set_labelling(LT.EXTERIOR), {"global": {"labelType": "Exterior"}}),
    (lambda w: w.title.set_color("#abc"), {"title": {"color": "#abc", "hasCustomColor": True}}),
    (lambda w: w.title.set_custom_color(False), {"title": {"hasCustomColor": False}}),
    (lambda w: w.title.set_custom_text(True), {"title": {"hasCustomText": True}}),
    (lambda w: w.title.set_font(FF.ARIAL, FS.BOLD), {"title": {"font": 10}}),
    (lambda w: w.title.set_font_size(20), {"title": {"fontSize": 20}}),
    (lambda w: w.title.hide(), {"title": {"isVisible": False}}),
    (lambda w: w.grid.set_width(5), {"grid": {"width": 5}}),
    (lambda w: w.grid.set_gap(2, 3), {"grid": {"gapX": 2, "gapY": 3, "hasCustomGap": True}}),
    (lambda w: w.grid.set_gap(gap_y=3), {"grid": {"gapY": 3, "hasCustomGap": True}}),
    (lambda w: w.grid.set_custom_gap(False), {"grid": {"hasCustomGap": False}}),
    (lambda w: w.border.show(), {"border": {"isVisible": True}}),
    (lambda w: w.axes.set_color(PC.ROSE), {"axes": {"color": "auto-rose", "hasCustomColor": True}}),
    (
        lambda w: w.numbers.set_format(NF.HMS, NF.DMS),
        {"numbers": {"formatX": "hms", "formatY": "dms", "hasCustomFormat": True}},
    ),
    (lambda w: w.numbers.set_format(format_y=NF.DEGREES), {"numbers": {"formatY": "d", "hasCustomFormat": True}}),
    (lambda w: w.numbers.set_custom_format(False), {"numbers": {"hasCustomFormat": False}}),
    (lambda w: w.numbers.set_precision(3), {"numbers": {"precision": 3, "hasCustomPrecision": True}}),
    (lambda w: w.numbers.set_custom_precision(False), {"numbers": {"hasCustomPrecision": False}}),
    (
        lambda w: w.labels.set_text("X", "Y"),
        {"labels": {"customLabelX": "X", "customLabelY": "Y", "hasCustomText": True}},
    ),
    (lambda w: w.labels.set_text(label_x="X"), {"labels": {"customLabelX": "X", "hasCustomText": True}}),
    (lambda w: w.ticks.set_density(2, 3), {"ticks": {"densityX": 2, "densityY": 3, "hasCustomDensity": True}}),
    (lambda w: w.ticks.set_custom_density(False), {"ticks": {"hasCustomDensity": False}}),
    (lambda w: w.ticks.set_draw_on_all_edges(True), {"ticks": {"shouldDrawAll": True}}),
    (lambda w: w.ticks.set_minor_length(3), {"ticks": {"length": 3}}),
    (lambda w: w.ticks.set_major_length(3), {"ticks": {"majorLength": 3}}),
    (lambda w: w.colorbar.set_interactive(True), {"colorbar": {"isInteractive": True}}),
    (lambda w: w.colorbar.set_offset(3), {"colorbar": {"offset": 3}}),
    (lambda w: w.colorbar.set_position(CP.TOP), {"colorbar": {"position": "top"}}),
    (lambda w: w.colorbar.set_width(15), {"colorbar": {"width": 15}}),
    (
        lambda w: w.colorbar.border.set_color(PC.ROSE),
        {"colorbar": {"borderColor": "auto-rose", "hasBorderCustomColor": True}},
    ),
    (lambda w: w.colorbar.border.set_width(5), {"colorbar": {"borderWidth": 5}}),
    (lambda w: w.colorbar.border.show(), {"colorbar": {"isBorderVisible": True}}),
    (lambda w: w.colorbar.ticks.set_density(2), {"colorbar": {"tickDensity": 2}}),
    (lambda w: w.colorbar.ticks.set_length(2), {"colorbar": {"tickLen": 2}}),
    (
        lambda w: w.colorbar.numbers.set_precision(2),
        {"colorbar": {"numberPrecision": 2, "hasNumberCustomPrecision": True}},
    ),
    (lambda w: w.colorbar.numbers.set_rotation(0), {"colorbar": {"numberRotation": 0}}),
    (lambda w: w.colorbar.numbers.set_font(FF.TIMES, FS.ITALIC), {"colorbar": {"numberFont": 5}}),
    (lambda w: w.colorbar.label.set_font_size(20), {"colorbar": {"labelFontSize": 20}}),
    (lambda w: w.colorbar.label.set_custom_text(True), {"colorbar": {"hasLabelCustomText": True}}),
    (lambda w: w.colorbar.gradient.hide(), {"colorbar": {"isGradientVisible": False}}),
]


@pytest.mark.parametrize("call,settings", CALLS)
def test_settings_are_sent_in_one_call(overlay, session_call_action, call, settings):
    call(overlay)
    session_call_action.assert_called_once_with("scripting.setWcsOverlay", settings)


@pytest.mark.parametrize("parts", [{"font_family": FF.ARIAL}, {"font_style": FS.BOLD}])
def test_set_part_of_a_font(overlay, session_call_action, component_get_value, parts):
    component_get_value(O.TITLE, 5)  # Times italic
    overlay.title.set_font(**{"font_family": None, "font_style": None, **parts})
    font = 4 * parts.get("font_family", FF.TIMES) + parts.get("font_style", FS.ITALIC)
    session_call_action.assert_called_once_with("scripting.setWcsOverlay", {"title": {"font": font}})


@pytest.mark.parametrize(
    "call",
    [
        lambda w: w.title.set_font_size("20"),
        lambda w: w.grid.set_width(float("nan")),
        lambda w: w.numbers.set_precision(1.5),
        lambda w: w.numbers.set_format(None, "x"),
        lambda w: w.title.set_color("not a color"),
        lambda w: w.colorbar.label.set_rotation(45),
    ],
)
def test_settings_of_the_wrong_type(overlay, session_call_action, call):
    with pytest.raises(CartaValidationFailed):
        call(overlay)
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "parameter,expected",
    [
        ("title.fontSize", "font_size"),
        ("grid.gapX", "gap_x"),
        ("ticks.majorLength", "length"),
        ("global.tolerance", "tolerance"),
        ("colorbar.width", "width"),
        ("colorbar.borderWidth", "width"),
        ("colorbar.tickLen", "length"),
        ("colorbar.labelRotation", "rotation"),
        ("colorbar.numberPrecision", "precision"),
    ],
)
def test_name_of_a_refused_setting(parameter, expected):
    assert python_parameter(f"settings.{parameter}", "scripting.setWcsOverlay") == expected


def test_the_documentation_of_the_widths_has_every_range():
    doc = Grid.set_width.__doc__
    for name, (low, high) in RANGES.items():
        if name.lower().endswith("width"):
            assert (f"at least {low}" if high is None else f"from {low} to {high}") in doc, name


@pytest.mark.parametrize("args,color", [((), "auto-black"), ((PC.WHITE,), "auto-white"), (("#000000",), "#000000")])
def test_set_publication_style(overlay, session_call_action, args, color):
    overlay.set_publication_style(*args)
    session_call_action.assert_called_once()
    action, settings = session_call_action.call_args.args
    assert action == "scripting.setWcsOverlay" and settings.pop("global") == {"color": color}
    colorbar = settings.pop("colorbar")
    assert set(colorbar) == {"hasCustomColor"} | {f"has{x}CustomColor" for x in ("Border", "Tick", "Number", "Label")}
    assert set(settings) == {"title", "grid", "border", "ticks", "axes", "numbers", "labels"}
    assert all(section == {"hasCustomColor": False} for section in settings.values()) and not any(colorbar.values())


def test_set_publication_style_refuses_other_values(overlay, session_call_action):
    with pytest.raises(CartaValidationFailed):
        overlay.set_publication_style("no color")
    session_call_action.assert_not_called()


@pytest.mark.parametrize("comp_enum", set(O) - {O.BEAM})
def test_color(overlay, component_get_value, comp_enum):
    comp_get_value = component_get_value(comp_enum, "auto-rose")
    comp = overlay.get(comp_enum)
    color = comp.color
    comp_get_value.assert_called_with("color")
    assert color is PC.ROSE


@pytest.mark.parametrize("comp_enum", set(O) - {O.GLOBAL, O.BEAM})
def test_custom_color(overlay, component_get_value, comp_enum):
    comp_get_value = component_get_value(comp_enum, True)
    comp = overlay.get(comp_enum)
    custom_color = comp.custom_color
    comp_get_value.assert_called_with("hasCustomColor")
    assert custom_color is True


@pytest.mark.parametrize("comp_enum", [O.TITLE, O.LABELS])
def test_custom_text(overlay, component_get_value, comp_enum):
    comp_get_value = component_get_value(comp_enum, True)
    comp = overlay.get(comp_enum)
    custom_text = comp.custom_text
    comp_get_value.assert_called_with("hasCustomText")
    assert custom_text is True


@pytest.mark.parametrize("comp_enum", [O.TITLE, O.NUMBERS, O.LABELS])
def test_font(overlay, component_get_value, comp_enum):
    comp = overlay.get(comp_enum)
    comp_get_value = component_get_value(comp_enum, 5)
    family, style = comp.font
    comp_get_value.assert_called_with("font")
    assert family is FF.TIMES
    assert style is FS.ITALIC


@pytest.mark.parametrize("comp_enum", [O.TITLE, O.NUMBERS, O.LABELS])
def test_font_arial(overlay, component_get_value, comp_enum):
    comp = overlay.get(comp_enum)
    comp_get_value = component_get_value(comp_enum, 10)
    family, style = comp.font
    comp_get_value.assert_called_with("font")
    assert family is FF.ARIAL
    assert style is FS.BOLD


@pytest.mark.parametrize("comp_enum", [O.TITLE, O.NUMBERS, O.LABELS])
def test_font_size(overlay, component_get_value, comp_enum):
    comp = overlay.get(comp_enum)
    comp_get_value = component_get_value(comp_enum, 20)
    comp.font_size
    comp_get_value.assert_called_with("fontSize")


@pytest.mark.parametrize("comp_enum", set(O) - {O.GLOBAL, O.TICKS, O.BEAM})
def test_show_hide(mocker, overlay, component_method, comp_enum):
    comp = overlay.get(comp_enum)
    comp_method = component_method(comp_enum)("set_visible", None)

    comp.show()
    comp.hide()

    comp_method.assert_has_calls(
        [
            mocker.call(True),
            mocker.call(False),
        ]
    )


@pytest.mark.parametrize("comp_enum", set(O) - {O.GLOBAL, O.TICKS, O.BEAM})
def test_visible(overlay, component_get_value, comp_enum):
    comp = overlay.get(comp_enum)
    comp_get_value = component_get_value(comp_enum, True)
    visible = comp.visible
    comp_get_value.assert_called_with("isVisible")
    assert visible is True


@pytest.mark.parametrize("comp_enum", [O.GRID, O.BORDER, O.AXES, O.TICKS, O.COLORBAR])
def test_width(overlay, component_get_value, comp_enum):
    comp = overlay.get(comp_enum)
    comp_get_value = component_get_value(comp_enum, 5)
    width = comp.width
    comp_get_value.assert_called_with("width")
    assert width == 5


def test_global_tolerance(overlay, component_get_value):
    global_get_value = component_get_value(O.GLOBAL, 85)
    tolerance = overlay.global_.tolerance
    global_get_value.assert_called_with("tolerance")
    assert tolerance == 85


def test_global_labelling(overlay, component_get_value):
    global_get_value = component_get_value(O.GLOBAL, "Exterior")
    labelling = overlay.global_.labelling
    global_get_value.assert_called_with("labelType")
    assert labelling is LT.EXTERIOR


@pytest.mark.parametrize("system", CS)
def test_global_set_coordinate_system(overlay, component_call_action, system):
    global_call_action = component_call_action(O.GLOBAL)
    overlay.global_.set_coordinate_system(system)
    global_call_action.assert_called_with("setSystem", system)


def test_global_set_coordinate_system_invalid(overlay):
    with pytest.raises(CartaValidationFailed) as e:
        overlay.global_.set_coordinate_system("invalid")
    assert "Invalid function parameter" in str(e.value)


def test_global_coordinate_system(overlay, component_get_value):
    global_get_value = component_get_value(O.GLOBAL, "AUTO")
    system = overlay.global_.coordinate_system
    global_get_value.assert_called_with("system")
    assert isinstance(system, CS)


def test_grid_gap(mocker, overlay, component_get_value):
    grid_get_value = component_get_value(O.GRID)
    grid_get_value.side_effect = [2, 3]
    gap_x, gap_y = overlay.grid.gap
    grid_get_value.assert_has_calls([mocker.call("gapX"), mocker.call("gapY")])
    assert gap_x == 2
    assert gap_y == 3


def test_grid_custom_gap(overlay, component_get_value):
    grid_get_value = component_get_value(O.GRID, True)
    custom_gap = overlay.grid.custom_gap
    grid_get_value.assert_called_with("hasCustomGap")
    assert custom_gap is True


@pytest.mark.parametrize(
    "x,y",
    [
        ("invalid", "invalid"),
        (NF.DEGREES, "invalid"),
        ("invalid", NF.DEGREES),
    ],
)
def test_numbers_set_format_invalid(overlay, x, y):
    with pytest.raises(CartaValidationFailed) as e:
        overlay.numbers.set_format(x, y)
    assert "Invalid function parameter" in str(e.value)


def test_numbers_format(overlay, component_get_value, mocker):
    numbers_get_value = component_get_value(O.NUMBERS)
    numbers_get_value.side_effect = [NF.DEGREES, NF.DEGREES]
    x, y = overlay.numbers.format
    numbers_get_value.assert_has_calls(
        [
            mocker.call("formatTypeX"),
            mocker.call("formatTypeY"),
        ]
    )
    assert isinstance(x, NF)
    assert isinstance(y, NF)


def test_numbers_format_without_wcs(overlay, component_get_value):
    numbers_get_value = component_get_value(O.NUMBERS)
    numbers_get_value.side_effect = [None, None]
    assert overlay.numbers.format == (None, None)


def test_numbers_precision(overlay, component_get_value):
    numbers_get_value = component_get_value(O.NUMBERS, 3)
    precision = overlay.numbers.precision
    numbers_get_value.assert_called_with("precision")
    assert precision == 3


def test_numbers_custom_precision(overlay, component_get_value):
    numbers_get_value = component_get_value(O.NUMBERS)
    numbers_get_value.side_effect = [True]
    custom_precision = overlay.numbers.custom_precision
    numbers_get_value.assert_called_with("hasCustomPrecision")
    assert custom_precision is True


def test_labels_text(mocker, overlay, component_get_value):
    labels_get_value = component_get_value(O.LABELS)
    labels_get_value.side_effect = ["AAA", "BBB"]
    label_x, label_y = overlay.labels.text
    labels_get_value.assert_has_calls([mocker.call("customLabelX"), mocker.call("customLabelY")])
    assert label_x == "AAA"
    assert label_y == "BBB"


def test_ticks_density(mocker, overlay, component_get_value):
    ticks_get_value = component_get_value(O.TICKS)
    ticks_get_value.side_effect = [2, 3]
    density_x, density_y = overlay.ticks.density
    ticks_get_value.assert_has_calls([mocker.call("densityX"), mocker.call("densityY")])
    assert density_x == 2
    assert density_y == 3


def test_ticks_custom_density(overlay, component_get_value):
    ticks_get_value = component_get_value(O.TICKS, True)
    custom_density = overlay.ticks.custom_density
    ticks_get_value.assert_called_with("hasCustomDensity")
    assert custom_density is True


def test_ticks_draw_on_all_edges(overlay, component_get_value):
    ticks_get_value = component_get_value(O.TICKS, True)
    draw_on_all_edges = overlay.ticks.draw_on_all_edges
    ticks_get_value.assert_called_with("shouldDrawAll")
    assert draw_on_all_edges is True


def test_ticks_minor_length(overlay, component_get_value):
    ticks_get_value = component_get_value(O.TICKS, 3)
    minor_length = overlay.ticks.minor_length
    ticks_get_value.assert_called_with("length")
    assert minor_length == 3


def test_ticks_major_length(overlay, component_get_value):
    ticks_get_value = component_get_value(O.TICKS, 3)
    major_length = overlay.ticks.major_length
    ticks_get_value.assert_called_with("majorLength")
    assert major_length == 3


def test_colorbar_interactive(overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR, True)
    interactive = overlay.colorbar.interactive
    colorbar_get_value.assert_called_with("isInteractive")
    assert interactive is True


def test_colorbar_offset(overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR, 3)
    offset = overlay.colorbar.offset
    colorbar_get_value.assert_called_with("offset")
    assert offset == 3


def test_colorbar_position(overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR, "bottom")
    position = overlay.colorbar.position
    colorbar_get_value.assert_called_with("position")
    assert position is CP.BOTTOM


def test_colorbar_get_border_properties(mocker, overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR)
    colorbar_get_value.side_effect = [True, 3, "auto-rose", True]

    visible = overlay.colorbar.border.visible
    width = overlay.colorbar.border.width
    color = overlay.colorbar.border.color
    custom_color = overlay.colorbar.border.custom_color

    colorbar_get_value.assert_has_calls(
        [
            mocker.call("isBorderVisible", return_path=None),
            mocker.call("borderWidth", return_path=None),
            mocker.call("borderColor", return_path=None),
            mocker.call("hasBorderCustomColor", return_path=None),
        ]
    )

    assert visible is True
    assert width == 3
    assert color is PC.ROSE
    assert custom_color is True


def test_colorbar_get_ticks_properties(mocker, overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR)
    colorbar_get_value.side_effect = [True, 3, "auto-rose", True, 3, 3]

    visible = overlay.colorbar.ticks.visible
    width = overlay.colorbar.ticks.width
    color = overlay.colorbar.ticks.color
    custom_color = overlay.colorbar.ticks.custom_color
    density = overlay.colorbar.ticks.density
    length = overlay.colorbar.ticks.length

    colorbar_get_value.assert_has_calls(
        [
            mocker.call("isTickVisible", return_path=None),
            mocker.call("tickWidth", return_path=None),
            mocker.call("tickColor", return_path=None),
            mocker.call("hasTickCustomColor", return_path=None),
            mocker.call("tickDensity", return_path=None),
            mocker.call("tickLen", return_path=None),
        ]
    )

    assert visible is True
    assert width == 3
    assert color is PC.ROSE
    assert custom_color is True
    assert density == 3
    assert length == 3


def test_colorbar_get_numbers_properties(mocker, overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR)
    colorbar_get_value.side_effect = [True, 3, True, "auto-rose", True, 10, 20, 90]

    visible = overlay.colorbar.numbers.visible
    precision = overlay.colorbar.numbers.precision
    custom_precision = overlay.colorbar.numbers.custom_precision
    color = overlay.colorbar.numbers.color
    custom_color = overlay.colorbar.numbers.custom_color
    family, style = overlay.colorbar.numbers.font
    font_size = overlay.colorbar.numbers.font_size
    rotation = overlay.colorbar.numbers.rotation

    colorbar_get_value.assert_has_calls(
        [
            mocker.call("isNumberVisible", return_path=None),
            mocker.call("numberPrecision", return_path=None),
            mocker.call("hasNumberCustomPrecision", return_path=None),
            mocker.call("numberColor", return_path=None),
            mocker.call("hasNumberCustomColor", return_path=None),
            mocker.call("numberFont", return_path=None),
            mocker.call("numberFontSize", return_path=None),
            mocker.call("numberRotation", return_path=None),
        ]
    )

    assert visible is True
    assert precision == 3
    assert custom_precision is True
    assert color is PC.ROSE
    assert custom_color is True
    assert family is FF.ARIAL
    assert style is FS.BOLD
    assert font_size == 20
    assert rotation == 90


def test_colorbar_get_label_properties(mocker, overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR)
    colorbar_get_value.side_effect = [True, "auto-rose", True, True, 10, 20, 90]

    visible = overlay.colorbar.label.visible
    color = overlay.colorbar.label.color
    custom_color = overlay.colorbar.label.custom_color
    custom_text = overlay.colorbar.label.custom_text
    family, style = overlay.colorbar.label.font
    font_size = overlay.colorbar.label.font_size
    rotation = overlay.colorbar.label.rotation

    colorbar_get_value.assert_has_calls(
        [
            mocker.call("isLabelVisible", return_path=None),
            mocker.call("labelColor", return_path=None),
            mocker.call("hasLabelCustomColor", return_path=None),
            mocker.call("hasLabelCustomText", return_path=None),
            mocker.call("labelFont", return_path=None),
            mocker.call("labelFontSize", return_path=None),
            mocker.call("labelRotation", return_path=None),
        ]
    )

    assert visible is True
    assert color is PC.ROSE
    assert custom_color is True
    assert custom_text is True
    assert family is FF.ARIAL
    assert style is FS.BOLD
    assert font_size == 20
    assert rotation == 90


def test_colorbar_get_gradient_properties(mocker, overlay, component_get_value):
    colorbar_get_value = component_get_value(O.COLORBAR)
    colorbar_get_value.side_effect = [True]
    visible = overlay.colorbar.gradient.visible
    colorbar_get_value.assert_has_calls(
        [
            mocker.call("isGradientVisible", return_path=None),
        ]
    )
    assert visible is True


# PER-IMAGE WCS
# These tests check that the per-image functions are called. Those functions are tested in test_image.


def test_beam_set_position(overlay, mock_images, image_beam_method):
    image_beam_set_position = image_beam_method("set_position", None)
    overlay.beam.set_position(2, 3, [0])
    image_beam_set_position.assert_called_with(2, 3)


def test_beam_position(overlay, mock_images, image_beam_property):
    image_beam_property("position", (2, 3))
    pos_x, pos_y = overlay.beam.position([0])[0]
    assert pos_x == 2
    assert pos_y == 3


def test_beam_set_type(overlay, mock_images, image_beam_method):
    image_beam_set_type = image_beam_method("set_type", None)
    overlay.beam.set_type(BT.SOLID, [0])
    image_beam_set_type.assert_called_with(BT.SOLID)


def test_beam_type(overlay, mock_images, image_beam_property):
    image_beam_property("type", BT.SOLID)
    beam_type = overlay.beam.type([0])[0]
    assert beam_type is BT.SOLID


def test_beam_set_color(overlay, mock_images, image_beam_method):
    image_beam_set_color = image_beam_method("set_color", None)
    overlay.beam.set_color(PC.ROSE, [0])
    image_beam_set_color.assert_called_with(PC.ROSE)


def test_beam_color(overlay, mock_images, image_beam_property):
    image_beam_property("color", PC.ROSE)
    color = overlay.beam.color([0])[0]
    assert color is PC.ROSE


def test_beam_set_visible(overlay, mock_images, image_beam_method):
    image_beam_set_visible = image_beam_method("set_visible", None)
    overlay.beam.set_visible(True, [0])
    image_beam_set_visible.assert_called_with(True)


def test_beam_show_hide(mocker, overlay, mock_images, image_beam_method):
    image_beam_set_visible = image_beam_method("set_visible", None)

    overlay.beam.show([0])
    overlay.beam.hide([0])

    image_beam_set_visible.assert_has_calls(
        [
            mocker.call(True),
            mocker.call(False),
        ]
    )


def test_beam_visible(overlay, mock_images, image_beam_property):
    image_beam_property("visible", True)
    visible = overlay.beam.visible([0])[0]
    assert visible


def test_beam_set_width(overlay, mock_images, image_beam_method):
    image_beam_set_width = image_beam_method("set_width", None)
    overlay.beam.set_width(2, [0])
    image_beam_set_width.assert_called_with(2)


def test_beam_width(overlay, mock_images, image_beam_property):
    image_beam_property("width", 2)
    width = overlay.beam.width([0])[0]
    assert width == 2


def test_colorbar_set_text(overlay, mock_images, image, mock_method):
    image_set_colorbar_text = mock_method(image.wcs.colorbar.label)("set_text", None)
    overlay.colorbar.label.set_text("Custom text here!", [0])
    image_set_colorbar_text.assert_called_with("Custom text here!")


def test_colorbar_text(overlay, mock_images, image, mock_property):
    mock_property("carta.wcs_overlay.ImageWCSOverlay.ImageColorbar.ImageColorbarLabel")("text", "Custom text here!")
    text = overlay.colorbar.label.text([0])[0]
    assert text == "Custom text here!"


def test_title_set_text(overlay, mock_images, image, mock_method):
    image_set_title_text = mock_method(image.wcs.title)("set_text", None)
    overlay.title.set_text("Custom text here!", [0])
    image_set_title_text.assert_called_with("Custom text here!")


def test_title_text(overlay, mock_images, image, mock_property):
    mock_property("carta.wcs_overlay.ImageWCSOverlay.ImageTitle")("text", "Custom text here!")
    text = overlay.title.text([0])[0]
    assert text == "Custom text here!"


def test_image_colorbar_label_set_text_validates_string(image, mock_call_action):
    image_call_action = mock_call_action(image)
    assert "{0}" not in image.wcs.colorbar.label.set_text.__doc__

    with pytest.raises(CartaValidationFailed):
        image.wcs.colorbar.label.set_text(123)
    image_call_action.assert_not_called()


@pytest.mark.parametrize("value,expected", [("ICRS", CS.ICRS), ("GALACTIC", CS.GALACTIC), (None, None)])
def test_global_effective_coordinate_system(overlay, component_get_value, value, expected):
    mock_get_value = component_get_value(O.GLOBAL, value)
    assert overlay.global_.effective_coordinate_system == expected
    mock_get_value.assert_called_with("explicitSystem")


def test_global_settings_is_global_component(overlay):
    from carta.wcs_overlay import Global

    assert isinstance(overlay.global_settings, Global)
    assert overlay.global_settings is overlay.global_


def test_header_sky_system_reads_the_frontend_defaults(session, mocker):
    values = {"defaultSystem": "FK5", "defaultEquinox": "1975.0007435379207", "defaultEpoch": "1975.0"}
    get_value = mocker.patch.object(session.wcs.global_, "get_value", side_effect=values.__getitem__)
    assert session.wcs.global_._header_sky_system() == ("FK5", "1975.0007435379207", "1975.0")
    assert get_value.call_count == 3


@pytest.mark.parametrize("method_name", ["call_action", "get_value"])
@pytest.mark.parametrize("path", ["isVisible.value", "setFoo.bar", "a.b"])
def test_colorbar_component_rejects_dotted_paths(
    overlay, component_call_action, component_get_value, method_name, path
):
    colorbar_call_action = component_call_action(O.COLORBAR)
    colorbar_get_value = component_get_value(O.COLORBAR)

    with pytest.raises(CartaValidationFailed) as e:
        getattr(overlay.colorbar.border, method_name)(path)

    assert "dotted path" in str(e.value)
    colorbar_call_action.assert_not_called()
    colorbar_get_value.assert_not_called()


# HTML COLORS AND THE PUBLICATION STYLE


@pytest.mark.parametrize("color", ["#00000", "not a color", 3])
def test_set_color_refuses_other_values(overlay, color):
    with pytest.raises(CartaValidationFailed):
        overlay.global_.set_color(color)


@pytest.mark.parametrize("comp_enum", set(O) - {O.BEAM})
def test_color_which_is_not_in_the_palette(overlay, component_get_value, comp_enum):
    # The GUI's colour picker stores other colours as hex triplets.
    component_get_value(comp_enum, "#0a1b2c")
    assert overlay.get(comp_enum).color == "#0a1b2c"


def test_beam_set_color_takes_html_colors(overlay, mock_images, image_beam_method):
    image_beam_set_color = image_beam_method("set_color", None)
    overlay.beam.set_color("#000000", [0])
    image_beam_set_color.assert_called_with("#000000")


def test_image_beam_color_which_is_not_in_the_palette(image, mocker):
    mocker.patch.object(image.wcs.beam, "get_value", return_value="#0a1b2c")
    assert image.wcs.beam.color == "#0a1b2c"


def custom_color_calls(overlay, mocker):
    """Mock the call_action of every component with a custom color flag, and return the mocks by component."""
    components = {
        "title": overlay.title,
        "grid": overlay.grid,
        "border": overlay.border,
        "ticks": overlay.ticks,
        "axes": overlay.axes,
        "numbers": overlay.numbers,
        "labels": overlay.labels,
        "colorbar": overlay.colorbar,
        "colorbar.border": overlay.colorbar.border,
        "colorbar.ticks": overlay.colorbar.ticks,
        "colorbar.numbers": overlay.colorbar.numbers,
        "colorbar.label": overlay.colorbar.label,
    }
    return {name: mocker.patch.object(component, "set_custom_color") for name, component in components.items()}
