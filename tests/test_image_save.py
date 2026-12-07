import pytest

from carta.constants import FileType, Polarization as Pol
from carta.image import Image
from carta.jobs import ScriptingJob
from carta.region import Region
from carta.session import Session
from carta.util import CartaBadResponse, CartaJobFailed, CartaValidationFailed
from tests.helpers import with_numpy


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def pwd(session, mocker):
    return mocker.patch.object(session, "pwd", return_value="/data")


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


@pytest.fixture
def iquv(image, mock_property):
    mock_property("carta.image.Image")("polarizations", [Pol.I, Pol.Q, Pol.U, Pol.V, Pol.PTOTAL])
    mock_property("carta.image.Image")("num_polarizations", 4)
    return image


@pytest.fixture
def cube(image, mock_property):
    mock_property("carta.image.Image")("depth", 20)
    return image


def done(result):
    return {"id": 5, "status": "done", "progress": 1, "error": None, "code": None, "result": result}


def started(call_action):
    return call_action.call_args_list[0].args


def test_save(image, call_action, pwd, no_sleep):
    call_action.side_effect = [
        {"id": 5, "status": "running"},
        done({"fileId": 0, "directory": "/data/out", "filename": "mom0.fits", "path": "/data/out/mom0.fits"}),
        None,
    ]
    assert image.save("out/mom0.fits") == "/data/out/mom0.fits"
    assert started(call_action) == ("scripting.startSaveFile", 0, {"directory": "/data/out", "filename": "mom0.fits"})
    assert call_action.call_args_list[2].args == ("scripting.deleteJob", 5)


def test_save_relative_path_from_the_frontend(image, call_action, pwd, no_sleep):
    call_action.side_effect = [{"id": 5, "status": "running"}, done({"path": "out/mom0.fits"}), None]
    assert image.save("/out/mom0.fits") == "/out/mom0.fits"


def test_save_options(iquv, call_action, pwd, mock_property):
    mock_property("carta.image.Image")("depth", 20)
    call_action.return_value = {"id": 5, "status": "running"}
    region = Region(iquv.regions, 2)
    job = iquv.save(
        "cut.image",
        file_type=FileType.CASA,
        region=region,
        channels=range(10, 20),
        polarizations=[Pol.Q, Pol.V],
        rest_frequency=230.538e9,
        drop_degenerate_axes=True,
        overwrite=True,
        wait=False,
    )
    assert isinstance(job, ScriptingJob)
    assert started(call_action)[2] == {
        "directory": "/data",
        "filename": "cut.image",
        "fileType": "CASA",
        "regionId": 2,
        "channels": [10, 19, 1],
        "stokes": [1, 3, 2],
        "restFreq": 230.538e9,
        "dropDegenerateAxes": True,
        "overwrite": True,
    }


@pytest.mark.parametrize(
    "channels,expected", [((3, 7), [3, 7, 1]), (range(5), [0, 4, 1]), (range(19, 20), [19, 19, 1])]
)
def test_save_channels(cube, call_action, pwd, channels, expected):
    call_action.return_value = {"id": 5, "status": "running"}
    cube.save("a.fits", channels=channels, wait=False)
    assert started(call_action)[2]["channels"] == expected


@pytest.mark.parametrize("polarizations,expected", [([Pol.U], [2, 2, 1]), ([Pol.I, Pol.Q, Pol.U], [0, 2, 1])])
def test_save_polarizations(iquv, call_action, pwd, polarizations, expected):
    call_action.return_value = {"id": 5, "status": "running"}
    iquv.save("a.fits", polarizations=polarizations, wait=False)
    assert started(call_action)[2]["stokes"] == expected


