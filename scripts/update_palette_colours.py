#!/usr/bin/env -S uv run

"""Print the palette colours of carta.constants from Blueprint's colour definitions.

Usage: uv run scripts/update_palette_colours.py <carta-frontend>

<carta-frontend> is a carta-frontend checkout with its npm packages installed, or Blueprint's colors.ts or
colors.js itself. The output replaces LIGHT_THEME and DARK_THEME in carta/constants.py. The frontend draws a
palette colour "auto-<name>" with Blueprint's <NAME>2 in the light theme and <NAME>4 in the dark theme, and
black and white with BLACK and WHITE.
"""

import pathlib
import re
import sys

try:
    from carta.constants import PaletteColor
except ImportError:
    sys.exit("Cannot import carta. Run this script from the carta-python repository with uv run.")

BLUEPRINT_COLOURS = (
    "node_modules/@blueprintjs/colors/src/colors.ts",
    "node_modules/@blueprintjs/colors/lib/cjs/colors.js",
)
"""Blueprint's colour definitions, relative to a carta-frontend checkout."""

NAMES = sorted({color.value.removeprefix("auto-").upper() for color in PaletteColor})
"""The upper-case names of the palette colours, as in Blueprint and in LIGHT_THEME and DARK_THEME."""


def blueprint_file(path):
    """The file with Blueprint's colours: *path* itself, or the first of BLUEPRINT_COLOURS in it."""
    path = pathlib.Path(path)
    if path.is_file():
        return path
    for relative in BLUEPRINT_COLOURS:
        if (path / relative).is_file():
            return path / relative
    raise FileNotFoundError(f"{path} has none of {', '.join(BLUEPRINT_COLOURS)}; run npm ci in carta-frontend first.")


def blueprint_colours(path):
    """Blueprint's colours, such as ``{"BLUE2": "#215DB0"}``, from a checkout or a file."""
    text = blueprint_file(path).read_text()
    return dict(re.findall(r'\b([A-Z_]+\d?): "(#[0-9A-Fa-f]{6})"', text))


def themes(colours):
    """The light and dark theme dictionaries of the palette colours.

    Raises
    ------
    KeyError
        If Blueprint has no colour for a palette colour, for example ``legacyColors.ts``, which has no cerulean.
    """
    result = []
    for number in (2, 4):
        theme = {}
        for name in NAMES:
            key = name if name in ("BLACK", "WHITE") else f"{name}{number}"
            if key not in colours:
                raise KeyError(f"Blueprint has no {key} for PaletteColor.{name}.")
            theme[name] = colours[key].lower()
        result.append(theme)
    return tuple(result)


def source(name, theme):
    """A theme dictionary as Python source."""
    return "\n".join([f"{name} = {{", *(f'    "{k}": "{v}",' for k, v in theme.items()), "}"])


def main():
    """Print LIGHT_THEME and DARK_THEME."""
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[2])
    try:
        light, dark = themes(blueprint_colours(sys.argv[1]))
    except (OSError, KeyError) as e:
        sys.exit(e.args[0] if isinstance(e, KeyError) else str(e))
    print(source("LIGHT_THEME", light))
    print()
    print(source("DARK_THEME", dark))


if __name__ == "__main__":
    main()
