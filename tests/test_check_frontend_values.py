import json

import pytest

from carta.region import STYLE_RANGES
from carta.wcs_overlay import RANGES
from carta.constants import DARK_THEME, LIGHT_THEME, FontFamily, FontStyle, PaletteColor
from tests.helpers import load_script

check = load_script("check_frontend_values")
palette = load_script("update_palette_colours")

FAMILIES = ["sans-serif", "times", "arial", "palatino", "courier new"]
STYLES = ["", "italic ", "bold ", "bold italic "]
NAMES = sorted({color.value.removeprefix("auto-") for color in PaletteColor})
SELECTABLE = [name for name in NAMES if name not in ("white", "black")]


SCALING_RANGES = {
    "LOG": (0.1, 1000000),
    "GAMMA": (0.01, 10),
    "POWER": ("0.000001", 1000000),
    "SINH": (0.05, 3),
    "ASINH": ("0.000001", 3),
}


def region_table(ranges):
    """The rules of the region styles as the frontend writes them, with a name for the range of the lengths and the offsets."""
    text = 'const LENGTH = {kind: "number", min: 0, max: 50} as const;\nconst OFFSET = {kind: "offset", min: -50, max: 50};\n'
    named = {(0, 50): "LENGTH", (-50, 50): "OFFSET"}
    for name, (low, high) in ranges.items():
        rule = f'{{kind: "number", min: {low}, max: {high}}}'
        text += f"{name}: {named.get((low, high), rule)},\n"
    return text


def overlay_table(ranges):
    """The rules of the WCS overlay as the frontend writes them, with the title in one line."""
    sections = {}
    for name, (low, high) in ranges.items():
        section, key = name.split(".")
        rule = f'{{kind: "number", min: {low}{f", max: {high}" if high is not None else ""}}}'
        sections.setdefault(section, []).append(f"{key}: {'FONT_SIZE' if key == 'fontSize' else rule}")
    text = 'const FONT_SIZE = {kind: "number", min: 7, max: 96} as const;\nexport const OVERLAY_SETTING_RULES = {\n'
    for section, rules in sections.items():
        if section == "title":
            text += f"    title: {{isVisible: SWITCH, {', '.join(rules)}}},\n"
        else:
            text += f"    {section}: {{\n        " + ",\n        ".join(rules) + "\n    },\n"
    return text.removesuffix(",\n") + "\n} as const satisfies SectionRules;\n"


def enum_name(color):
    return "".join(part.title() for part in color.split("_"))


