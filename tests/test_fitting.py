import math

import pytest

from carta.constants import Polarization as Pol
from carta.fitting import FittedGaussian, Gaussian, ImageFit
from carta.image import Image
from carta.jobs import ScriptingJob
from carta.region import Region
from carta.session import Session
from carta.util import CartaBadResponse, CartaJobFailed, CartaValidationFailed
from tests.helpers import with_numpy


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def region(image):
    return Region(image.regions, 3)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


def component(x, error=0.1, world=True):
    values = {
        "center": {"x": x, "y": 20.0},
        "amplitude": 2.0,
        "fwhm": {"x": 4.0, "y": 3.0},
        "fwhmArcsec": {"x": 8.0, "y": 6.0} if world else None,
        "angle": 30.0,
        "pa": 40.0 if world else None,
    }
    errors = {k: v for k, v in values.items()}
    errors.update(center={"x": error, "y": error}, amplitude=None, angle=0, pa=0.5 if world else None)
    if world:
        values["centerWorld"] = {"x": "17:59:59.9", "y": "-22:00:01"}
    else:
        values["centerWorld"] = None
    return {"values": values, "errors": errors}


FIT_RESULT = {
    "fileId": 0,
    "regionId": -1,
    "channel": 2,
    "stokes": "I",
    "components": [component(10.0), component(30.0)],
    "initialValues": [
        {"center": {"x": 9.0, "y": 21.0}, "amplitude": 1.0, "fwhm": {"x": 5.0, "y": 5.0}, "angle": 0.0},
        {"center": {"x": 31.0, "y": 19.0}, "amplitude": 1.0, "fwhm": {"x": 5.0, "y": 5.0}, "angle": 0.0},
    ],
    "integratedFlux": [{"value": 1.5, "error": 0.2, "unit": "Jy"}, {"value": None, "error": None, "unit": "Jy"}],
    "offset": {"value": 0.0, "error": 0},
    "units": {"amplitude": "Jy/beam", "offset": "Jy/beam", "center": "px", "fwhm": "px", "angle": "deg", "pa": "deg"},
    "modelImage": 4,
    "residualImage": None,
    "log": "Gaussian fitting with 2 component(s)",
    "message": None,
}


def done(result):
    return {"id": 7, "status": "done", "progress": 1, "error": None, "reason": None, "result": result}


# STARTING A FIT


def test_fit_a_number_of_gaussians(image, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(FIT_RESULT), None]
    fit = image.fit_gaussians(2, model_image=True)
    assert session_call_action.call_args_list[0].args == (
        "scripting.startImageFitting",
        0,
        -1,
        {
            "offset": 0,
            "offsetFixed": True,
            "solver": "Cholesky",
            "createModelImage": True,
            "createResidualImage": False,
            "count": 2,
        },
    )
    assert session_call_action.call_args_list[-1].args == ("scripting.deleteJob", 7)
    assert isinstance(fit, ImageFit)
    assert len(fit) == 2 and isinstance(fit[0], FittedGaussian)
    assert [c.center for c in fit] == [(10.0, 20.0), (30.0, 20.0)]
    assert fit.region_id is None and fit.polarization == Pol.I and fit.channel == 2
    assert fit.unit == "Jy/beam" and fit.flux_unit == "Jy"
    assert fit.initial_values[0] == Gaussian((9.0, 21.0), 1.0, (5.0, 5.0), 0.0) and len(fit.initial_values) == 2
    assert isinstance(fit.model_image, Image) and fit.model_image.image_id == 4
    assert fit.model_image.session is image.session
    assert fit.residual_image is None


