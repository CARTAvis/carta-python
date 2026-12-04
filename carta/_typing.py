"""Type aliases for the parameters which accept several kinds of values, used in the type annotations of the API.

The astropy types are only imported by type checkers, because astropy is optional.
"""

from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from astropy.coordinates import SkyCoord
    from astropy.units import Quantity

    from .units import WorldValue

WorldCoordinateValue: TypeAlias = "float | str | WorldValue | Quantity"
"""A coordinate in pixels, a world coordinate string with a unit such as ``"12h30m00s"``, a ``WorldValue``, or an astropy angle."""

PixelOrAngleValue: TypeAlias = "float | str | Quantity"
"""A size in pixels, a string with an angular size unit such as ``"2arcsec"``, or an astropy angle."""

AngleValue: TypeAlias = "str | Quantity"
"""A string with an angular size unit such as ``"2arcsec"``, or an astropy angle."""

PhysicalValue: TypeAlias = "float | str | Quantity"
"""A number in the default unit of the quantity, a string with a unit such as ``"5 km/s"``, or an astropy quantity."""

WorldPointValue: TypeAlias = "tuple[WorldCoordinateValue, WorldCoordinateValue] | SkyCoord"
"""A pair of world coordinates, or an astropy ``SkyCoord``."""
