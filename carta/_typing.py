"""Type aliases for the parameters which accept several kinds of values, used in the type annotations of the API.

The astropy types are only imported by type checkers, because astropy is optional. The aliases are strings at run
time, so they can only be used in modules which start with ``from __future__ import annotations``.
"""

from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from astropy.coordinates import SkyCoord
    from astropy.units import Quantity

    from .units import WorldValue

WorldCoordinateValue: TypeAlias = "str | WorldValue | Quantity"
"""A world coordinate string with a unit such as ``"12h30m00s"``, a ``WorldValue``, or an astropy angle."""

CoordinateValue: TypeAlias = "float | WorldCoordinateValue"
"""A coordinate in pixels, or a world coordinate."""

PixelOrAngleValue: TypeAlias = "float | str | Quantity"
"""A size in pixels, a string with an angular size unit such as ``"2arcsec"``, or an astropy angle."""

AngleValue: TypeAlias = "str | Quantity"
"""A string with an angular size unit such as ``"2arcsec"``, or an astropy angle."""

PhysicalValue: TypeAlias = "float | str | Quantity"
"""A number in the default unit of the quantity, a string with a unit such as ``"5 km/s"``, or an astropy quantity."""

WorldPointValue: TypeAlias = "tuple[WorldCoordinateValue, WorldCoordinateValue] | SkyCoord"
"""A pair of world coordinates, or an astropy ``SkyCoord``."""

CoordinatePointValue: TypeAlias = "tuple[float, float] | WorldPointValue"
"""A pair of coordinates in pixels, a pair of world coordinates, or an astropy ``SkyCoord``. The two values cannot be mixed."""

SizePointValue: TypeAlias = "tuple[float, float] | tuple[AngleValue, AngleValue]"
"""A pair of sizes in pixels, or a pair of angular sizes. The two values cannot be mixed."""