def test_fit_with_initial_values(image, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    gaussians = [
        Gaussian((10, 20), 2, (4, 3), "30deg", fixed={"center"}),
        Gaussian((30.5, 20), 1.5, (5, 5), fixed=["fwhm_y", "angle"]),
    ]
    job = image.fit_gaussians(gaussians, offset=0.1, fit_offset=True, solver="SVD", residual_image=True, wait=False)
    assert isinstance(job, ScriptingJob)
    assert session_call_action.call_args.args == (
        "scripting.startImageFitting",
        0,
        -1,
        {
            "offset": 0.1,
            "offsetFixed": False,
            "solver": "SVD",
            "createModelImage": False,
            "createResidualImage": True,
            "components": [
                {
                    "center": {"x": 10, "y": 20},
                    "amplitude": 2,
                    "fwhm": {"x": 4, "y": 3},
                    "angle": 30.0,
                    "fixed": [True, True, False, False, False, False],
                },
                {
                    "center": {"x": 30.5, "y": 20},
                    "amplitude": 1.5,
                    "fwhm": {"x": 5, "y": 5},
                    "angle": 0.0,
                    "fixed": [False, False, False, False, True, True],
                },
            ],
        },
    )


def test_region_fit(region, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    region.fit_gaussians(wait=False)
    assert session_call_action.call_args.args[:3] == ("scripting.startImageFitting", 0, 3)
    assert session_call_action.call_args.args[3]["count"] == 1


def test_fit_another_channel_and_polarization(region, session_call_action, mock_property):
    mock_property("carta.image.Image")("depth", 20)
    session_call_action.return_value = {"id": 7, "status": "running"}
    region.fit_gaussians(channel=7, polarization=Pol.PTOTAL, wait=False)
    settings = session_call_action.call_args.args[3]
    assert settings["channel"] == 7 and settings["stokes"] == "Ptotal"
    with pytest.raises(CartaValidationFailed, match="Channel 20"):
        region.fit_gaussians(channel=20)


def test_fit_needs_region_of_same_session(image, session_call_action):
    other = Image(Session(1, None), 0)
    with pytest.raises(CartaValidationFailed):
        image.fit_gaussians(region=Region(other.regions, 3))
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "args, kwargs",
    [
        ((0,), {}),
        ((1.5,), {}),
        ((True,), {}),
        (([],), {}),
        (([(1, 2)],), {}),
        ((), {"solver": "LU"}),
        ((), {"offset": "x"}),
        ((), {"offset": float("nan")}),
        ((), {"offset": float("inf")}),
        ((), {"timeout": 0}),
    ],
)
def test_fit_invalid_parameters(image, session_call_action, args, kwargs):
    with pytest.raises(CartaValidationFailed):
        image.fit_gaussians(*args, **kwargs)
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "gaussian, message",
    [
        (Gaussian((1,), 1, (1, 1)), "the center must be a pair of numbers"),
        (Gaussian((1, float("nan")), 1, (1, 1)), "the center must be a pair of numbers"),
        (Gaussian((1, 1), "1", (1, 1)), "the amplitude must be a number"),
        (Gaussian((1, 1), 1, (1, 0)), "the FWHM must be a pair of positive numbers"),
        (Gaussian({1, 2}, 1, (1, 1)), "the center must be a pair of numbers"),
        (Gaussian("12", 1, (1, 1)), "the center must be a pair of numbers"),
        (Gaussian((1, 1), 1, {1, 2}), "the FWHM must be a pair of positive numbers"),
        (Gaussian((1, 1), 1, iter((1, 2, 3))), "the FWHM must be a pair of positive numbers"),
        (Gaussian((1, 1), True, (1, 1)), "the amplitude must be a number"),
        (Gaussian((1, 1), 1, (1, 1), "north"), "the angle is not valid: 'north' is not a number in degrees"),
        (Gaussian((1, 1), 1, (1, 1), float("nan")), "the angle must be finite"),
        (Gaussian((1, 1), 1, (1, 1), float("inf")), "the angle must be finite"),
        (with_numpy(lambda np: Gaussian((1, 1), 1, (1, 1), np.float32("nan"))), "the angle must be finite"),
        (Gaussian((1, 1), 1, (1, 1), 10**400), "the angle must be finite"),
        (Gaussian((1, 1), 10**400, (1, 1)), "the amplitude must be a number"),
        (Gaussian((1, 1), 1, (1, 1), fixed="center"), "the fixed parameters must be a collection"),
        (Gaussian((1, 1), 1, (1, 1), fixed={"size"}), "'size' is not a parameter"),
    ],
)
def test_fit_invalid_gaussian(image, session_call_action, gaussian, message):
    with pytest.raises(CartaValidationFailed, match="Gaussian 1 is not valid") as e:
        image.fit_gaussians([Gaussian((1, 1), 1, (1, 1)), gaussian])
    assert message in str(e.value)
    session_call_action.assert_not_called()