@pytest.mark.parametrize(
    "polarizations,match",
    [
        ([Pol.U, Pol.Q], "order of the file"),
        ([Pol.I, Pol.Q, Pol.V], "same step"),
        ([Pol.PTOTAL], "computed"),
        ([True], "is not a member of"),
        (with_numpy(lambda np: [np.True_]), "is not a member of"),
    ],
)
def test_save_polarizations_which_cannot_be_saved(iquv, call_action, pwd, polarizations, match):
    with pytest.raises(CartaValidationFailed, match=match):
        iquv.save("a.fits", polarizations=polarizations)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"channels": (5, 2)},
        {"channels": (1,)},
        {"channels": (0, 9, 3)},
        {"channels": range(0, 10, 2)},
        {"channels": (10, 20)},
        {"channels": range(0)},
        {"channels": range(5, 0, -1)},
        {"file_type": FileType.HDF5},
        {"rest_frequency": 0},
        {"rest_frequency": "-1 GHz"},
        {"rest_frequency": "230 km/s"},
        {"polarizations": []},
        {"polarizations": [True]},
        {"channels": (True, True)},
        {"channels": (0, 1.5)},
        {"channels": (-1, 2)},
        {"channels": {3, 7}},
        {"channels": frozenset({3, 7})},
        {"polarizations": {Pol.I}},
        {"rest_frequency": float("nan")},
        {"rest_frequency": float("inf")},
        {"rest_frequency": True},
        {"rest_frequency": 10**400},
        {"overwrite": "yes"},
    ],
)
def test_save_invalid(cube, call_action, pwd, kwargs):
    with pytest.raises(CartaValidationFailed):
        cube.save("a.fits", **kwargs)
    call_action.assert_not_called()


@pytest.mark.parametrize(
    "path", ["", "out/", "/", ".", "..", "out/.", "out/..", "/data/out/..", "   ", "out/  ", " . "]
)
@pytest.mark.parametrize("overwrite", [False, True])
def test_save_needs_a_file_name(image, call_action, pwd, path, overwrite):
    with pytest.raises(CartaValidationFailed, match="no file name"):
        image.save(path, overwrite=overwrite)
    call_action.assert_not_called()


def test_save_numpy_numbers(cube, call_action, pwd):
    np = pytest.importorskip("numpy")
    call_action.return_value = {"id": 5, "status": "running"}
    cube.save("a.fits", channels=(np.int64(3), np.int32(7)), rest_frequency=np.float32(1.5e9), wait=False)
    settings = started(call_action)[2]
    assert settings["channels"] == [3, 7, 1] and type(settings["channels"][0]) is int
    assert type(settings["restFreq"]) is float


def test_save_region_of_another_session(image, call_action, pwd):
    other = Region(Image(Session(0, None), 0).regions, 3)
    with pytest.raises(CartaValidationFailed, match="another session"):
        image.save("a.fits", region=other)


def test_save_file_exists(image, call_action, pwd, no_sleep):
    failed = {
        "id": 5,
        "status": "failed",
        "progress": 0,
        "error": "a.fits exists",
        "code": "file_exists",
        "result": None,
    }
    call_action.side_effect = [{"id": 5, "status": "running"}, failed, None]
    with pytest.raises(CartaJobFailed) as e:
        image.save("a.fits")
    assert e.value.code == "file_exists"
    assert call_action.call_args_list[-1].args == ("scripting.deleteJob", 5)


def test_save_result_which_cannot_be_read(image, call_action, pwd, no_sleep):
    call_action.side_effect = [{"id": 5, "status": "running"}, done(None)]
    with pytest.raises(CartaBadResponse, match="saved file"):
        image.save("a.fits")


def test_save_cursor_region(image, call_action, pwd):
    with pytest.raises(CartaValidationFailed, match="cursor"):
        image.save("a.fits", region=Region(image.regions, 0))
    call_action.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"channels": {3, 7}}, {"polarizations": {Pol.Q, Pol.U}}])
def test_save_refuses_sets(iquv, call_action, pwd, mock_property, kwargs):
    mock_property("carta.image.Image")("depth", 20)
    with pytest.raises(CartaValidationFailed, match="A set has no order"):
        iquv.save("a.fits", **kwargs)
    call_action.assert_not_called()


@pytest.mark.parametrize("value", ["230.538 GHz", "230538 MHz", 230.538e9])
def test_save_rest_frequency_with_a_unit(cube, call_action, pwd, value):
    call_action.return_value = {"id": 5, "status": "running"}
    cube.save("a.fits", rest_frequency=value, wait=False)
    assert call_action.call_args.args[2]["restFreq"] == pytest.approx(230.538e9)


def test_save_with_a_range_of_channels(cube, call_action, pwd):
    call_action.return_value = {"id": 5, "status": "running"}
    cube.save("a.fits", channels=range(2, 5), wait=False)
    assert call_action.call_args.args[2]["channels"] == [2, 4, 1]
