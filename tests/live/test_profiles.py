"""Live tests of profile smoothing and fitting, with the code of the spectral profiler."""

import math
import time

import pytest

from carta.constants import SpectralType, SpectralUnit
from carta.profiles import Line
from carta.util import CartaActionFailed, CartaValidationFailed

pytestmark = pytest.mark.live
np = pytest.importorskip("numpy")

X = np.arange(60, dtype=float)
SIGMA = 3.0
LINE = 2.0 * np.exp(-((X - 25.0) ** 2) / (2 * SIGMA**2))
FWHM = SIGMA * 2 * math.sqrt(2 * math.log(2))


def test_fit_a_gaussian_with_a_continuum(session):
    fit = session.fit_profile(X, LINE + 0.1, [Line(23, 1.5, 5)], continuum="constant", x_unit="km/s", y_unit="Jy")
    [line] = fit
    assert line.center == pytest.approx(25, abs=1e-4)
    assert line.amplitude == pytest.approx(2, rel=1e-4)
    assert line.fwhm == pytest.approx(FWHM, rel=1e-4)
    assert line.integral == pytest.approx(2 * SIGMA * math.sqrt(2 * math.pi), rel=1e-4)
    assert fit.continuum == "constant" and fit.y_intercept == pytest.approx(0.1, abs=1e-5)
    assert fit.units["integral"] == "Jy * km/s" and fit.detected_components is None
    assert np.nanmax(np.abs(fit.residual)) < 1e-4
    assert "km/s" in fit.log


def test_fit_with_automatic_detection_and_fixed_values(session):
    fit = session.fit_profile(X, LINE)
    assert fit.detected_components == 1 and len(fit) == 1
    assert fit[0].center == pytest.approx(25, abs=1e-3)
    fixed = session.fit_profile(X, LINE, [Line(25, 1, FWHM, fixed={"center", "fwhm"})], function="lorentzian")
    assert fixed[0].center == 25 and fixed[0].center_error is None and fixed.function == "lorentzian"


def test_fit_errors_of_the_frontend(session):
    with pytest.raises(CartaActionFailed, match="found no component"):
        session.fit_profile(X, np.zeros_like(X))
    with pytest.raises(CartaValidationFailed, match="fewer than 3 values"):
        session.fit_profile(X, LINE, x_range=(0, 1))


def test_smooth_a_profile(session):
    spike = np.zeros(11)
    spike[5] = 1
    x, y = session.smooth_profile(np.arange(11), spike, "boxcar", width=3)
    assert len(x) == 11 and np.nansum(y) == pytest.approx(1)
    x, y = session.smooth_profile(np.arange(8), np.arange(8), "binning", width=2)
    assert list(y) == pytest.approx([0.5, 2.5, 4.5, 6.5]) and list(x) == pytest.approx([0.5, 2.5, 4.5, 6.5])
    with pytest.raises(CartaValidationFailed, match="hanningSize must be an odd"):
        session.smooth_profile(np.arange(8), np.arange(8), "hanning", width=4)


def test_smooth_and_fit_the_spectrum_of_a_cube(session):
    cube = session.open_image("cube.fits")
    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)
    box = cube.regions.add_rectangle((32, 24), (60, 40))
    profile = box.spectral_profile()
    smoothed = profile.smooth("gaussian", sigma=1.5)
    assert len(smoothed) == len(profile) and list(smoothed.channels) == list(profile.channels)
    assert smoothed.x_unit == "km/s"
    binned = profile.smooth("binning", width=2)
    assert binned.channels is None and len(binned) == len(profile) // 2
    # The line is as wide as the cube, too wide for the automatic detection.
    fit = profile.fit([Line(0, 0.2, 15)])
    assert len(fit) >= 1 and fit.units["center"] == "km/s" and fit.units["amplitude"] == profile.y_unit
    finite = ~np.isnan(fit.model)
    assert np.allclose(np.asarray(profile.y)[finite] - fit.model[finite], fit.residual[finite], atol=1e-6)


def test_smooth_with_savitzky_golay(session):
    x = np.arange(20, dtype=float)
    # A Savitzky-Golay filter keeps a polynomial of its order, away from the ends.
    smoothed_x, y = session.smooth_profile(x, x**2, "savitzky_golay", width=5, order=2)
    assert len(smoothed_x) == 20 and np.allclose(y[2:-2], (x**2)[2:-2])


WIDGET_FIT = """
const store = app.widgetsStore.spectralProfileWidgets.get(arguments[0]);
const fit = store.fittingStore;
return {hasResult: fit.hasResult, centers: fit.components.map(c => c.resultCenter), log: fit.resultLog, residual: fit.resultResidual.length,
    fileId: store.effectiveFrame.frameInfo.fileId, regionId: store.effectiveRegionId, coordinates: [...store.profileSelectionStore.selectedCoordinates],
    maxResidual: Math.max(...Array.from(fit.resultResidual, Math.abs))};
"""


@pytest.fixture
def widget_fit(session):
    """What a spectral profiler shows, when the whole profile has arrived."""
    session.remove_added()

    def read(widget):
        for _ in range(50):
            shown = session._browser.driver.execute_script(WIDGET_FIT, widget.widget_id)
            if shown["hasResult"]:
                break
            time.sleep(0.1)
        return shown

    return read


def test_show_a_fit_in_the_spectral_profiler(session, widget_fit):
    cube = session.open_image("cube.fits")
    region = cube.regions.add_rectangle((32, 24), (10, 10))
    profile = region.spectral_profile()
    fit = profile.fit()
    widget = profile.show(fit)
    assert (widget.type, widget.place) == ("spectral-profiler", "docked")
    shown = widget_fit(widget)
    assert shown["hasResult"] and (shown["fileId"], shown["regionId"]) == (cube.image_id, region.region_id)
    assert shown["centers"] == pytest.approx([line.center for line in fit]) and shown["log"] == fit.log
    assert shown["residual"] == len(profile)
    assert shown["maxResidual"] == pytest.approx(np.nanmax(np.abs(fit.residual)), abs=1e-6)

    # A fit of a part of the profile, and the profile alone
    x = sorted(profile.x)
    part = profile.fit([Line(fit[0].center, fit[0].amplitude, fit[0].fwhm)], x_range=(x[1], x[-2]))
    assert widget_fit(profile.show(part))["residual"] == len(profile) - 2
    alone = profile.show()
    assert alone.widget_id in {w.widget_id for w in session.widgets()} and not widget_fit(alone)["hasResult"]
    session.remove_added()


def test_a_fit_that_the_widget_cannot_show(session):
    cube = session.open_image("cube.fits")
    count = len(session.widgets())
    with pytest.raises(CartaValidationFailed, match="whole image"):
        cube.spectral_profile().show()
    region = cube.regions.add_rectangle((32, 24), (10, 10))
    profile = region.spectral_profile()
    fit = profile.fit()
    cube.set_spectral_coordinate(SpectralType.WAVE, SpectralUnit.MM)
    with pytest.raises(CartaValidationFailed, match="another spectral coordinate"):
        profile.show(fit)
    with pytest.raises(CartaValidationFailed, match="other units"):
        region.spectral_profile().show(fit)
    region.delete()
    with pytest.raises(CartaValidationFailed, match="has no point or closed region"):
        profile.show()
    assert len(session.widgets()) == count
