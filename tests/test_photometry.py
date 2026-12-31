from datetime import datetime, timezone

import pytest

from carta.color_blending import ColorBlending
from carta.constants import Polarization as Pol, SpatialAxis, Statistic as S
from carta.image import Image
from carta.jobs import ScriptingJob
from carta.region import Region
from carta.results import Photometry, PhotometryPoint
from carta.session import Session
from carta.units import WorldValue
from carta.util import CartaActionFailed, CartaBadResponse, CartaValidationFailed

NOON = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def point(**changes):
    return {
        "fileId": 5,
        "fileName": "a.fits",
        "timeIndex": None,
        "mjdUtc": 61353.5,
        "channel": 0,
        "frequencyHz": 1.4e9,
        "value": 0.01,
        "error": 0.001,
        "unit": "Jy",
        "problem": None,
        **changes,
    }


RESULT = {
    "fileId": 0,
    "regionId": 3,
    "method": "pointSource",
    "statistic": None,
    "stokes": "I",
    "isBackgroundFitted": False,
    "isPositionFitted": True,
    "nearbyRegionIds": [],
    "position": {"x": 10, "y": 20.5},
    "numPositionTimes": 2,
    "notes": ["The images have different frequencies."],
    "points": [
        point(),
        point(fileId=2, fileName="cube.fits", timeIndex=1, mjdUtc=61354, value=-0.002, error=None),
        point(value=None, error=None, unit="", frequencyHz=None, problem="The position is outside of the image"),
    ],
}


@pytest.fixture
def action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def region(image):
    return Region(image.regions, 3)


@pytest.fixture
def world(mocker):
    """The position on the sky which the image gives."""
    position = (WorldValue(150, SpatialAxis.X), WorldValue(2, SpatialAxis.Y))
    return mocker.patch("carta.image.Image.to_world_coordinate_points", return_value=[position])


@pytest.fixture
def curve(session, world):
    return Photometry._from_frontend(RESULT, session)


# THE REQUEST


def test_a_point_source(region, action, world, mocker):
    mocker.patch("carta.jobs.time.sleep")
    action.side_effect = [
        {"id": 7, "status": "running"},
        {"id": 7, "status": "done", "progress": 1, "error": None, "reason": None, "result": RESULT},
        None,
    ]
    curve = region.photometry(method="point source")
    settings = {"method": "pointSource", "isBackgroundFitted": False, "isPositionFitted": True}
    assert action.call_args_list[0].args == ("scripting.startPhotometry", 0, 3, settings)
    assert isinstance(curve, Photometry)
    assert len(curve) == 3


@pytest.mark.parametrize(
    "kwargs,settings",
    [
        ({"method": "region"}, {"method": "statistics", "statistic": "Mean"}),
        ({"method": "region", "statistic": S.MAX}, {"method": "statistics", "statistic": "Max"}),
        (
            {"method": "aperture"},
            {"method": "aperture", "backgroundStatistic": "median", "isPositionFitted": True},
        ),
        (
            {"method": "aperture", "background": 0, "position": "region center"},
            {"method": "aperture", "background": "none", "backgroundStatistic": "median", "isPositionFitted": False},
        ),
        (
            {"method": "aperture", "background": "ring", "ring": (2, 3), "background_statistic": "mean", "gain": 6.2},
            {
                "method": "aperture",
                "background": "ring",
                "backgroundRing": [2, 3],
                "backgroundStatistic": "mean",
                "gain": 6.2,
                "isPositionFitted": True,
            },
        ),
        (
            {"method": "point source", "background": "fit", "position": "region center"},
            {"method": "pointSource", "isBackgroundFitted": True, "isPositionFitted": False},
        ),
        (
            {"method": "region", "polarization": Pol.PLINEAR, "channel": 4},
            {"method": "statistics", "statistic": "Mean", "stokes": "Plinear", "channel": 4},
        ),
    ],
)
def test_the_settings(region, action, mock_property, kwargs, settings):
    mock_property("carta.image.Image")("depth", 10)
    action.return_value = {"id": 7, "status": "running"}
    job = region.photometry(**kwargs, wait=False)
    assert isinstance(job, ScriptingJob)
    assert action.call_args.args == ("scripting.startPhotometry", 0, 3, settings)


