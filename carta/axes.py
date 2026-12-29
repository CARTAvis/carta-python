"""This module provides the axes of an image file, for images with more axes than CARTA shows at once, such as a cube with a time axis.

The axes are returned by :obj:`carta.image.Image.axes` and :obj:`carta.session.Session.file_axes`; they should not be instantiated directly.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from .units import _is_number, is_quantity
from .util import CartaBadResponse, CartaValidationFailed

if TYPE_CHECKING:
    from .image import Image
    from ._typing import PhysicalValue


class TimeSeriesStep(NamedTuple):
    """A time of the time series of a session. See :obj:`carta.session.Session.time_series_steps`."""

    image: Image
    """The image."""
    index: int | None
    """The index on the time axis of the image, from 0, or ``None`` for an image without a time axis."""
    time: datetime
    """The time, in UTC."""


ROLES = ("x", "y", "channel", "polarization")
"""What an axis can be used for."""

_MJD_ZERO = datetime(1858, 11, 17, tzinfo=timezone.utc)

_SECONDS = {
    "s": 1.0,
    "min": 60.0,
    "h": 3600.0,
    "d": 86400.0,
    "a": 365.25 * 86400,
    "yr": 365.25 * 86400,
    "cy": 36525.0 * 86400,
}

# Units which can be converted without astropy, with their factors to the first one of the group
_UNIT_GROUPS = (
    _SECONDS,
    {"Hz": 1.0, "kHz": 1e3, "MHz": 1e6, "GHz": 1e9, "THz": 1e12},
    {"m/s": 1.0, "km/s": 1e3},
    {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "um": 1e-6, "nm": 1e-9},
    {"eV": 1.0, "keV": 1e3, "MeV": 1e6, "GeV": 1e9, "TeV": 1e12},
)


class ImageAxis(NamedTuple):
    """An axis of an image file."""

    name: str
    """The name, such as ``"ra"``, ``"frequency"`` or ``"time"``. It can be used wherever an axis is asked for."""
    file_name: str
    """The name in the file, such as ``"RA---TAN"``."""
    length: int
    """The number of pixels."""
    unit: str | None
    """The unit of the values, or ``None`` if the file gives none."""
    role: Literal["x", "y", "channel", "polarization"] | None
    """What the axis is used for, or ``None`` if the image shows only one place on it."""
    index: int | None
    """The index of the pixel which is shown, from 0, or ``None`` for the two shown axes. For the channel axis it is the channel."""


def _axes(axes: Any) -> tuple[ImageAxis, ...]:
    """Read the axes which the frontend returns."""
    try:
        return tuple(
            ImageAxis(a["name"], a["fileName"], a["length"], a["unit"], a["role"], a["index"])  #
            for a in axes
        )
    except (KeyError, TypeError) as e:
        raise CartaBadResponse(f"The frontend returned axes which cannot be read: {axes!r}.") from e


def _integer(value: Any) -> int | None:
    """The value as an index from 0, or ``None`` if it is not one."""
    if _is_number(value) and value >= 0 and value == math.floor(value):
        return int(value)
    return None


def _axis_roles(axes: Mapping[str, str | None]) -> dict[str, str | None]:
    """Check which axes are used for what."""
    for role, name in axes.items():
        if role not in ROLES:
            raise CartaValidationFailed(f"An axis can be used as {', '.join(map(repr, ROLES))}, but not as {role!r}.")
        if name is None and role in ("x", "y"):
            raise CartaValidationFailed(f"The image needs an axis for {role!r}.")
        if name is not None and not isinstance(name, str):
            raise CartaValidationFailed(f"The axis for {role!r} must be the name of an axis, not {name!r}.")
    return dict(axes)


def _axis_indices(indices: Mapping[str, int]) -> dict[str, int]:
    """Check the index on each axis."""
    checked = {}
    for name, index in indices.items():
        number = _integer(index)
        if not isinstance(name, str) or number is None:
            raise CartaValidationFailed(f"Give an index from 0 by the name of the axis, not {name!r}: {index!r}.")
        checked[name] = number
    return checked


def _axis_ranges(ranges: Mapping[str, Any]) -> dict[str, list[int] | str]:
    """Convert the places to save of each axis to the ``[first, last, step]`` which the frontend reads."""
    return {name: _axis_range(name, value) for name, value in ranges.items()}


def _axis_range(name: str, value: Any) -> list[int] | str:
    if isinstance(value, str) and value == "current":
        return "current"
    if isinstance(value, range):
        if value and value.step > 0 and value[0] >= 0:
            return [value[0], value[-1], value.step]
    elif (index := _integer(value)) is not None:
        return [index, index, 1]
    elif isinstance(value, Sequence) and not isinstance(value, str) and len(value) == 2:
        first, last = _integer(value[0]), _integer(value[1])
        if first is not None and last is not None and first <= last:
            return [first, last, 1]
    raise CartaValidationFailed(
        f"The range of the axis {name!r} must be a range of indices from 0, such as range(0, 5), a pair (first, last), one index, or 'current', not {value!r}."
    )


def _value_in(value: PhysicalValue, unit: str | None) -> float:
    """Convert a number, a string with a unit or an astropy quantity to the unit of an axis."""
    if is_quantity(value):
        try:
            number = float(value.to_value(unit or ""))  # type: ignore[union-attr]
        except Exception as e:
            raise CartaValidationFailed(
                f"{value} cannot be converted to the unit of the axis, {unit or 'none'}."
            ) from e
    elif isinstance(value, str):
        match = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(\S.*?)\s*", value)
        if not match:
            raise CartaValidationFailed(f"{value!r} is not a number with a unit.")
        number = float(match[1]) * _factor(match[2], unit)
    elif _is_number(value):
        number = float(value)  # type: ignore[arg-type]
    else:
        raise CartaValidationFailed(f"{value!r} is not a number, a string with a unit or an astropy quantity.")
    if not math.isfinite(number):
        raise CartaValidationFailed(f"The value must be finite, not {value!r}.")
    return number


def _factor(given: str, unit: str | None) -> float:
    if given == unit:
        return 1.0
    for group in _UNIT_GROUPS:
        if given in group and unit in group:
            return group[given] / group[unit]
    try:
        import astropy.units as u

        return u.Unit(given).to(u.Unit(unit or ""))
    except (ImportError, ValueError, TypeError) as e:
        raise CartaValidationFailed(f"{given} cannot be converted to the unit of the axis, {unit or 'none'}.") from e


def _time_of_mjd(mjd: float) -> datetime:
    """The time of a modified Julian date in UTC."""
    return _MJD_ZERO + timedelta(days=mjd)


def _utc(time: datetime | str) -> datetime:
    """A time in UTC. A time without a time zone is in UTC already."""
    if isinstance(time, str):
        try:
            time = datetime.fromisoformat(time)
        except ValueError as e:
            raise CartaValidationFailed(f"{time!r} is not a time such as '2026-11-09T11:58'.") from e
    return time.replace(tzinfo=timezone.utc) if time.tzinfo is None else time.astimezone(timezone.utc)


class _AxisValues(NamedTuple):
    """The values of an axis as the frontend returns them."""

    name: str
    unit: str | None
    values: tuple[float | None, ...]
    zero_mjd: float | None

    @classmethod
    def read(cls, name: str, state: Any) -> _AxisValues:
        try:
            return cls(name, state["unit"], tuple(state["values"]), state["zeroMjd"])
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned values of an axis which cannot be read: {state!r}.") from e

    def _begin(self) -> tuple[datetime, float]:
        """The time at the value 0, and the length of the unit in seconds."""
        seconds = _SECONDS.get(self.unit or "")
        if self.zero_mjd is None or seconds is None:
            raise CartaValidationFailed(
                f"The file does not say when the times of the axis {self.name!r} begin. Image.axis_values gives its values."
            )
        return _time_of_mjd(self.zero_mjd), seconds

    def times(self) -> tuple[datetime | None, ...]:
        begin, seconds = self._begin()
        return tuple(None if v is None else begin + timedelta(seconds=v * seconds) for v in self.values)

    def nearest_to_time(self, time: datetime | str) -> int:
        begin, seconds = self._begin()
        moment = _utc(time)
        return self._nearest((moment - begin).total_seconds() / seconds, moment.isoformat(), self.times())

    def nearest_to_value(self, value: PhysicalValue) -> int:
        number = _value_in(value, self.unit)
        unit = f" {self.unit}" if self.unit else ""
        return self._nearest(number, f"{number:g}{unit}", self.values)

    def _nearest(self, number: float, text: str, shown: Sequence[Any]) -> int:
        """The index of the nearest value. A value more than half a pixel outside of the axis is refused."""
        known = [(i, v) for i, v in enumerate(self.values) if v is not None and math.isfinite(v)]
        if not known:
            raise CartaValidationFailed(f"The file gives no values for the axis {self.name!r}.")
        ordered = sorted(known, key=lambda item: item[1])
        (low, low_value), (high, high_value) = ordered[0], ordered[-1]
        rounding = 4 * math.ulp(max(abs(low_value), abs(high_value)))
        half_low = (ordered[1][1] - low_value) / 2 if len(ordered) > 1 else 0
        half_high = (high_value - ordered[-2][1]) / 2 if len(ordered) > 1 else 0
        if not low_value - half_low - rounding <= number <= high_value + half_high + rounding:
            first, last = (v.isoformat() if isinstance(v, datetime) else f"{v:g}" for v in (shown[low], shown[high]))
            raise CartaValidationFailed(
                f"{text} is outside of the axis {self.name!r}, which goes from {first} to {last}."
            )
        return min(known, key=lambda item: abs(item[1] - number))[0]
