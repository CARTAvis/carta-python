"""This module provides the analysis results which CARTA computes, such as the statistics of a region and spectral profiles, as Python data.

The results are returned by methods such as :obj:`carta.image.Image.statistics`, :obj:`carta.image.Image.spectral_profile`, :obj:`carta.image.Image.spatial_profile` and :obj:`carta.image.Image.histogram`; they should not be instantiated directly.

Arrays are numpy arrays when numpy is installed, and lists otherwise. In a numpy array a missing or NaN value is ``nan``; in a list it is ``None``. With the ``astropy`` extra, ``to_astropy()`` returns the values with their units.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from .constants import Polarization, Statistic
from .util import CartaBadResponse, CartaValidationFailed

if TYPE_CHECKING:
    from astropy.table import QTable
    from astropy.units import Quantity, UnitBase

    from .profiles import Line, ProfileFit
    from .session import Session
    from .widgets import Widget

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


def _plain_values(values: Any) -> list[Any]:
    """The values as a list, with ``None`` for a missing or NaN value."""
    return [None if v != v else v for v in (v.item() if hasattr(v, "item") else v for v in values)]


# Unit names which FITS headers often write in upper case. Other names are not matched without case, because a prefix such as "m" or "M" depends on it.
_UPPER_CASE_UNITS = {"jy": "Jy", "beam": "beam", "pixel": "pix", "pixels": "pix"}


def _unit_factors(text: str) -> list[str]:
    """Split a unit string at the ``.``, ``*`` or spaces which multiply its factors, outside brackets.

    CASA and FITS headers write ``"Jy/beam.km/s"`` for (Jy/beam) (km/s), which astropy reads as Jy / (beam km s), so each factor is read on its own. A space before a bracket does not multiply, so that a label such as ``"K (Tb)"`` stays one unknown unit.
    """
    text = re.sub(r"\s*([.*])\s*", r"\1", text.strip())
    factors = []
    depth = 0
    start = 0
    for i, char in enumerate(text):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif (
            depth == 0
            and char in ". *"
            and 0 < i < len(text) - 1
            and re.match(r"[A-Za-z0-9)]", text[i - 1])
            and re.match(r"[A-Za-z]" if char == " " else r"[A-Za-z(]", text[i + 1])
        ):
            factors.append(text[start:i])
            start = i + 1
    factors.append(text[start:])
    return factors


def _astropy_unit(text: str | None) -> UnitBase | None:
    """Return an astropy unit for a unit string of the frontend, such as ``"Jy/beam"``, ``"pixel(s)"``, ``"(Jy/beam)^2"`` or ``"Jy/beam.km/s"``, or ``None`` if astropy does not know the unit."""
    import warnings

    import astropy.units as u

    if text is not None and not isinstance(text, str):
        return None
    if not text:
        return u.dimensionless_unscaled
    if text == "pixel(s)":
        return u.pix
    if text == "%":
        return u.percent
    # Split into factors first, so that each factor of a product such as "(Jy/beam)^2.(km/s)^2" is read on its own.
    factors = _unit_factors(text)
    if len(factors) > 1:
        units = [_astropy_unit(factor) for factor in factors]
        if any(unit is None for unit in units):
            return None
        result = u.dimensionless_unscaled
        for unit in units:
            result = result * unit
        return result
    squared = re.fullmatch(r"\((.*)\)\^2", text)
    if squared:
        unit = _astropy_unit(squared.group(1))
        return None if unit is None else unit**2
    upper_case = re.sub(r"[A-Za-z]+", lambda m: _UPPER_CASE_UNITS.get(m.group().lower(), m.group()), text)
    for candidate in (text, upper_case):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", u.UnitsWarning)
                return u.Unit(candidate)
        except ValueError:
            continue
    return None


def _quantity_column(values: Any, unit_text: str) -> Any:
    """Return the values as a quantity with their unit, or as a column with the unit in its description if astropy does not know the unit."""
    import numpy as np
    from astropy.table import Column

    values = np.array([np.nan if v is None else v for v in values], dtype=float)
    unit = _astropy_unit(unit_text)
    if unit is None:
        return Column(values, description=unit_text)
    return values * unit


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
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    """

    image_id: int
    region_id: int | None
    channel: int
    polarization: Polarization | None
    values: dict[Statistic | str, float | None]
    units: dict[Statistic | str, str]
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)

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
                axis_indices=dict(result.get("axisIndices") or {}),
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
            "axis_indices": self.axis_indices,
        }

    def to_astropy(self) -> dict[Statistic | str, Quantity | float]:
        """Return the statistics as astropy quantities.

        Returns
        -------
        dict of :obj:`astropy.units.Quantity`
            The value of each statistic with its unit, by :obj:`carta.constants.Statistic`. A missing value is ``nan``. A value whose unit astropy does not know, such as ``"counts"``, is a plain number; its unit is in :obj:`carta.results.RegionStatistics.units`.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        quantities: dict[Statistic | str, Quantity | float] = {}
        for name, value in self.values.items():
            number = float("nan") if value is None else value
            unit = _astropy_unit(self.units.get(name))
            quantities[name] = number if unit is None else number * unit
        return quantities


@dataclass(frozen=True, eq=False)
class SpectralProfile:
    """The spectral profile of a region, or of the whole image: one value of a statistic for each channel.

    Attributes
    ----------
    image_id : integer
        The ID of the image.
    region_id : integer or None
        The ID of the region, or ``None`` for the whole image.
    statistic : :obj:`carta.constants.Statistic`
        The statistic of the region which each value is.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    channels : array of integers or None
        The channel of each value, or ``None`` for a profile which :obj:`carta.results.SpectralProfile.smooth` decimated or binned.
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
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    """

    image_id: int
    region_id: int | None
    statistic: Statistic | str
    polarization: Polarization | None
    channels: Any
    x: Any
    x_unit: str
    x_type: str | None
    x_system: str | None
    y: Any
    y_unit: str
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)
    _session: Session | None = field(default=None, repr=False, compare=False)

    @classmethod
    def _from_frontend(cls, result: Any, session: Session | None = None) -> SpectralProfile:
        def read(result):
            if not (len(result["channels"]) == len(result["x"]) == len(result["y"])):
                raise ValueError("the channels, x and y have different lengths")
            return cls(
                image_id=result["fileId"],
                region_id=None if result["regionId"] == -1 else result["regionId"],
                statistic=_statistic(result["statistic"]),
                polarization=_polarization(result["stokes"]),
                channels=_array(result["channels"], "int"),
                x=_array(result["x"]),
                x_unit=result["xUnit"],
                x_type=result.get("xType"),
                x_system=result.get("xSystem"),
                y=_array(result["y"]),
                y_unit=result["yUnit"],
                axis_indices=dict(result.get("axisIndices") or {}),
                _session=session,
            )

        return _read("spectral profile", read, result)

    def __len__(self) -> int:
        """The number of values."""
        return len(self.x)

    def _session_or_fail(self) -> Session:
        if self._session is None:
            raise CartaValidationFailed(
                "This profile has no session. Use Session.smooth_profile or Session.fit_profile with its x and y."
            )
        return self._session

    def smooth(
        self, method: str, *, width: int | None = None, sigma: float | None = None, order: int | None = None
    ) -> SpectralProfile:
        """Smooth the profile, as the smoothing of the spectral profiler does.

        This is :obj:`carta.session.Session.smooth_profile` with the x and y of this profile; channels without a spectral value are left out. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.results.SpectralProfile`
            A new profile with the smoothed values. After decimation or binning it has fewer values, and its *channels* are ``None``.
        """
        kept = [i for i, x in enumerate(_plain_values(self.x)) if x is not None]
        xs, ys = list(self.x), list(self.y)
        x, y = self._session_or_fail().smooth_profile(
            [xs[i] for i in kept], [ys[i] for i in kept], method, width=width, sigma=sigma, order=order
        )
        channels = None
        if self.channels is not None and len(x) == len(kept):
            channels = _array([int(self.channels[i]) for i in kept], "int")
        return replace(self, x=x, y=y, channels=channels)

    def fit(
        self,
        components: Sequence[Line] | None = None,
        *,
        function: str = "gaussian",
        continuum: str | None = None,
        y_intercept: float | None = None,
        slope: float | None = None,
        fixed_continuum: Collection[str] = (),
        detect_continuum: bool = False,
        x_range: tuple[float, float] | None = None,
    ) -> ProfileFit:
        """Fit Gaussian or Lorentzian components, and a continuum, to the profile, as the fitting of the spectral profiler does.

        This is :obj:`carta.session.Session.fit_profile` with the x, y and units of this profile; channels without a spectral value are left out. See it for the parameters and the exceptions.

        Returns
        -------
        :obj:`carta.profiles.ProfileFit`
            The fitted components, the continuum, the model, the residual and the log, in the units of the profile.
        """
        pairs = [(x, y) for x, y in zip(_plain_values(self.x), _plain_values(self.y)) if x is not None]
        return self._session_or_fail().fit_profile(
            [x for x, _ in pairs],
            [y for _, y in pairs],
            components,
            function=function,
            continuum=continuum,
            y_intercept=y_intercept,
            slope=slope,
            fixed_continuum=fixed_continuum,
            detect_continuum=detect_continuum,
            x_range=x_range,
            x_unit=self.x_unit,
            y_unit=self.y_unit,
        )

    def show(self, fit: ProfileFit | None = None, *, floating: bool = False) -> Widget:
        """Show the user this profile in a new spectral profiler, and a fit of it.

        The widget draws the components, the continuum and the residual of the fit over the profile, and lists the results, as if the user had made the fit there. The user can change the fit in the settings of the widget. A profile which was smoothed in Python is shown as it was before, and the residual is the one of that profile.

        The widget shows the profile of the region as it is now, so show it before the region, the spectral coordinate or the unit of the image changes.

        Parameters
        ----------
        fit : :obj:`carta.profiles.ProfileFit`, optional
            The fit, which :obj:`carta.results.SpectralProfile.fit` returned for this profile.
        floating : bool
            Whether to open the widget where the menu of the GUI opens it, above the layout, where it can cover the image. By default it is beside the image: a tab of the largest panel which has no image, or above the other panels if that panel is too small for it.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget.

        Raises
        ------
        CartaValidationFailed
            For a profile of the whole image, which the spectral profiler does not show, for a statistic which the user has not turned on in the preferences, if the image now shows another spectral coordinate or unit, or if the fit is not one of this profile.
        CartaActionFailed
            If the image is not open any more.
        """
        from .widgets import Widget

        session = self._session_or_fail()
        if self.region_id is None:
            raise CartaValidationFailed(
                "The spectral profiler shows no profile of a whole image. Get the profile of a region, such as a rectangle around the image."
            )
        settings: dict[str, Any] = {
            "statistic": str(self.statistic),
            "stokes": None if self.polarization is None else _polarization_name(self.polarization),
            "xUnit": self.x_unit,
            "xType": self.x_type,
            "xSystem": self.x_system,
            "yUnit": self.y_unit,
            "isFloating": bool(floating),
        }
        if fit is not None:
            if (fit.units["center"], fit.units["amplitude"]) != (self.x_unit, self.y_unit):
                raise CartaValidationFailed("The fit has other units than the profile, so it is not a fit of it.")
            settings["fit"] = fit._to_frontend()
            xs = [x for x in _plain_values(self.x) if x is not None]
            fitted = [float(x) for x in fit.x]
            if len(xs) > len(fitted) > 1:
                # The fit used a part of the profile. The widget fits what it shows.
                margin = (max(fitted) - min(fitted)) / (len(fitted) - 1) / 2
                settings["range"] = [min(fitted) - margin, max(fitted) + margin]
        raw = session.call_action(
            "scripting.showSpectralProfile", self.image_id, self.region_id, settings, response_expected=True
        )
        return Widget._from_frontend(session, raw)

    def to_dict(self) -> dict[str, Any]:
        """Return the profile as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with lists instead of arrays and ``None`` for missing values.
        """

        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "statistic": str(self.statistic),
            "polarization": None if self.polarization is None else self.polarization.name,
            "channels": None if self.channels is None else [int(c) for c in self.channels],
            "x": _plain_values(self.x),
            "x_unit": self.x_unit,
            "x_type": self.x_type,
            "x_system": self.x_system,
            "y": _plain_values(self.y),
            "y_unit": self.y_unit,
            "axis_indices": self.axis_indices,
        }

    def to_astropy(self) -> QTable:
        """Return the profile as an astropy table.

        Returns
        -------
        :obj:`astropy.table.QTable`
            A table with the columns ``channel``, ``x`` and ``y``, where *x* and *y* have their units. A decimated or binned profile has no ``channel`` column. A column whose unit astropy does not know holds plain numbers, and its unit is in the description of the column.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        import numpy as np
        from astropy.table import QTable

        columns = {} if self.channels is None else {"channel": np.array(list(self.channels), dtype=int)}
        columns["x"] = _quantity_column(self.x, self.x_unit)
        columns["y"] = _quantity_column(self.y, self.y_unit)
        return QTable(columns)


@dataclass(frozen=True, eq=False)
class SpatialProfile:
    """The values along a line or polyline region, in one channel.

    Attributes
    ----------
    image_id : integer
        The ID of the image.
    region_id : integer
        The ID of the region.
    channel : integer
        The channel.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    x : array of numbers
        The position of each value along the region: for a line, the offset from its center, which is negative on the side of the end point; for a polyline, the distance from its first point.
    x_unit : string
        The unit of *x*, such as ``"arcsec"``.
    x_type : string
        ``"Offset"`` for a line, or ``"Distance"`` for a polyline.
    y : array of numbers
        The values, in the order of *x*: from the end point of a line to its start point, but from the first point of a polyline to its last.
    y_unit : string
        The unit of *y*, such as ``"Jy/beam"``.
    width : integer
        The width of the line, in pixels, over which the values are averaged.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    """

    image_id: int
    region_id: int
    channel: int
    polarization: Polarization | None
    x: Any
    x_unit: str
    x_type: str
    y: Any
    y_unit: str
    width: int
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)

    @classmethod
    def _from_frontend(cls, result: Any) -> SpatialProfile:
        def read(result):
            if len(result["x"]) != len(result["y"]):
                raise ValueError("x and y have different lengths")
            return cls(
                image_id=result["fileId"],
                region_id=result["regionId"],
                channel=result["channel"],
                polarization=_polarization(result["stokes"]),
                x=_array(result["x"]),
                x_unit=result["xUnit"],
                x_type=result["xType"],
                y=_array(result["y"]),
                y_unit=result["yUnit"],
                width=result["width"],
                axis_indices=dict(result.get("axisIndices") or {}),
            )

        return _read("spatial profile", read, result)

    def __len__(self) -> int:
        """The number of values."""
        return len(self.y)

    def to_dict(self) -> dict[str, Any]:
        """Return the profile as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with lists instead of arrays and ``None`` for missing values.
        """
        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "channel": self.channel,
            "polarization": None if self.polarization is None else self.polarization.name,
            "x": _plain_values(self.x),
            "x_unit": self.x_unit,
            "x_type": self.x_type,
            "y": _plain_values(self.y),
            "y_unit": self.y_unit,
            "width": self.width,
            "axis_indices": self.axis_indices,
        }

    def to_astropy(self) -> QTable:
        """Return the profile as an astropy table.

        Returns
        -------
        :obj:`astropy.table.QTable`
            A table with the columns ``x`` and ``y``, with their units. A column whose unit astropy does not know holds plain numbers, and its unit is in the description of the column.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        from astropy.table import QTable

        return QTable({"x": _quantity_column(self.x, self.x_unit), "y": _quantity_column(self.y, self.y_unit)})


@dataclass(frozen=True, eq=False)
class Histogram:
    """The histogram of the pixel values of a region, or of the whole image, in one channel.

    NaN pixels are not counted. If the region has no pixels which are not NaN, or all its pixels have the same value and no range is given, the backend returns one bin whose width and center are 0, so all the bin edges are 0.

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
    counts : array of integers
        The number of pixels in each bin.
    bin_width : float
        The width of each bin.
    first_bin_center : float
        The center of the first bin.
    mean : float or None
        The mean of the pixel values, or ``None`` if it cannot be computed.
    std_dev : float or None
        The standard deviation of the pixel values, or ``None`` if it cannot be computed.
    unit : string
        The unit of the pixel values, such as ``"Jy/beam"``.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    """

    image_id: int
    region_id: int | None
    channel: int
    polarization: Polarization | None
    counts: Any
    bin_width: float
    first_bin_center: float
    mean: float | None
    std_dev: float | None
    unit: str
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)

    @classmethod
    def _from_frontend(cls, result: Any) -> Histogram:
        def read(result):
            return cls(
                image_id=result["fileId"],
                region_id=None if result["regionId"] == -1 else result["regionId"],
                channel=result["channel"],
                polarization=_polarization(result["stokes"]),
                counts=_array(result["bins"], "int"),
                bin_width=float(result["binWidth"]),
                first_bin_center=float(result["firstBinCenter"]),
                mean=result["mean"],
                std_dev=result["stdDev"],
                unit=result["unit"],
                axis_indices=dict(result.get("axisIndices") or {}),
            )

        return _read("histogram", read, result)

    def __len__(self) -> int:
        """The number of bins."""
        return len(self.counts)

    @property
    def bin_centers(self) -> Any:
        """The center of each bin, as an array of numbers."""
        return _array(self.first_bin_center + i * self.bin_width for i in range(len(self)))

    @property
    def bin_edges(self) -> Any:
        """The edges of the bins, as an array of numbers with one more value than the bins, as :obj:`numpy.histogram` returns them."""
        start = self.first_bin_center - self.bin_width / 2
        return _array(start + i * self.bin_width for i in range(len(self) + 1))

    def to_dict(self) -> dict[str, Any]:
        """Return the histogram as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with lists instead of arrays.
        """
        return {
            "image_id": self.image_id,
            "region_id": self.region_id,
            "channel": self.channel,
            "polarization": None if self.polarization is None else self.polarization.name,
            "counts": [int(c) for c in self.counts],
            "bin_width": self.bin_width,
            "first_bin_center": self.first_bin_center,
            "mean": self.mean,
            "std_dev": self.std_dev,
            "unit": self.unit,
            "axis_indices": self.axis_indices,
        }


@dataclass(frozen=True)
class PixelValue:
    """The value of one pixel.

    Attributes
    ----------
    image_id : integer
        The ID of the image.
    x : integer
        The x coordinate of the pixel.
    y : integer
        The y coordinate of the pixel.
    channel : integer
        The channel.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization, or ``None`` if the image has no polarization axis.
    value : float or None
        The value, or ``None`` if the pixel is NaN.
    unit : string
        The unit of the value, such as ``"Jy/beam"``.
    axis_indices : dict
        The index on each axis with more than one pixel which the image does not use, such as ``{"time": 3}``, by the name of the axis. It is empty for an image without such axes.
    """

    image_id: int
    x: int
    y: int
    channel: int
    polarization: Polarization | None
    value: float | None
    unit: str
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)

    def to_dict(self) -> dict[str, Any]:
        """Return the pixel value as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes.
        """
        return {
            "image_id": self.image_id,
            "x": self.x,
            "y": self.y,
            "channel": self.channel,
            "polarization": None if self.polarization is None else self.polarization.name,
            "value": self.value,
            "unit": self.unit,
            "axis_indices": self.axis_indices,
        }
