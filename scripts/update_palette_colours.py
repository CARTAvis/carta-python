#!/usr/bin/env python3

"""Print the palette colours of carta.constants from Blueprint's colour definitions.

Usage: update_palette_colours.py /path/to/carta-frontend/node_modules/@blueprintjs/colors/src/colors.ts

The output replaces LIGHT_THEME and DARK_THEME in carta/constants.py. The frontend draws a palette colour
"auto-<name>" with Blueprint's <NAME>2 in the light theme and <NAME>4 in the dark theme, and black and
white with BLACK and WHITE.
"""

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from carta.constants import PaletteColor  # noqa: E402

NAMES = sorted({color.value.removeprefix("auto-").upper() for color in PaletteColor})


def main():
    """Print the two dictionaries."""
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[2])

    with open(sys.argv[1]) as f:
        colours = dict(re.findall(r'\b([A-Z_]+\d?): "(#[0-9A-Fa-f]{6})"', f.read()))

    def palette(theme, number):
        missing = [name for name in NAMES if (name if name in ("BLACK", "WHITE") else f"{name}{number}") not in colours]
        if missing:
            sys.exit(f"{sys.argv[1]} has no {', '.join(missing)} for {theme}.")
        lines = [f"{theme} = {{"]
        for name in NAMES:
            key = name if name in ("BLACK", "WHITE") else f"{name}{number}"
            lines.append(f'    "{name}": "{colours[key].lower()}",')
        lines.append("}")
        return "\n".join(lines)

    print(palette("LIGHT_THEME", 2))
    print()
    print(palette("DARK_THEME", 4))


if __name__ == "__main__":
    main()