def write_frontend(
    root,
    colors=SELECTABLE,
    extra=("white", "black"),
    families=FAMILIES,
    styles=STYLES,
    light=LIGHT_THEME,
    dark=DARK_THEME,
    grid_size=10,
    schema={},
    overlay_rules=None,
    region_ranges=STYLE_RANGES,
    max_step=50,
):
    """A minimal carta-frontend checkout with the files which the checks read."""
    (root / "src/enums").mkdir(parents=True)
    members = "\n".join(f'    {enum_name(c)} = "{c}",' for c in colors)
    (root / "src/enums/color.ts").write_text(
        f'export enum SelectableColor {{\n{members}\n}}\n\nexport enum ColorMap {{\n    Accent = "accent"\n}}\n'
    )
    (root / "src/utilities/color").mkdir(parents=True)
    listed = ",\n".join(f"    SelectableColor.{enum_name(c)}" for c in colors)
    extras = "".join(f', "{c}"' for c in extra)
    (root / "src/utilities/color/constants.ts").write_text(
        f"export const SELECTABLE_COLORS: string[] = [\n{listed}\n];\n\n"
        f"export const SUPPORTED_COLORS: string[] = [...SELECTABLE_COLORS{extras}];\n"
    )
    (root / "src/ast_wrapper").mkdir(parents=True)
    family_list = ", ".join(f'"{family}"' for family in families)
    templates = ", ".join(f"`{style}{{size}} ${{family}}`" for style in styles)
    (root / "src/ast_wrapper/canvasGrf.ts").write_text(
        f"const FONTS: string[] = [{family_list}].flatMap(family => [{templates}]);\n"
    )
    (root / "src/stores/ChannelMapStore").mkdir(parents=True)
    (root / "src/stores/ChannelMapStore/ChannelMapStore.ts").write_text(
        f"    public static readonly MAX_GRID_SIZE = {grid_size};\n"
    )
    (root / "src/stores/AnimatorStore").mkdir()
    (root / "src/stores/AnimatorStore/AnimatorStore.ts").write_text(
        "@observable maxFrameRate: number = 15;\n@observable minFrameRate: number = 1;\n"
        f"@observable maxStep: number = {max_step};\n@observable minStep: number = 1;\n"
    )
    (root / "src/enums/preference.ts").write_text(
        "".join(f'    KEY_{name} = "scaling{name}",\n' for name in SCALING_RANGES)
    )
    (root / "src/utilities/scaling").mkdir()
    (root / "src/utilities/scaling/scaling.ts").write_text(
        "".join(
            f"    [FrameScaling.{name}, createScalingParameterConfig(PreferenceKeys.KEY_{name}, {low}, {high:_}, 1)],\n"
            for name, (low, high) in SCALING_RANGES.items()
        )
    )
    (root / "src/stores/OverlayStore").mkdir()
    (root / "src/stores/OverlayStore/overlaySettingRules.ts").write_text(overlay_rules or overlay_table(RANGES))
    (root / "src/stores/Frame/Region").mkdir(parents=True)
    (root / "src/stores/Frame/Region/regionStyleRules.ts").write_text(region_table(region_ranges))
    (root / "schemas").mkdir()
    (root / "schemas/preferences_schema_2.json").write_text(json.dumps({"properties": schema}))
    blueprint = root / "node_modules/@blueprintjs/colors/src"
    blueprint.mkdir(parents=True)
    lines = []
    for name, value in light.items():
        lines.append(f'    {name if name in ("BLACK", "WHITE") else name + "2"}: "{value.upper()}",')
    for name, value in dark.items():
        if name not in ("BLACK", "WHITE"):
            lines.append(f'    {name}4: "{value.upper()}",')
    (blueprint / "colors.ts").write_text("export const Colors = {\n" + "\n".join(lines) + "\n};\n")
    return root


def test_everything_matches(tmp_path):
    frontend = write_frontend(tmp_path)
    assert [problem for c in check.CHECKS for problem in c(frontend)] == []


def test_supported_colors(tmp_path):
    frontend = write_frontend(tmp_path)
    assert sorted(check.supported_colors(frontend)) == NAMES


def test_a_palette_colour_which_the_frontend_does_not_have(tmp_path):
    frontend = write_frontend(tmp_path, colors=[c for c in SELECTABLE if c != "cerulean"] + ["cobalt"])
    assert check.check_palette_members(frontend) == [
        "PaletteColor has auto-cerulean, which the frontend does not support.",
        "The frontend supports auto-cobalt, which PaletteColor does not have.",
    ]


def test_black_and_white_must_be_supported(tmp_path):
    frontend = write_frontend(tmp_path, extra=("white",))
    assert check.check_palette_members(frontend) == [
        "PaletteColor has auto-black, which the frontend does not support."
    ]


def test_palette_colours_of_another_blueprint_version(tmp_path):
    frontend = write_frontend(tmp_path, light=LIGHT_THEME | {"BLUE": "#106ba3"})
    problems = check.check_palette_colours(frontend)
    assert problems[0] == "LIGHT_THEME['BLUE'] is #215db0, but Blueprint has #106ba3."
    assert "update_palette_colours.py" in problems[-1]


