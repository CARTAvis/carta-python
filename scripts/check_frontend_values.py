#!/usr/bin/env -S uv run

"""Check values which carta-python copies from carta-frontend and which the enum and API checks do not cover.

Usage: uv run scripts/check_frontend_values.py <carta-frontend>

<carta-frontend> is a carta-frontend checkout with its npm packages installed. The checks are:

- palette members: the members of PaletteColor are the frontend's SUPPORTED_COLORS with an "auto-" prefix;
- palette colours: LIGHT_THEME and DARK_THEME are Blueprint's colours for them (see update_palette_colours.py);
- fonts: the frontend's font list has the font of FontFamily f and FontStyle s at index 4 * f + s;
- ranges: the ranges in the documentation of carta-python are those which the frontend checks.

It prints one line for each difference and exits with status 1 if there is any.
"""

import importlib.util
import json
import pathlib
import re
import sys

try:
    from carta.animator import FRAME_RATE_RANGE, STEP_RANGE
    from carta.channel_map import MAX_GRID_SIZE
    from carta.constants import DARK_THEME, LIGHT_THEME, FontFamily, FontStyle, PaletteColor
    from carta.raster import ALPHA_RANGES, GAMMA_RANGE
    from carta.region import STYLE_RANGES
    from carta.wcs_overlay import RANGES
except ImportError:
    sys.exit("Cannot import carta. Run this script from the carta-python repository with uv run.")


