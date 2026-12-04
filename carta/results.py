"""This module provides the analysis results which CARTA computes, such as the statistics of a region and spectral profiles, as Python data.

The results are returned by methods such as :obj:`carta.image.Image.statistics` and :obj:`carta.image.Image.spectral_profile`; they should not be instantiated directly.

Arrays are numpy arrays when numpy is installed, and lists otherwise. In a numpy array a missing or NaN value is ``nan``; in a list it is ``None``. With the ``astropy`` extra, ``to_astropy()`` returns the values with their units.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .constants import Polarization, Statistic
from .util import CartaBadResponse

if TYPE_CHECKING:
    from astropy.table import QTable
    from astropy.units import Quantity, UnitBase

# The names of the polarizations in the scripting store of the frontend, where they differ from the member names.
_POLARIZATION_NAMES = {
    Polarization.PTOTAL: "Ptotal",
    Polarization.PLINEAR: "Plinear",
    Polarization.PFTOTAL: "PFtotal",
    Polarization.PFLINEAR: "PFlinear",
    Polarization.PANGLE: "Pangle",
}
_POLARIZATIONS_BY_NAME = {_POLARIZATION_NAMES.get(p, p.name): p for p in Polarization}


def _polarization_name(polarization: Polarization) -> str:
    """Return the name of a polarization which the scripting store of the frontend reads."""
    return _POLARIZATION_NAMES.get(polarization, polarization.name)


def _polarization(name: str | None) -> Polarization | None:
    """Return the polarization with a name from the scripting store of the frontend."""
    if name is None:
        return None
    try:
        return _POLARIZATIONS_BY_NAME[name]
    except KeyError as e:
        raise CartaBadResponse(f"The frontend returned an unknown polarization: {name!r}.") from e


def _statistic(name: str) -> Statistic | str:
    """Return a statistic name as a :obj:`carta.constants.Statistic`, or as the name if this version does not know it."""
    try:
        return Statistic(name)
    except ValueError:
        return name


def _array(values: Any, dtype: str = "float") -> Any:
    """Return the values as a numpy array, with ``nan`` for ``None``, or as a list if numpy is not installed."""
    values = list(values)
    try:
        import numpy as np
    except ImportError:
        return values
    if dtype == "int":
        return np.array(values, dtype=int)
    return np.array([np.nan if v is None else v for v in values], dtype=float)


def _astropy_unit(text: str | None) -> UnitBase:
    """Return an astropy unit for a unit string of the frontend, such as ``"Jy/beam"``, ``"pixel(s)"`` or ``"(Jy/beam)^2"``."""
    import astropy.units as u

    if not text:
        return u.dimensionless_unscaled
    if text == "pixel(s)":
        return u.pix
    if text == "%":
        return u.percent
    squared = re.fullmatch(r"\((.*)\)\^2", text)
    if squared:
        return _astropy_unit(squared.group(1)) ** 2
    return u.Unit(text, parse_strict="silent")


def _read(kind: str, read: Any, result: Any) -> Any:
    """Read a result of the frontend, and raise :obj:`carta.util.CartaBadResponse` if it does not have the expected form."""
    try:
        return read(result)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise CartaBadResponse(f"The frontend returned a {kind} which cannot be read: {result!r}.") from e


@dataclass(frozen=True)
class RegionStatistics:
    """The statistics of a region, or of the whole image, in one channel.

    Read a statistic by its :obj:`carta.constants.Statistic`, for example ``stats[Statistic.RMS]`` or ``stats["RMS"]``.

    Attributes
    ----------
    image_id : integer
        The ID of the image.
    region_id : integer or None
        The ID of the region, or ``None`` for the whole image.
    channel : integer
        The channel.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    values : dict
        The value of each statistic, by :obj:`carta.constants.Statistic`. A value is ``None`` when it is NaN or cannot be computed, for example the flux density of an image without a beam.
    units : dict
        The unit of each statistic, as a string, by :obj:`carta.constants.Statistic`. It is an empty string when the image has no unit.
    """

    image_id: int
    region_id: int | None
    channel: int
    polarization: Polarization | None
    values: dict[Statistic | str, float | None]
    units: dict[Statistic | str, str]

    @classmethod
    def _from_frontend(cls, result: Any) -> RegionStatistics:
        def read(result):
            return cls(
                image_id=result["fileId"],
                region_id=None if result["regionId"] == -1 else result["regionId"],
                channel=result["channel"],
                polarization=_polarization(result["stokes"]),
                values={_statistic(name): value for name, value in result["values"].items()},
                units={_statistic(name): unit for name, unit in result["units"].items()},
            )

        return _read("statistics result", read, result)

    def __getitem__(self, statistic: Statistic | str) -> float | None:
        """The value of a statistic."""
        return self.values[_statistic(statistic)]

    def to_dict(self) -> dict[str, Any]:
        """Return the statistics as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with the statistics keyed by their names, such as ``"RMS"``.
        """
        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "channel": self.channel,
            "polarization": None if self.polarization is None else self.polarization.name,
            "values": {str(name): value for name, value in self.values.items()},
            "units": {str(name): unit for name, unit in self.units.items()},
        }

    def to_astropy(self) -> dict[Statistic | str, Quantity]:
        """Return the statistics as astropy quantities.

        Returns
        -------
        dict of :obj:`astropy.units.Quantity`
            The value of each statistic with its unit, by :obj:`carta.constants.Statistic`. A missing value is ``nan``.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        return {
            name: (float("nan") if value is None else value) * _astropy_unit(self.units.get(name))
            for name, value in self.values.items()
        }