def test_fonts_in_another_order(tmp_path):
    # The order of the frontend before CARTA 5.0.
    frontend = write_frontend(tmp_path, styles=["", "bold ", "italic ", "bold italic "])
    problems = check.check_fonts(frontend)
    assert len(problems) == 2 * len(FAMILIES)
    assert "Font 9 (ARIAL, ITALIC) is 'bold {size} arial' in the frontend, not 'italic {size} arial'." in problems
    assert "Font 10 (ARIAL, BOLD) is 'italic {size} arial' in the frontend, not 'bold {size} arial'." in problems


def test_fonts_of_another_length(tmp_path):
    problems = check.check_fonts(write_frontend(tmp_path, families=FAMILIES[:-1]))
    assert (
        problems[0]
        == f"The frontend has 16 fonts, but FontFamily and FontStyle give {len(FontFamily) * len(FontStyle)}."
    )
    assert "Font 19 (COURIER_NEW, BOLD_ITALIC) is None" in problems[-1]


def test_ranges(tmp_path):
    # The schema of the preferences comes before the values in the code.
    problems = check.check_ranges(
        write_frontend(tmp_path, grid_size=12, max_step=9, schema={"scalingSINH": {"maximum": 5}})
    )
    assert problems == [
        "MAX_GRID_SIZE is 10, but 12 in the frontend.",
        "STEP_RANGE is (1, 50), but (1, 9) in the frontend.",
        "The range of the SINH scaling is (0.05, 3), but (0.05, 5) in the frontend.",
    ]


def test_main_reports_a_missing_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["check_frontend_values.py", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        check.main()
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "check_palette_members:" in out and "check_fonts:" in out
    assert "run npm ci in carta-frontend first" in out


def test_update_palette_colours_prints_the_constants(tmp_path, monkeypatch, capsys):
    frontend = write_frontend(tmp_path)
    monkeypatch.setattr("sys.argv", ["update_palette_colours.py", str(frontend)])
    palette.main()
    namespace = {}
    exec(capsys.readouterr().out, namespace)
    assert namespace["LIGHT_THEME"] == LIGHT_THEME and namespace["DARK_THEME"] == DARK_THEME


def test_update_palette_colours_refuses_a_missing_colour(tmp_path, monkeypatch):
    frontend = write_frontend(tmp_path, light={k: v for k, v in LIGHT_THEME.items() if k != "CERULEAN"})
    monkeypatch.setattr("sys.argv", ["update_palette_colours.py", str(frontend)])
    with pytest.raises(SystemExit, match="Blueprint has no CERULEAN2 for PaletteColor.CERULEAN."):
        palette.main()


def test_font_tables_cover_the_enums():
    assert set(check.FONT_FAMILIES) == set(FontFamily) and set(check.FONT_STYLES) == set(FontStyle)


def test_a_selectable_colour_which_the_enum_does_not_define(tmp_path):
    frontend = write_frontend(tmp_path)
    constants = frontend / "src/utilities/color/constants.ts"
    constants.write_text(
        constants.read_text().replace("SelectableColor.Blue,", "SelectableColor.Blue,\n    SelectableColor.Teal,")
    )
    with pytest.raises(ValueError, match="has SelectableColor.Teal, which this script cannot find"):
        check.supported_colors(frontend)


def test_loading_the_scripts_leaves_sys_path_and_sys_modules_alone():
    import sys

    assert not any(path.endswith("scripts") for path in sys.path)
    assert "update_palette_colours" not in sys.modules


def test_overlay_ranges(tmp_path):
    rules = overlay_table({**RANGES, "grid.width": (0.001, 40), "border.radius": (0, None)})
    assert check.check_overlay_ranges(write_frontend(tmp_path, overlay_rules=rules)) == [
        "The range of border.radius is None, but (0.0, None) in the frontend.",
        "The range of grid.width is (0.001, None), but (0.001, 40.0) in the frontend.",
    ]


def test_region_ranges(tmp_path):
    frontend = write_frontend(tmp_path, region_ranges={**STYLE_RANGES, "lineWidth": (0.5, 20)})
    assert check.check_region_ranges(frontend) == [
        "The range of lineWidth is (0.5, 10), but (0.5, 20.0) in the frontend."
    ]
