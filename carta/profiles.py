"""This module provides the smoothing and the fitting of profiles, with the code of the spectral profiler of CARTA.

:obj:`carta.session.Session.smooth_profile` and :obj:`carta.session.Session.fit_profile` work on any profile, and :obj:`carta.results.SpectralProfile.smooth` and :obj:`carta.results.SpectralProfile.fit` on a spectral profile. The frontend computes them with the same code as the GUI, so the results are the same as in the spectral profiler; no widget is opened or changed.

:obj:`carta.profiles.Line` gives the initial values of a fit. The result classes should not be instantiated directly.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .results import _array, _plain_values, _read
from .units import _is_finite, _is_number
from .util import CartaValidationFailed

if TYPE_CHECKING:
    from .session import Session

SMOOTHING_METHODS = ("boxcar", "gaussian", "hanning", "decimation", "binning", "savitzky_golay")
"""The smoothing methods, as the spectral profiler offers them."""

FIT_FUNCTIONS = ("gaussian", "lorentzian")
"""The functions which a profile fit can use."""

CONTINUA = ("constant", "linear")
"""The continua which a profile fit can include."""

# The setting of the width of each method, and its name in the frontend.
_WIDTHS = {
    "boxcar": "boxcarSize",
    "hanning": "hanningSize",
    "decimation": "decimationWidth",
    "binning": "binWidth",
    "savitzky_golay": "savitzkyGolaySize",
}
_FIXED = {"center": "fixedCenter", "amplitude": "fixedAmplitude", "fwhm": "fixedFwhm"}


def _number(value: Any) -> bool:
    """Whether the value is a finite number, including a numpy scalar, but not a bool."""
    return _is_number(value) and _is_finite(value)


def _plain(value: Any) -> float:
    """A number as a plain Python float, which can be sent as JSON."""
    return float(value)


def _profile_data(x: Any, y: Any) -> dict[str, list[Any]]:
    """A profile as the scripting store of the frontend reads it: x as numbers, and y with ``None`` for NaN."""
    try:
        x = _plain_values(x)
        y = _plain_values(y)
    except (TypeError, ValueError):
        raise CartaValidationFailed("x and y must be one-dimensional lists or arrays of numbers.") from None
    if len(x) != len(y):
        raise CartaValidationFailed(f"x and y must have the same length, not {len(x)} and {len(y)}.")
    if not all(_number(v) for v in x):
        raise CartaValidationFailed(
            "Every x value must be a finite number; leave out the channels without a spectral value."
        )
    if not all(v is None or _number(v) for v in y):
        raise CartaValidationFailed("Every y value must be a number, or NaN or None for a missing value.")
    return {"x": [float(v) for v in x], "y": [None if v is None else float(v) for v in y]}


def _smoothing_settings(method: str, width: int | None, sigma: float | None, order: int | None) -> dict[str, Any]:
    if width is not None and method not in _WIDTHS:
        raise CartaValidationFailed(f"The {method} method has no width; use sigma.")
    if sigma is not None and method != "gaussian":
        raise CartaValidationFailed("Only the gaussian method has a sigma.")
    if order is not None and method != "savitzky_golay":
        raise CartaValidationFailed("Only the savitzky_golay method has an order.")
    settings: dict[str, Any] = {"method": "savitzkyGolay" if method == "savitzky_golay" else method}
    if width is not None:
        settings[_WIDTHS[method]] = int(width)
    if sigma is not None:
        settings["gaussianSigma"] = _plain(sigma)
    if order is not None:
        settings["savitzkyGolayOrder"] = int(order)
    return settings


def _smooth(
    session: Session, x: Any, y: Any, method: str, width: int | None, sigma: float | None, order: int | None
) -> tuple[Any, Any]:
    """Smooth a profile in the frontend, and return the new x and y as arrays."""
    settings = _smoothing_settings(method, width, sigma, order)
    result = session.call_action("scripting.smoothProfile", _profile_data(x, y), settings, response_expected=True)
    return _read("smoothed profile", lambda result: (_array(result["x"]), _array(result["y"])), result)


@dataclass(frozen=True)
class Line:
    """The initial values of one component of a profile fit.

    Parameters
    ----------
    center : number
        The center, in the unit of x.
    amplitude : number
        The amplitude, in the unit of y. It cannot be 0.
    fwhm : number
        The FWHM, in the unit of x. It cannot be 0.
    fixed : collection of strings
        The parameters which keep their initial values: ``"center"``, ``"amplitude"`` and ``"fwhm"``. By default every parameter is fitted. They are stored as a sorted tuple, so lines with the same values are equal whatever collection is given.
    """

    center: float
    amplitude: float
    fwhm: float
    fixed: Collection[str] = field(default=())

    def __post_init__(self):
        """Store the fixed parameters as a sorted tuple, so that equal lines compare equal and can be hashed."""
        fixed = self.fixed
        if isinstance(fixed, Collection) and not isinstance(fixed, str) and all(isinstance(n, str) for n in fixed):
            object.__setattr__(self, "fixed", tuple(sorted(set(fixed))))

    def _settings(self, index: int) -> dict[str, Any]:
        problems = []
        if not _number(self.center):
            problems.append("the center must be a number")
        if not _number(self.amplitude) or self.amplitude == 0:
            problems.append("the amplitude must be a nonzero number")
        if not _number(self.fwhm) or self.fwhm == 0:
            problems.append("the FWHM must be a nonzero number")
        if isinstance(self.fixed, str) or not isinstance(self.fixed, Collection):
            problems.append("the fixed parameters must be a collection of names, such as {'center'}")
        else:
            problems += [
                f"{name!r} is not a parameter: use 'center', 'amplitude' or 'fwhm'"
                for name in self.fixed
                if not (isinstance(name, str) and name in _FIXED)
            ]
        if problems:
            raise CartaValidationFailed(f"Line {index} is not valid: {'; '.join(problems)}.")
        settings: dict[str, Any] = {
            "center": _plain(self.center),
            "amplitude": _plain(self.amplitude),
            "fwhm": _plain(self.fwhm),
        }
        settings.update({key: name in self.fixed for name, key in _FIXED.items()})
        return settings


@dataclass(frozen=True)
class FittedLine:
    """One fitted component of a profile. A value which the fit cannot compute is ``None``, and so is the error of a fixed value.

    Attributes
    ----------
    center : float or None
        The center, in the unit of x.
    center_error : float or None
        The error of the center.
    amplitude : float or None
        The amplitude, in the unit of y.
    amplitude_error : float or None
        The error of the amplitude.
    fwhm : float or None
        The FWHM, in the unit of x.
    fwhm_error : float or None
        The error of the FWHM.
    integral : float or None
        The integral, in the unit of y times the unit of x, such as Jy km/s.
    integral_error : float or None
        The error of the integral.
    """

    center: float | None
    center_error: float | None
    amplitude: float | None
    amplitude_error: float | None
    fwhm: float | None
    fwhm_error: float | None
    integral: float | None
    integral_error: float | None

    def to_dict(self) -> dict[str, Any]:
        """Return the component as a dictionary of plain values."""
        return dict(self.__dict__)


@dataclass(frozen=True, eq=False)
class ProfileFit:
    """The result of fitting a profile, as the spectral profiler shows it.

    It is a sequence of the fitted components: ``len(fit)``, ``fit[0]`` and ``for line in fit`` work.

    Attributes
    ----------
    function : string
        ``"gaussian"`` or ``"lorentzian"``.
    components : list of :obj:`carta.profiles.FittedLine`
        The fitted components.
    continuum : string or None
        ``"constant"``, ``"linear"`` or ``None`` if the fit has no continuum.
    y_intercept : float or None
        The continuum at x = 0, in the unit of y, or ``None`` if the fit has no continuum.
    y_intercept_error : float or None
        The error of *y_intercept*, or ``None`` if the fit has no continuum.
    slope : float or None
        The slope of the continuum, in the unit of y per unit of x, or ``None`` if the fit has no continuum. It is 0 for a constant continuum.
    slope_error : float or None
        The error of *slope*, or ``None`` if the fit has no continuum.
    units : dict
        The units of ``"center"``, ``"amplitude"``, ``"fwhm"``, ``"integral"``, ``"y_intercept"`` and ``"slope"``. They are empty if the units of the profile are not known.
    detected_components : integer or None
        The number of components which the automatic detection found, or ``None`` if initial values were given.
    initial_components : list of :obj:`carta.profiles.Line`
        The initial values which the fit used, which the automatic detection chooses.
    x : array of numbers
        The x values which were fitted.
    model : array of numbers
        The model at each x: the components and the continuum.
    residual : array of numbers
        The profile minus the model, at each x.
    log : string
        The log of the fit, as the spectral profiler shows it.
    """

    function: str
    components: list[FittedLine]
    continuum: str | None
    y_intercept: float | None
    y_intercept_error: float | None
    slope: float | None
    slope_error: float | None
    units: dict[str, str]
    detected_components: int | None
    initial_components: list[Line]
    x: Any
    model: Any
    residual: Any
    log: str
    # That of the profile which was fitted, if it is known
    _identity: object = field(default=None, repr=False, compare=False)

    @classmethod
    def _from_frontend(cls, result: Any) -> ProfileFit:
        def read(result):
            continuum = result["continuum"]
            units = result["units"]
            # Without a continuum, the frontend fixes its values at 0.
            has_continuum = continuum["order"] != "none"
            return cls(
                function=result["function"],
                components=[
                    FittedLine(
                        center=c["center"],
                        center_error=c["centerError"],
                        amplitude=c["amplitude"],
                        amplitude_error=c["amplitudeError"],
                        fwhm=c["fwhm"],
                        fwhm_error=c["fwhmError"],
                        integral=c["integral"],
                        integral_error=c["integralError"],
                    )
                    for c in result["components"]
                ],
                continuum=continuum["order"] if has_continuum else None,
                y_intercept=continuum["yIntercept"] if has_continuum else None,
                y_intercept_error=continuum["yInterceptError"] if has_continuum else None,
                slope=continuum["slope"] if has_continuum else None,
                slope_error=continuum["slopeError"] if has_continuum else None,
                units={
                    "center": units["center"],
                    "amplitude": units["amplitude"],
                    "fwhm": units["fwhm"],
                    "integral": units["integral"],
                    "y_intercept": units["yIntercept"],
                    "slope": units["slope"],
                },
                detected_components=result["detectedComponents"],
                initial_components=[
                    Line(
                        center=c["center"],
                        amplitude=c["amplitude"],
                        fwhm=c["fwhm"],
                        fixed=tuple(name for name, key in _FIXED.items() if c[key]),
                    )
                    for c in result["initialComponents"]
                ],
                x=_array(result["x"]),
                model=_array(result["model"]),
                residual=_array(result["residual"]),
                log=result["log"],
            )

        return _read("profile fit", read, result)

    def _to_frontend(self) -> dict[str, Any]:
        """The fit as the frontend gave it, for a widget which shows it."""
        return {
            "function": self.function,
            "continuum": {
                "order": "none",
                "yIntercept": 0,
                "yInterceptError": 0,
                "slope": 0,
                "slopeError": 0,
            }
            if self.continuum is None
            else {
                "order": self.continuum,
                "yIntercept": self.y_intercept,
                "yInterceptError": self.y_intercept_error,
                "slope": self.slope,
                "slopeError": self.slope_error,
            },
            "components": [
                {
                    "center": c.center,
                    "centerError": c.center_error,
                    "amplitude": c.amplitude,
                    "amplitudeError": c.amplitude_error,
                    "fwhm": c.fwhm,
                    "fwhmError": c.fwhm_error,
                    "integral": c.integral,
                    "integralError": c.integral_error,
                }
                for c in self.components
            ],
            "initialComponents": [line._settings(i) for i, line in enumerate(self.initial_components)],
            "log": self.log,
        }

    def __len__(self) -> int:
        """The number of fitted components."""
        return len(self.components)

    def __getitem__(self, index: int) -> FittedLine:
        """The fitted component with this index."""
        return self.components[index]

    def __iter__(self) -> Iterator[FittedLine]:
        """Iterate over the fitted components."""
        return iter(self.components)

    def to_dict(self) -> dict[str, Any]:
        """Return the fit as a dictionary of plain values.

        Returns
        -------
        dict
            The attributes, with lists instead of arrays and ``None`` for missing values.
        """
        return {
            "function": self.function,
            "components": [c.to_dict() for c in self.components],
            "continuum": self.continuum,
            "y_intercept": self.y_intercept,
            "y_intercept_error": self.y_intercept_error,
            "slope": self.slope,
            "slope_error": self.slope_error,
            "units": dict(self.units),
            "detected_components": self.detected_components,
            "initial_components": [
                {"center": c.center, "amplitude": c.amplitude, "fwhm": c.fwhm, "fixed": sorted(c.fixed)}
                for c in self.initial_components
            ],
            "x": _plain_values(self.x),
            "model": _plain_values(self.model),
            "residual": _plain_values(self.residual),
            "log": self.log,
        }


def _fit_settings(
    components: Sequence[Line] | None,
    function: str,
    continuum: str | None,
    y_intercept: float | None,
    slope: float | None,
    fixed_continuum: Collection[str],
    detect_continuum: bool,
    x_range: tuple[float, float] | None,
    x_unit: str,
    y_unit: str,
) -> dict[str, Any]:
    settings: dict[str, Any] = {"function": function}
    if components is None:
        settings["autoDetect"] = {"withContinuum": True} if detect_continuum else True
    else:
        if detect_continuum:
            raise CartaValidationFailed("detect_continuum needs the automatic detection: leave out the components.")
        settings["components"] = [line._settings(i) for i, line in enumerate(components)]
    if (
        isinstance(fixed_continuum, str)
        or not isinstance(fixed_continuum, Collection)
        or not all(name in ("y_intercept", "slope") for name in fixed_continuum)
    ):
        raise CartaValidationFailed(
            f"The fixed continuum parameters must be a collection of 'y_intercept' and 'slope', not {fixed_continuum!r}."
        )
    fixed = {"fixedYIntercept": "y_intercept" in fixed_continuum, "fixedSlope": "slope" in fixed_continuum}
    if detect_continuum:
        if continuum is not None or y_intercept is not None or slope is not None:
            raise CartaValidationFailed(
                "detect_continuum detects the continuum and its initial values: leave out continuum, y_intercept and slope."
            )
        if any(fixed.values()):
            settings["continuum"] = {key: True for key, value in fixed.items() if value}
    elif continuum is None:
        if y_intercept is not None or slope is not None or fixed_continuum:
            raise CartaValidationFailed("Give the continuum, 'constant' or 'linear', to set its values.")
    else:
        if continuum == "constant" and (slope is not None or "slope" in fixed_continuum):
            raise CartaValidationFailed("A constant continuum has no slope.")
        values: dict[str, Any] = {"order": continuum}
        if y_intercept is not None:
            values["yIntercept"] = _plain(y_intercept)
        if slope is not None:
            values["slope"] = _plain(slope)
        values.update({key: True for key, value in fixed.items() if value})
        settings["continuum"] = values
    if x_range is not None:
        low, high = x_range
        if not low < high:
            raise CartaValidationFailed(f"The range must be (min, max), with min below max, not {x_range}.")
        settings["range"] = [_plain(low), _plain(high)]
    if x_unit:
        settings["xUnit"] = x_unit
    if y_unit:
        settings["yUnit"] = y_unit
    return settings


def _fit(session: Session, x: Any, y: Any, settings: dict[str, Any]) -> ProfileFit:
    """Fit a profile in the frontend."""
    result = session.call_action("scripting.fitProfile", _profile_data(x, y), settings, response_expected=True)
    return ProfileFit._from_frontend(result)