def test_nearby_regions(session, region, action, image, mocker):
    action.return_value = {"id": 7, "status": "running"}
    others = [Region(image.regions, 5), Region(image.regions, 4)]
    region.photometry("point source", nearby=others, wait=False)
    assert action.call_args.args[3]["nearbyRegionIds"] == [5, 4]
    with pytest.raises(CartaValidationFailed, match="The method 'region' has no nearby"):
        region.photometry("region", nearby=others)
    with pytest.raises(CartaValidationFailed, match="another session"):
        region.photometry("point source", nearby=[Region(Image(Session(0, None), 0).regions, 3)])
    mocker.patch("carta.widgets.Widget._from_frontend")
    curve = Photometry._from_frontend({**RESULT, "nearbyRegionIds": [5, 4], "position": None}, session)
    curve.show()
    assert action.call_args.args[3]["nearbyRegionIds"] == [5, 4]
    assert curve.to_dict()["nearby_region_ids"] == [5, 4]


def test_a_region_as_the_background(session, region, action, image):
    action.return_value = {"id": 7, "status": "running"}
    region.photometry("aperture", background=Region(image.regions, 5), wait=False)
    settings = action.call_args.args[3]
    assert (settings["background"], settings["backgroundRegionId"]) == ("region", 5)
    with pytest.raises(CartaValidationFailed, match="not both"):
        region.photometry("aperture", background=Region(image.regions, 5), ring=(2, 3))
    with pytest.raises(CartaValidationFailed, match="another session"):
        region.photometry("aperture", background=Region(Image(Session(0, None), 0).regions, 5))


def test_chosen_images(session, region, action):
    action.return_value = {"id": 7, "status": "running"}
    region.photometry("region", images=[Image(session, 5), Image(session, 2)], wait=False)
    assert action.call_args.args[3]["fileIds"] == [5, 2]


