import pytest

from carta.constants import DARK_THEME, LIGHT_THEME, FontFamily, FontStyle, PaletteColor
from tests.helpers import load_script

check = load_script("check_frontend_values")
palette = load_script("update_palette_colours")

FAMILIES = ["sans-serif", "times", "arial", "palatino", "courier new"]
STYLES = ["", "italic ", "bold ", "bold italic "]
NAMES = sorted({color.value.removeprefix("auto-") for color in PaletteColor})
SELECTABLE = [name for name in NAMES if name not in ("white", "black")]


def enum_name(color):
    return "".join(part.title() for part in color.split("_"))


def write_frontend(root, colors=SELECTABLE, extra=("white", "black"), fonts=None, light=LIGHT_THEME, dark=DARK_THEME):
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
    if fonts is None:
        fonts = [f"{style}{{size}} {family}" for family in FAMILIES for style in STYLES]
    (root / "wasm_src/ast_wrapper").mkdir(parents=True)
    font_lines = ",\n".join(f'    "{font}"' for font in fonts)
    (root / "wasm_src/ast_wrapper/post.ts").write_text(
        f'Module.fonts = [\n{font_lines}\n];\n\nModule.colors = [\n    "blue"\n];\n'
    )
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


@pytest.mark.parametrize("fonts_swapped", [(9, 10)])
def test_fonts_in_another_order(tmp_path, fonts_swapped):
    # The order of the frontend before CARTA 5.0.
    fonts = [f"{style}{{size}} {family}" for family in FAMILIES for style in STYLES]
    i, j = fonts_swapped
    fonts[i], fonts[j] = fonts[j], fonts[i]
    frontend = write_frontend(tmp_path, fonts=fonts)
    assert check.check_fonts(frontend) == [
        "Font 9 (ARIAL, ITALIC) is 'bold {size} arial' in the frontend, not 'italic {size} arial'.",
        "Font 10 (ARIAL, BOLD) is 'italic {size} arial' in the frontend, not 'bold {size} arial'.",
    ]


def test_fonts_of_another_length(tmp_path):
    fonts = [f"{style}{{size}} {family}" for family in FAMILIES for style in STYLES][:-1]
    frontend = write_frontend(tmp_path, fonts=fonts)
    problems = check.check_fonts(frontend)
    assert (
        problems[0]
        == f"The frontend has 19 fonts, but FontFamily and FontStyle give {len(FontFamily) * len(FontStyle)}."
    )
    assert "Font 19 (COURIER_NEW, BOLD_ITALIC) is None" in problems[1]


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