def test_fit_gaussian_with_numpy_numbers(image, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = {"id": 7, "status": "running"}
    gaussian = Gaussian((np.int64(10), np.float32(20.5)), np.float32(2), (np.int32(4), np.float64(3)), np.float32(30))
    image.fit_gaussians([gaussian], wait=False)
    sent = session_call_action.call_args.args[3]["components"][0]
    assert sent["center"] == {"x": 10.0, "y": 20.5} and sent["amplitude"] == 2.0
    assert sent["fwhm"] == {"x": 4.0, "y": 3.0} and sent["angle"] == 30.0
    assert all(
        type(v) is float for v in (*sent["center"].values(), sent["amplitude"], *sent["fwhm"].values(), sent["angle"])
    )


def test_fit_sends_booleans(image, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.fit_gaussians(fit_offset=np.True_, model_image=np.True_, residual_image=np.False_, wait=False)
    sent = session_call_action.call_args.args[3]
    assert sent["offsetFixed"] is False
    assert sent["createModelImage"] is True and sent["createResidualImage"] is False


def test_fit_gaussian_with_iterators(image, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    gaussian = Gaussian(iter((10, 20)), 2, (v for v in (4, 3)))
    image.fit_gaussians([gaussian], wait=False)
    sent = session_call_action.call_args.args[3]["components"][0]
    assert sent["center"] == {"x": 10.0, "y": 20.0} and sent["fwhm"] == {"x": 4.0, "y": 3.0}


def test_fit_with_every_parameter_fixed(image, session_call_action):
    everything = {"center", "amplitude", "fwhm", "angle"}
    with pytest.raises(CartaValidationFailed, match="nothing to fit"):
        image.fit_gaussians([Gaussian((1, 1), 1, (1, 1), fixed=everything)])
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.fit_gaussians([Gaussian((1, 1), 1, (1, 1), fixed=everything)], fit_offset=True, wait=False)
    assert session_call_action.call_args.args[3]["offsetFixed"] is False


def test_fit_failure_has_the_code(image, session_call_action, no_sleep):
    failed = {
        "id": 7,
        "status": "failed",
        "progress": 0,
        "error": "the fit did not converge",
        "reason": "request_failed",
    }
    session_call_action.side_effect = [{"id": 7, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed) as e:
        image.fit_gaussians()
    assert e.value.reason == "request_failed"
    assert "fit job" in str(e.value)


# RESULTS


def test_fit_result_values_and_errors():
    fit = ImageFit._from_frontend(FIT_RESULT, lambda file_id: file_id)
    first, second = fit
    assert first.center_world == ("17:59:59.9", "-22:00:01")
    assert first.amplitude == 2.0 and first.fwhm == (4.0, 3.0) and first.fwhm_arcsec == (8.0, 6.0)
    assert first.angle == 30.0 and first.pa == 40.0 and first.integrated_flux == 1.5
    assert first.errors.center == (0.1, 0.1) and first.errors.amplitude is None and first.errors.angle == 0
    assert first.errors.pa == 0.5
    assert first.errors.integrated_flux == 0.2
    assert second.integrated_flux is None and second.errors.integrated_flux is None
    assert fit.offset == 0.0 and fit.offset_error == 0
    assert fit.log.startswith("Gaussian fitting")


@pytest.mark.parametrize("stokes, polarization", [("V", Pol.V), ("XX", Pol.XX), ("Ptotal", Pol.PTOTAL), (None, None)])
def test_fit_result_polarization(stokes, polarization):
    fit = ImageFit._from_frontend(dict(FIT_RESULT, stokes=stokes), lambda file_id: file_id)
    assert fit.polarization is polarization


def test_fit_result_without_wcs_or_flux():
    result = dict(FIT_RESULT, components=[component(10.0, world=False)], integratedFlux=[], modelImage=None)
    fit = ImageFit._from_frontend(result, lambda file_id: file_id)
    assert fit[0].pa is None and fit[0].errors.pa is None
    assert fit[0].center_world is None and fit[0].fwhm_arcsec is None and fit[0].errors.fwhm_arcsec is None
    assert fit[0].integrated_flux is None
    assert fit.model_image is None


def test_fit_result_to_dict(image):
    fit = ImageFit._from_frontend(FIT_RESULT, lambda file_id: Image(image.session, file_id))
    plain = fit.to_dict()
    assert plain["model_image"] == 4 and plain["residual_image"] is None
    assert plain["polarization"] == "I"
    assert plain["components"][0]["center"] == [10.0, 20.0]
    assert plain["components"][0]["errors"]["integrated_flux"] == 0.2
    assert plain["components"][1]["center_world"] == ["17:59:59.9", "-22:00:01"]


@pytest.mark.parametrize(
    "result",
    [
        {},
        dict(FIT_RESULT, components=None),
        dict(FIT_RESULT, integratedFlux=[{"value": 1, "error": 0, "unit": "Jy"}]),
        dict(FIT_RESULT, offset=None),
        dict(FIT_RESULT, stokes="Stokes V"),
        dict(
            FIT_RESULT,
            components=[{"values": dict(component(10.0)["values"], center=None), "errors": component(10.0)["errors"]}],
            integratedFlux=[],
        ),
        dict(
            FIT_RESULT,
            components=[{"values": component(10.0)["values"], "errors": dict(component(10.0)["errors"], fwhm=None)}],
            integratedFlux=[],
        ),
    ],
)
def test_fit_result_that_cannot_be_read(result):
    with pytest.raises(CartaBadResponse):
        ImageFit._from_frontend(result, lambda file_id: file_id)


def test_gaussians_with_the_same_values_are_equal_and_hashable():
    a = Gaussian((1, 2), 1, (2, 3), fixed={"center", "angle"})
    b = Gaussian([1, 2], 1, [2, 3], fixed=["angle", "center"])
    assert a == b and hash(a) == hash(b)
    assert a.fixed == ("angle", "center") and a.center == (1, 2) and a.fwhm == (2, 3)
    assert len({a, b, Gaussian((1, 2), 1, (2, 3))}) == 2


def test_gaussian_keeps_values_which_are_not_valid():
    assert Gaussian({1, 2}, 1, (1, 1)).center == {1, 2}
    assert Gaussian("12", 1, (1, 1)).center == "12"
    assert Gaussian((1, 1), 1, (1, 1), fixed="center").fixed == "center"


def test_gaussian_pa_without_unit_in_strict_mode(image, session_call_action, strict_mode):
    with pytest.raises(CartaValidationFailed) as e:
        image.fit_gaussians([Gaussian((1, 1), 1, (1, 1), 30)])
    message = str(e.value)
    assert "30 has no unit. Strict units are enabled" in message
    assert "``" not in message
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "square_pixels, angle, is_polygon", [(True, 30, False), (False, 30, True), (False, 180, False)]
)
def test_show_the_components(mocker, image, square_pixels, angle, is_polygon):
    first, second = component(10.0), component(30.0)
    first["values"] = dict(first["values"], angle=angle)
    second["values"] = dict(second["values"], angle=None)
    fit = ImageFit._from_frontend(
        dict(FIT_RESULT, components=[first, second]), lambda file_id: Image(image.session, file_id)
    )
    mocker.patch.object(Image, "_has_square_pixels", return_value=square_pixels)
    ellipse = mocker.patch("carta.region.RegionSet.add_ellipse")
    polygon = mocker.patch("carta.region.RegionSet.add_polygon")
    shown = fit.show("Source")
    assert shown == [(polygon if is_polygon else ellipse).return_value]
    x, y = fit[0].center
    if is_polygon:
        points = polygon.call_args.args[0]
        assert polygon.call_args.kwargs == {"annotation": True, "name": "Source 1"}
        # The first point is on the axis at 30 degrees from north to the left.
        assert points[0] == pytest.approx((x - 2 * math.sin(math.radians(30)), y + 2 * math.cos(math.radians(30))))
        assert points[12] == pytest.approx((x + 1.5 * math.cos(math.radians(30)), y + 1.5 * math.sin(math.radians(30))))
    else:
        ellipse.assert_called_once_with((x, y), (2.0, 1.5), rotation=angle, annotation=True, name="Source 1")


def test_show_needs_an_image():
    fit = ImageFit._from_frontend(FIT_RESULT, lambda file_id: None)
    with pytest.raises(CartaValidationFailed, match="no image"):
        fit.show()