def test_the_method_must_be_given(image, region, action):
    for call in (region.photometry, lambda: image.photometry(region)):
        with pytest.raises(CartaValidationFailed, match="'point source' .* 'region'"):
            call()
    action.assert_not_called()


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"method": "photometry"}, "point source, aperture, region"),
        ({"method": "aperture", "statistic": S.MEAN}, "no statistic"),
        ({"method": "aperture", "background": "fit"}, "Only the method 'point source'"),
        ({"method": "point source", "background": "ring"}, "0 or 'fit'"),
        ({"method": "point source", "gain": 2}, "Only the method 'aperture'"),
        ({"method": "region", "ring": (2, 3)}, "Only the method 'aperture'"),
        ({"method": "aperture", "ring": (0.5, 3)}, "0.5"),
        ({"method": "aperture", "ring": (3, 2)}, "farther out"),
        ({"method": "aperture", "gain": 0}, "must be greater"),
        ({"method": "region", "statistic": S.SUM}, "Statistic.MEAN"),
        ({"method": "point source", "statistic": S.MEAN}, "no statistic"),
        ({"method": "region", "statistic": S.RMS}, "Statistic.MEAN"),
        ({"method": "region", "background": "fit"}, "has no background"),
        ({"method": "point source", "background": 0.1}, "0, fit, ring"),
        ({"method": "region", "position": "region center"}, "has no position"),
        ({"method": "point source", "position": "brightest"}, "one of automatic, region center"),
        ({"method": "point source", "images": []}, "at least 1"),
        ({"method": "point source", "images": ["a.fits"]}, "Image"),
        ({"method": "point source", "timeout": 0}, "timeout|greater"),
    ],
)
def test_wrong_arguments(region, action, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        region.photometry(**kwargs)
    action.assert_not_called()


def test_images_which_cannot_be_measured(session, region, action):
    with pytest.raises(CartaValidationFailed, match="color blending"):
        region.photometry("region", images=[ColorBlending(session, 1)])
    with pytest.raises(CartaValidationFailed, match="belong to the session"):
        region.photometry("region", images=[Image(Session(0, None), 1)])
    action.assert_not_called()


def test_a_region_of_another_session(image, action):
    with pytest.raises(CartaValidationFailed, match="another session"):
        image.photometry(Region(Image(Session(0, None), 0).regions, 3), "region")
    action.assert_not_called()


# THE RESULT


def test_the_points(session, curve, world):
    assert (curve.method, curve.statistic, curve.background) == ("point source", None, 0)
    assert (curve.image_id, curve.region_id, curve.polarization, curve.unit) == (0, 3, Pol.I, "Jy")
    world.assert_called_once_with([(10, 20.5)])
    assert (curve.position, curve.num_position_times) == (world.return_value[0], 2)
    assert curve.notes == ("The images have different frequencies.",)

    first, second, third = curve
    image = Image(session, 5)
    assert first == PhotometryPoint(image, "a.fits", None, NOON, 61353.5, 0, 1.4e9, 0.01, 0.001, None)
    assert (second.image, second.index, second.value, second.error) == (Image(session, 2), 1, -0.002, None)
    assert (third.value, third.problem) == (None, "The position is outside of the image")
    assert curve[-1] is third

    assert curve.times[0] == NOON
    assert curve.images == (image, Image(session, 2), image)
    assert curve.indices == (None, 1, None)
    assert curve.channels == (0, 0, 0)


def test_the_arrays(curve):
    np = pytest.importorskip("numpy")
    np.testing.assert_array_equal(curve.values, [0.01, -0.002, np.nan])
    np.testing.assert_array_equal(curve.errors, [0.001, np.nan, np.nan])
    np.testing.assert_array_equal(curve.frequencies, [1.4e9, 1.4e9, np.nan])
    np.testing.assert_array_equal(curve.mjd, [61353.5, 61354, 61353.5])


def test_statistics_of_a_region(session, world):
    raw = {**RESULT, "method": "statistics", "statistic": "Mean", "stokes": None}
    curve = Photometry._from_frontend(raw, session)
    assert (curve.method, curve.statistic, curve.background) == ("region", S.MEAN, None)
    assert curve.polarization is None


APERTURE = {
    "background": "region",
    "backgroundRing": None,
    "backgroundRegionId": 5,
    "backgroundStatistic": "mean",
    "gain": 6.2,
}


def test_an_aperture(session, world, action, mocker):
    curve = Photometry._from_frontend({**RESULT, "method": "aperture", "aperture": APERTURE}, session)
    assert (curve.method, curve.statistic, curve.background, curve.background_region_id) == (
        "aperture",
        None,
        "region",
        5,
    )
    assert (curve.ring, curve.background_statistic, curve.gain) == (None, "mean", 6.2)
    assert curve.to_dict()["background_region_id"] == 5
    mocker.patch("carta.widgets.Widget._from_frontend")
    curve.show()
    settings = action.call_args.args[3]
    expected = {name: value for name, value in APERTURE.items() if value is not None}
    assert {name: settings[name] for name in expected} == expected
    assert settings["isPositionFitted"] is True
    assert "isBackgroundFitted" not in settings

    ring = {**APERTURE, "background": "none", "backgroundRing": [2, 3], "backgroundRegionId": None}
    curve = Photometry._from_frontend({**RESULT, "method": "aperture", "aperture": ring}, session)
    assert (curve.background, curve.ring, curve.to_dict()["ring"]) == (0, (2, 3), [2, 3])
    curve.show()
    assert action.call_args.args[3]["background"] == "none"


def test_a_value_in_another_unit(session, world):
    points = [point(value=None, unit="", problem="No beam"), point(), point(value=2, unit="K")]
    curve = Photometry._from_frontend({**RESULT, "points": points}, session)
    assert curve.unit == "Jy"
    assert [p.value for p in curve] == [None, 0.01, None]
    assert (curve[2].error, curve[2].problem) == (None, "The value, 2 K, is not in the unit of the result, Jy")


def test_nothing_could_be_measured(session, world):
    curve = Photometry._from_frontend({**RESULT, "points": [point(value=None, unit="")]}, session)
    assert (curve.unit, curve[0].value) == ("", None)


def test_times_without_a_date(session, world):
    curve = Photometry._from_frontend({**RESULT, "points": [point(mjdUtc=None, timeIndex=0, channel=None)]}, session)
    assert (curve[0].time, curve[0].mjd, curve[0].channel) == (None, None, None)


def test_a_position_outside_of_the_image_of_the_region(session, world):
    assert Photometry._from_frontend({**RESULT, "position": None}, session).position is None
    world.assert_not_called()


@pytest.mark.parametrize("error", [CartaValidationFailed("no sky"), CartaActionFailed("closed")])
def test_no_position_on_the_sky(session, world, error):
    world.side_effect = error
    assert Photometry._from_frontend(RESULT, session).position is None


@pytest.mark.parametrize(
    "result",
    [None, {}, {**RESULT, "method": "aperture"}, {**RESULT, "points": [{}]}, {**RESULT, "position": {"x": 1}}],
)
def test_a_result_that_cannot_be_read(session, world, result):
    with pytest.raises(CartaBadResponse, match="photometry"):
        Photometry._from_frontend(result, session)


def test_to_dict(curve):
    values = curve.to_dict()
    assert values["times"][0] == "2026-11-09T12:00:00+00:00"
    assert values["values"] == [0.01, -0.002, None]
    assert values["images"] == [5, 2, 5]
    assert values["file_names"] == ["a.fits", "cube.fits", "a.fits"]
    assert values["position"] == ["150deg", "2deg"]
    assert (values["method"], values["polarization"], values["background"]) == ("point source", "I", 0)
    assert values["num_position_times"] == 2
    assert set(values) >= {"mjd", "errors", "indices", "channels", "frequencies", "problems", "notes", "unit"}


def test_to_astropy(session, world, tmp_path):
    pytest.importorskip("astropy")
    pytest.importorskip("yaml")
    from astropy.table import QTable

    points = [*RESULT["points"], point(mjdUtc=None)]
    table = Photometry._from_frontend({**RESULT, "points": points}, session).to_astropy()
    path = tmp_path / "curve.ecsv"
    table.write(path)
    for t in (table, QTable.read(path)):
        assert t["times"][0].isot == "2026-11-09T12:00:00.000"
        assert t["values"][1].to_value("mJy") == pytest.approx(-2)
        assert t["frequencies"][0].to_value("GHz") == pytest.approx(1.4)
        assert (t["indices"].mask.tolist(), t["indices"][1]) == ([True, False, True, True], 1)
        assert t["file_names"][1] == "cube.fits"
        assert t.meta["method"] == "point source"


@pytest.mark.parametrize("name,action_name", [("show", "showPhotometry"), ("show_light_curve", "showLightCurve")])
def test_show(session, curve, action, mocker, name, action_name):
    widget = mocker.patch("carta.widgets.Widget._from_frontend")
    assert getattr(curve, name)() is widget.return_value
    settings = {
        "method": "pointSource",
        "stokes": "I",
        "fileIds": [5, 2],
        "isFloating": False,
        "isBackgroundFitted": False,
        "isPositionFitted": True,
    }
    action.assert_called_once_with(f"scripting.{action_name}", 0, 3, settings, response_expected=True)


def test_show_a_statistic(session, world, action, mocker):
    mocker.patch("carta.widgets.Widget._from_frontend")
    raw = {**RESULT, "method": "statistics", "statistic": "Max", "stokes": None}
    Photometry._from_frontend(raw, session).show(floating=True)
    settings = {"method": "statistics", "stokes": None, "fileIds": [5, 2], "isFloating": True, "statistic": "Max"}
    assert action.call_args.args[3] == settings