@dataclass(frozen=True, eq=False)
class SpectralProfile:
    """The spectral profile of a region: one value of a statistic for each channel.

    Attributes
    ----------
    image_id : integer
        The ID of the image.
    region_id : integer
        The ID of the region.
    statistic : :obj:`carta.constants.Statistic`
        The statistic of the region which each value is.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    channels : array of integers
        The channel of each value.
    x : array of numbers
        The spectral coordinate of each channel, in the spectral coordinate and system which the image shows (see :obj:`carta.image.Image.set_spectral_coordinate`).
    x_unit : string
        The unit of *x*, such as ``"km/s"`` or ``"GHz"``.
    x_type : string or None
        The spectral coordinate of *x*, such as ``"VRAD"``, ``"FREQ"`` or ``"CHANNEL"``.
    x_system : string or None
        The spectral reference system of *x*, such as ``"LSRK"``.
    y : array of numbers
        The values.
    y_unit : string
        The unit of *y*, such as ``"Jy/beam"``.
    """

    image_id: int
    region_id: int
    statistic: Statistic | str
    polarization: Polarization | None
    channels: Any
    x: Any
    x_unit: str
    x_type: str | None
    x_system: str | None
    y: Any
    y_unit: str

    @classmethod
    def _from_frontend(cls, result: Any) -> SpectralProfile:
        def read(result):
            if not (len(result["channels"]) == len(result["x"]) == len(result["y"])):
                raise ValueError("the channels, x and y have different lengths")
            return cls(
                image_id=result["fileId"],
                region_id=result["regionId"],
                statistic=_statistic(result["statistic"]),
                polarization=_polarization(result["stokes"]),
                channels=_array(result["channels"], "int"),
                x=_array(result["x"]),
                x_unit=result["xUnit"],
                x_type=result.get("xType"),
                x_system=result.get("xSystem"),
                y=_array(result["y"]),
                y_unit=result["yUnit"],
            )

        return _read("spectral profile", read, result)

    def __len__(self) -> int:
        """The number of channels."""
        return len(self.channels)

    def to_dict(self) -> dict[str, Any]:
        """Return the profile as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with lists instead of arrays and ``None`` for missing values.
        """

        def plain(values):
            return [None if v != v else v for v in (v.item() if hasattr(v, "item") else v for v in values)]

        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "statistic": str(self.statistic),
            "polarization": None if self.polarization is None else self.polarization.name,
            "channels": [int(c) for c in self.channels],
            "x": plain(self.x),
            "x_unit": self.x_unit,
            "x_type": self.x_type,
            "x_system": self.x_system,
            "y": plain(self.y),
            "y_unit": self.y_unit,
        }

    def to_astropy(self) -> QTable:
        """Return the profile as an astropy table.

        Returns
        -------
        :obj:`astropy.table.QTable`
            A table with the columns ``channel``, ``x`` and ``y``, where *x* and *y* have their units.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        import numpy as np
        from astropy.table import QTable

        def values(array):
            return np.array([np.nan if v is None else v for v in array], dtype=float)

        return QTable(
            {
                "channel": np.array(list(self.channels), dtype=int),
                "x": values(self.x) * _astropy_unit(self.x_unit),
                "y": values(self.y) * _astropy_unit(self.y_unit),
            }
        )