def _load_update_palette_colours():
    """The update_palette_colours script next to this one, loaded without changing sys.path or sys.modules."""
    path = pathlib.Path(__file__).resolve().with_name("update_palette_colours.py")
    spec = importlib.util.spec_from_file_location("_update_palette_colours", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


update_palette_colours = _load_update_palette_colours()

SELECTABLE_COLOR_ENUM = "src/enums/color.ts"
COLOR_CONSTANTS = "src/utilities/color/constants.ts"
FONT_LIST = "src/ast_wrapper/canvasGrf.ts"
ANIMATOR = "src/stores/AnimatorStore/AnimatorStore.ts"
CHANNEL_MAP = "src/stores/ChannelMapStore/ChannelMapStore.ts"
SCALING = "src/utilities/scaling/scaling.ts"
OVERLAY_RULES = "src/stores/OverlayStore/overlaySettingRules.ts"
REGION_RULES = "src/stores/Frame/Region/regionStyleRules.ts"
PREFERENCE_KEYS = "src/enums/preference.ts"
PREFERENCES_SCHEMA = "schemas/preferences_schema_2.json"

FONT_FAMILIES = {
    FontFamily.SANS_SERIF: "sans-serif",
    FontFamily.TIMES: "times",
    FontFamily.ARIAL: "arial",
    FontFamily.PALATINO: "palatino",
    FontFamily.COURIER_NEW: "courier new",
}
"""The name of each font family in the frontend's font list."""

FONT_STYLES = {
    FontStyle.NORMAL: "",
    FontStyle.ITALIC: "italic ",
    FontStyle.BOLD: "bold ",
    FontStyle.BOLD_ITALIC: "bold italic ",
}
"""The prefix of each font style in the frontend's font list."""


def _block(text, pattern, what):
    """The text between the braces or brackets after *pattern*."""
    match = re.search(pattern, text, re.DOTALL)
    if match is None:
        raise ValueError(f"Cannot find {what}.")
    return match.group(1)


def supported_colors(frontend):
    """The frontend's SUPPORTED_COLORS, read from the SelectableColor enum and the color constants."""
    frontend = pathlib.Path(frontend)
    enum = _block(
        (frontend / SELECTABLE_COLOR_ENUM).read_text(), r"export enum SelectableColor \{(.*?)\}", "SelectableColor"
    )
    values = dict(re.findall(r'(\w+)\s*=\s*"([^"]+)"', enum))
    constants = (frontend / COLOR_CONSTANTS).read_text()
    selectable = _block(constants, r"SELECTABLE_COLORS[^=]*=\s*\[(.*?)\]", "SELECTABLE_COLORS")
    supported = _block(constants, r"SUPPORTED_COLORS[^=]*=\s*\[(.*?)\]", "SUPPORTED_COLORS")
    if "...SELECTABLE_COLORS" not in supported:
        raise ValueError("SUPPORTED_COLORS does not contain SELECTABLE_COLORS.")
    colors = []
    for name in re.findall(r"SelectableColor\.(\w+)", selectable):
        if name not in values:
            raise ValueError(
                f"SELECTABLE_COLORS in {COLOR_CONSTANTS} has SelectableColor.{name}, "
                f"which this script cannot find in {SELECTABLE_COLOR_ENUM}."
            )
        colors.append(values[name])
    return colors + re.findall(r'"([^"]+)"', supported)


def font_list(frontend):
    """The frontend's font list, which it makes from the font families and one template for each style."""
    text = (pathlib.Path(frontend) / FONT_LIST).read_text()
    pattern = r"const FONTS: string\[\] = \[(.*?)\]\.flatMap\(family => \[(.*?)\]\)"
    match = re.search(pattern, text, re.DOTALL)
    if match is None:
        raise ValueError(f"Cannot find FONTS in {FONT_LIST}.")
    families, templates = re.findall(r'"([^"]+)"', match[1]), re.findall(r"`([^`]+)`", match[2])
    return [template.replace("${family}", family) for family in families for template in templates]


def check_palette_members(frontend):
    """Differences between PaletteColor and the frontend's SUPPORTED_COLORS."""
    frontend_colors = {f"auto-{color}" for color in supported_colors(frontend)}
    ours = {color.value for color in PaletteColor}
    return [
        f"PaletteColor has {value}, which the frontend does not support." for value in sorted(ours - frontend_colors)
    ] + [
        f"The frontend supports {value}, which PaletteColor does not have." for value in sorted(frontend_colors - ours)
    ]


def check_palette_colours(frontend):
    """Differences between LIGHT_THEME and DARK_THEME and Blueprint's colours."""
    light, dark = update_palette_colours.themes(update_palette_colours.blueprint_colours(frontend))
    problems = []
    for name, ours, theirs in (("LIGHT_THEME", LIGHT_THEME, light), ("DARK_THEME", DARK_THEME, dark)):
        for key in sorted(set(ours) | set(theirs)):
            if ours.get(key) != theirs.get(key):
                problems.append(f"{name}[{key!r}] is {ours.get(key)}, but Blueprint has {theirs.get(key)}.")
    if problems:
        problems.append("Update the palette colours with scripts/update_palette_colours.py.")
    return problems


def check_fonts(frontend):
    """Differences between FontFamily and FontStyle and the frontend's font list."""
    fonts = font_list(frontend)
    problems = []
    if len(fonts) != len(FontFamily) * len(FontStyle):
        problems.append(
            f"The frontend has {len(fonts)} fonts, but FontFamily and FontStyle give {len(FontFamily) * len(FontStyle)}."
        )
    for family in FontFamily:
        for style in FontStyle:
            index = 4 * family + style
            expected = f"{FONT_STYLES[style]}{{size}} {FONT_FAMILIES[family]}"
            actual = fonts[index] if index < len(fonts) else None
            if actual != expected:
                problems.append(
                    f"Font {index} ({family.name}, {style.name}) is {actual!r} in the frontend, not {expected!r}."
                )
    return problems


def scaling_ranges(frontend):
    """The range of the parameter of each scaling type in the frontend, by name. The schema of the preferences has them, or else the code."""
    frontend = pathlib.Path(frontend)
    keys = dict(re.findall(r'(\w+) = "(\w+)"', (frontend / PREFERENCE_KEYS).read_text()))
    schema = json.loads((frontend / PREFERENCES_SCHEMA).read_text())["properties"]
    pattern = r"\[FrameScaling\.(\w+), createScalingParameterConfig\(PreferenceKeys\.(\w+), ([\d_.]+), ([\d_.]+),"
    ranges = {}
    for name, key, low, high in re.findall(pattern, (frontend / SCALING).read_text()):
        entry = schema.get(keys[key], {})
        ranges[name] = (entry.get("minimum", float(low)), entry.get("maximum", float(high)))
    return ranges


def overlay_ranges(frontend):
    """The range of each number of the WCS overlay in the frontend, such as ``{"title.fontSize": (7, 96)}``."""
    text = (pathlib.Path(frontend) / OVERLAY_RULES).read_text()
    font_size = _block(text, r"const FONT_SIZE = (\{.*?\})", "FONT_SIZE")
    rules = _block(text, r"OVERLAY_SETTING_RULES = \{\n(.*?)\n\} as const", "OVERLAY_SETTING_RULES").replace(
        "FONT_SIZE", font_size
    )
    ranges = {}
    # A section is one line, or ends at a brace with the same indentation.
    for section, one_line, lines in re.findall(
        r"^    (\w+): \{(?:([^\n]+)\},?|\n(.*?)\n    \},?)$", rules, re.DOTALL | re.MULTILINE
    ):
        for name, low, high in re.findall(
            r'(\w+): \{kind: "number", min: ([\d.]+)(?:, max: ([\d.]+))?', one_line or lines
        ):
            ranges[f"{section}.{name}"] = (float(low), float(high) if high else None)
    return ranges


def check_overlay_ranges(frontend):
    """Differences between the ranges of the WCS overlay in carta-python and those which the frontend checks."""
    theirs = overlay_ranges(frontend)
    return [
        f"The range of {name} is {RANGES.get(name)}, but {theirs.get(name)} in the frontend."
        for name in sorted(set(RANGES) | set(theirs))
        if RANGES.get(name) != theirs.get(name)
    ]


def check_ranges(frontend):
    """Differences between the ranges of carta-python and those which the frontend checks."""
    text = (pathlib.Path(frontend) / CHANNEL_MAP).read_text()
    size = int(_block(text, r"MAX_GRID_SIZE = (\d+);", "MAX_GRID_SIZE"))
    problems = [f"MAX_GRID_SIZE is {MAX_GRID_SIZE}, but {size} in the frontend."] if size != MAX_GRID_SIZE else []
    animator = (pathlib.Path(frontend) / ANIMATOR).read_text()
    for name, limits, suffix in (
        ("FRAME_RATE_RANGE", FRAME_RATE_RANGE, "FrameRate"),
        ("STEP_RANGE", STEP_RANGE, "Step"),
    ):
        found = tuple(int(_block(animator, rf"{end}{suffix}: number = (\d+);", end + suffix)) for end in ("min", "max"))
        if found != limits:
            problems.append(f"{name} is {limits}, but {found} in the frontend.")
    ours = {scaling.name: limits for scaling, limits in ALPHA_RANGES.items()} | {"GAMMA": GAMMA_RANGE}
    theirs = scaling_ranges(frontend)
    for name in sorted(set(ours) | set(theirs)):
        if ours.get(name) != theirs.get(name):
            problems.append(
                f"The range of the {name} scaling is {ours.get(name)}, but {theirs.get(name)} in the frontend."
            )
    return problems


def check_region_ranges(frontend):
    """Differences between the ranges of the region styles in carta-python and those which the frontend checks."""
    text = (pathlib.Path(frontend) / REGION_RULES).read_text()
    limits = r'\{kind: "(?:number|offset)", min: (-?[\d.]+), max: ([\d.]+)'
    named = {name: (float(low), float(high)) for name, low, high in re.findall(rf"const (\w+) = {limits}", text)}
    theirs = {name: (float(low), float(high)) for name, low, high in re.findall(rf"(\w+): {limits}", text)}
    theirs |= {name: named[value] for name, value in re.findall(r"(\w+): (\w+)", text) if value in named}
    return [
        f"The range of {name} is {ours}, but {theirs.get(name)} in the frontend."
        for name, ours in STYLE_RANGES.items()
        if ours != theirs.get(name)
    ]


CHECKS = (
    check_palette_members,
    check_palette_colours,
    check_fonts,
    check_ranges,
    check_overlay_ranges,
    check_region_ranges,
)


def main():
    """Run all checks against a carta-frontend checkout."""
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[2])
    problems = []
    for check in CHECKS:
        try:
            problems += check(sys.argv[1])
        except (OSError, KeyError, ValueError) as e:
            problems.append(f"{check.__name__}: {e.args[0] if isinstance(e, KeyError) else e}")
    for problem in problems:
        print(problem)
    if problems:
        sys.exit(1)
    print(f"The palette colours, the fonts and the ranges match the frontend in {sys.argv[1]}.")


if __name__ == "__main__":
    main()
