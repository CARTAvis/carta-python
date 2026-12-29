import pytest

from carta.constants import (
    JobStatus,
    Moment as M,
    MomentMask as MM,
    RegionType as RT,
    SpectralSystem as SS,
    SpectralType as ST,
    SpectralUnit as SU,
    Polarization as Pol,
)
from carta.generation import (
    GenerationJob,
    MomentImages,
    MomentSettings,
    PvImages,
    PvSettings,
    channel_settings,
)
from carta.jobs import Job
from carta.image import Image
from carta.region import Region
from carta.session import Session
from carta.util import (
    CartaActionFailed,
    CartaBadResponse,
    CartaJobCancelled,
    CartaJobFailed,
    CartaJobTimeout,
    CartaTimeout,
    CartaValidationFailed,
)

# FIXTURES


@pytest.fixture
def moments(image):
    return MomentImages(image)


@pytest.fixture(autouse=True)
def depth(mocker):
    """The test images have 40 channels, so that channel ranges can be checked."""
    return mocker.patch("carta.image.Image.depth", new_callable=mocker.PropertyMock, return_value=40)


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def region(image, mocker):
    def func(region_type, region_id=3, owner=None):
        region = Region(image.regions if owner is None else owner.regions, region_id)
        mocker.patch.object(Region, "region_type", new_callable=mocker.PropertyMock, return_value=region_type)
        return region

    return func


def job_states(*states):
    """Return the states of a job that the frontend returns in turn."""
    return [{"status": "running", "progress": 0, "result": {"images": [], "isImageBusy": False}}, *states]


# TESTS


@pytest.mark.parametrize(
    "args,expected",
    [
        ([None, None, None, None, None], {}),
        ([None, None, None, None, (2, 7)], {"channels": {"min": 2, "max": 7}}),
        ([(1.5, 2.5), None, None, None, None], {"spectralRange": {"min": 1.5, "max": 2.5}}),
        ([(-10, 20), ST.VRAD, None, None, None], {"spectralRange": {"min": -10, "max": 20, "type": ST.VRAD}}),
        (
            [(-10, 20), ST.VRAD, SU.MS, SS.BARY, None],
            {"spectralRange": {"min": -10, "max": 20, "type": ST.VRAD, "unit": SU.MS, "system": SS.BARY}},
        ),
        ([(230.5, 230.6), None, SU.GHZ, None, None], {"spectralRange": {"min": 230.5, "max": 230.6, "unit": SU.GHZ}}),
    ],
)
def test_channel_settings(args, expected):
    assert channel_settings(*args) == expected


@pytest.mark.parametrize(
    "args,message",
    [
        ([(1, 2), None, None, None, (1, 2)], "not both"),
        ([None, ST.VRAD, None, None, None], "needs a spectral range"),
        ([(1, 2), ST.VRAD, SU.GHZ, None, None], "GHz is not a unit of the spectral type VRAD"),
    ],
)
def test_channel_settings_invalid(args, message):
    with pytest.raises(CartaValidationFailed) as e:
        channel_settings(*args)
    assert message in str(e.value)


def test_generate_over_whole_image(moments, session_call_action):
    session_call_action.return_value = {"id": 4, "status": "running"}
    job = moments.generate([M.INTEGRATED, M.MAX], wait=False)
    session_call_action.assert_called_with(
        "scripting.startMoments",
        0,
        {"moments": [M.INTEGRATED, M.MAX], "mask": MM.NONE, "keep": True},
        response_expected=True,
    )
    assert isinstance(job, GenerationJob) and isinstance(job, Job)
    assert job.job_id == 4


def test_generate_accepts_a_set_of_moments(moments, session_call_action):
    session_call_action.return_value = {"id": 4, "status": "running"}
    moments.generate({M.MAX, M.INTEGRATED}, wait=False)
    session_call_action.assert_called_with(
        "scripting.startMoments",
        0,
        {"moments": [M.INTEGRATED, M.MAX], "mask": MM.NONE, "keep": True},
        response_expected=True,
    )


def test_generate_refuses_a_string(moments, session_call_action):
    with pytest.raises(CartaValidationFailed, match="is a string"):
        moments.generate("MAX", wait=False)
    session_call_action.assert_not_called()


def test_generate_with_all_settings(moments, session_call_action, region):
    session_call_action.return_value = {"id": 5, "status": "running"}
    moments.generate(
        [M.WEIGHTED_COORD],
        region=region(RT.ELLIPSE, 7),
        spectral_range=(-10, 20),
        spectral_type=ST.VRAD,
        mask=MM.INCLUDE,
        pixel_range=(0.01, 1),
        keep=False,
        wait=False,
    )
    session_call_action.assert_called_with(
        "scripting.startMoments",
        0,
        {
            "moments": [M.WEIGHTED_COORD],
            "mask": MM.INCLUDE,
            "keep": False,
            "regionId": 7,
            "pixelRange": {"min": 0.01, "max": 1},
            "spectralRange": {"min": -10, "max": 20, "type": ST.VRAD},
        },
        response_expected=True,
    )


@pytest.mark.parametrize("region_type", [RT.LINE, RT.POINT, RT.ANNRECTANGLE])
def test_generate_needs_closed_region(moments, session_call_action, region, region_type):
    with pytest.raises(CartaValidationFailed) as e:
        moments.generate([M.MAX], region=region(region_type))
    assert "rectangle, ellipse, annulus or polygon region" in str(e.value)
    session_call_action.assert_not_called()


def test_generate_with_region_of_matched_image(moments, session, session_call_action, region):
    """A spatially matched image shares the regions of its spatial reference, so the frontend checks the region."""
    moments.generate([M.MAX], region=region(RT.RECTANGLE, 5, owner=Image(session, 1)), wait=False)
    assert session_call_action.call_args.args[2]["regionId"] == 5


def test_generate_needs_region_of_same_session(moments, session_call_action, region):
    other_session = Session(0, None)
    with pytest.raises(CartaValidationFailed) as e:
        moments.generate([M.MAX], region=region(RT.RECTANGLE, owner=Image(other_session, 0)))
    assert "belongs to another session" in str(e.value)
    session_call_action.assert_not_called()


def test_generate_sends_keep_as_boolean(moments, session_call_action):
    np = pytest.importorskip("numpy")
    moments.generate([M.MAX], keep=np.False_, wait=False)
    assert session_call_action.call_args.args[2]["keep"] is False


def test_generate_refuses_a_number_for_keep(moments, session_call_action):
    with pytest.raises(CartaValidationFailed, match="is not a boolean"):
        moments.generate([M.MAX], keep=0, wait=False)
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"moments": []},
        {"moments": [13]},
        {"moments": [M.MAX], "mask": MM.INCLUDE},
        {"moments": [M.MAX], "pixel_range": (0, 1)},
        {"moments": [M.MAX], "channels": (-1, 2)},
        {"moments": [M.MAX], "channels": (1, 2, 3)},
        {"moments": [M.MAX], "spectral_range": (1, 2), "channels": (1, 2)},
        {"moments": [M.MAX], "spectral_range": (1, 2), "spectral_type": ST.CHANNEL},
        {"moments": [M.MAX], "spectral_range": (1, 2), "spectral_type": ST.NATIVE},
        {"moments": [M.MAX], "spectral_range": (1, 2), "spectral_unit": SU.M_SQUARE},
        {"moments": [M.MAX], "spectral_range": (1, 2), "spectral_unit": SU.ANGSTROM_SQUARE},
    ],
)
def test_generate_invalid(moments, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        moments.generate(**kwargs)
    session_call_action.assert_not_called()


def test_images_leaves_out_closed_images(moments, image, session, mocker):
    get_value = mocker.patch.object(image, "get_value", return_value=[3, 4, 5])
    session_get_value = mocker.patch.object(session, "get_value", return_value=[0, 3, 5])
    images = moments.images()
    get_value.assert_called_with("momentImages", return_path="frameInfo.fileId")
    session_get_value.assert_called_with("frames", return_path="frameInfo.fileId")
    assert [i.image_id for i in images] == [3, 5]


def test_close_all(moments, image, session, mocker):
    mocker.patch.object(image, "get_value", return_value=[3, 4])
    mocker.patch.object(session, "get_value", return_value=[0, 3, 4])
    close = mocker.patch.object(Image, "close")
    moments.close_all()
    assert close.call_count == 2


def moment_job(session, job_id=2):
    return GenerationJob(session, job_id, "moment images", lambda images: images, MomentSettings)


def pv_job(session, job_id=2):
    return GenerationJob(session, job_id, "PV image", lambda images: images, PvSettings)


def test_job_state(session, session_call_action):
    job = moment_job(session)
    session_call_action.return_value = {
        "status": "failed",
        "progress": 0,
        "result": {"images": [], "isImageBusy": False},
        "error": "the image was closed",
    }
    assert job.status == JobStatus.FAILED
    assert job.progress == 0
    assert job.error == "the image was closed"
    session_call_action.assert_called_with("scripting.getJob", 2, response_expected=True)


def ended(status="cancelled", busy=False):
    return {"status": status, "progress": 0, "result": {"images": [], "isImageBusy": busy}}


def unknown_job(job_id=2):
    message = f"There is no job with the ID {job_id}"
    return CartaActionFailed(f"failed: {message}", frontend_message=message, code="ERROR_NOT_FOUND")


def test_job_cancel_waits_until_image_is_free(session, session_call_action, mocker):
    sleep = mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [None, ended(busy=True), ended(busy=True), ended()]
    moment_job(session).cancel()
    assert session_call_action.call_args_list == [
        mocker.call("scripting.cancelJob", 2),
        *[mocker.call("scripting.getJob", 2, response_expected=True)] * 3,
    ]
    assert sleep.call_count == 2


def test_job_cancel_then_generate(moments, session_call_action, mocker):
    """A new job can start on the image as soon as cancel() returns."""
    mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [{"id": 4}, None, ended(busy=True), ended(), {"id": 5}]
    moments.generate([M.MAX], wait=False).cancel()
    assert moments.generate([M.MAX], wait=False).job_id == 5
    assert [c.args[0] for c in session_call_action.call_args_list] == [
        "scripting.startMoments",
        "scripting.cancelJob",
        "scripting.getJob",
        "scripting.getJob",
        "scripting.startMoments",
    ]


@pytest.mark.parametrize("status", ["done", "failed", "cancelled"])
def test_job_cancel_after_the_job_ended(session, session_call_action, status):
    """Nothing is sent once the job is known to have ended and its image is free."""
    session_call_action.return_value = ended(status)
    job = moment_job(session)
    assert job.finished
    job.cancel()
    session_call_action.assert_called_once_with("scripting.getJob", 2, response_expected=True)


def test_job_cancel_after_the_job_ended_still_waits_for_the_image(session, session_call_action, mocker):
    """The job keeps its last state once it has ended, but the image can still have been busy then, so the frontend is asked."""
    mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [ended(busy=True), ended(busy=True), ended()]
    job = moment_job(session)
    assert job.status is JobStatus.CANCELLED
    job.cancel()
    # The job is not cancelled again.
    assert [c.args[0] for c in session_call_action.call_args_list] == ["scripting.getJob"] * 3


def test_job_cancel_of_a_job_which_the_frontend_has_removed(session, session_call_action, mocker):
    """The frontend removes the oldest ended jobs, so such a job has ended."""
    sleep = mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [unknown_job()]
    moment_job(session).cancel()
    session_call_action.assert_called_once_with("scripting.cancelJob", 2)
    sleep.assert_not_called()


def test_job_cancel_when_the_frontend_removes_the_job_while_waiting(session, session_call_action, mocker):
    mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [ended(busy=True), unknown_job()]
    job = moment_job(session)
    assert job.finished
    job.cancel()
    assert [c.args[0] for c in session_call_action.call_args_list] == ["scripting.getJob"] * 2


def test_job_cancel_raises_other_errors(session, session_call_action):
    session_call_action.side_effect = [CartaActionFailed("failed: no connection", frontend_message="no connection")]
    with pytest.raises(CartaActionFailed, match="no connection"):
        moment_job(session).cancel()


def test_job_cancel_without_image_busy_in_the_result(session, session_call_action, mocker):
    """A frontend which does not say whether the image is busy is not waited for."""
    sleep = mocker.patch("carta.generation.time.sleep")
    session_call_action.side_effect = [None, {"status": "cancelled", "progress": 0, "result": {"images": []}}]
    moment_job(session).cancel()
    sleep.assert_not_called()
    assert session_call_action.call_count == 2


def test_job_cancel_timeout(session, session_call_action, mocker):
    mocker.patch("carta.generation.time.sleep")
    mocker.patch("carta.generation.time.monotonic", side_effect=[0, 1, 6])
    session_call_action.side_effect = [None, ended(busy=True), ended(busy=True)]
    with pytest.raises(CartaTimeout, match="still busy after 5 seconds"):
        moment_job(session).cancel(timeout=5)


@pytest.mark.parametrize("timeout", [0, -1])
def test_job_cancel_invalid_timeout(session, session_call_action, timeout):
    with pytest.raises(CartaValidationFailed):
        moment_job(session).cancel(timeout=timeout)
    session_call_action.assert_not_called()


def test_generate_waits_for_the_images(moments, session_call_action, mocker):
    sleep = mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [
        {"id": 4},
        *job_states(
            {
                "status": "done",
                "progress": 1,
                "result": {"images": [{"fileId": 3, "moment": 1}, {"fileId": 4, "moment": 9}], "isImageBusy": False},
            }
        ),
    ]
    images = moments.generate([M.INTEGRATED, M.MAX])
    sleep.assert_called_once()
    assert list(images) == [M.INTEGRATED, M.MAX]
    assert all(isinstance(i, Image) for i in images.values())
    assert [i.image_id for i in images.values()] == [3, 4]
    assert session_call_action.call_args.args == ("scripting.getJob", 4)


def test_job_wait_returns_the_moment_images(moments, session_call_action, mocker):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.return_value = {"id": 4, "status": "running"}
    job = moments.generate([M.MAX], wait=False)
    session_call_action.return_value = None
    session_call_action.side_effect = job_states(
        {"status": "done", "progress": 1, "result": {"images": [{"fileId": 9, "moment": 9}], "isImageBusy": False}}
    )
    assert job.wait(timeout=5)[M.MAX].image_id == 9
    # The result is kept once the job is done.
    assert job.result()[M.MAX].image_id == 9


@pytest.mark.parametrize(
    "state,error,message",
    [
        (
            {
                "status": "failed",
                "progress": 0,
                "result": {"images": [], "isImageBusy": False},
                "error": "the region was deleted",
            },
            CartaJobFailed,
            "failed: the region was deleted.",
        ),
        (
            {"status": "cancelled", "progress": 0, "result": {"images": [], "isImageBusy": False}},
            CartaJobCancelled,
            "was cancelled.",
        ),
    ],
)
def test_generate_raises_when_the_job_ends_without_images(moments, session_call_action, mocker, state, error, message):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [{"id": 4}, *job_states(state)]
    with pytest.raises(error) as e:
        moments.generate([M.MAX])
    assert str(e.value) == f"The moment images job 4 {message}"
    assert e.value.job.job_id == 4


def test_generate_timeout(moments, session_call_action, mocker):
    mocker.patch("carta.jobs.time.sleep")
    mocker.patch("carta.jobs.time.monotonic", side_effect=[0, 1, 6])
    running = {"status": "running", "progress": 0.5, "result": {"images": [], "isImageBusy": False}}
    session_call_action.side_effect = [{"id": 4}, running, running]
    with pytest.raises(CartaJobTimeout, match="still running after 5 seconds") as e:
        moments.generate([M.MAX], timeout=5)
    assert e.value.job.job_id == 4
    # The job is not cancelled.
    assert all(c.args[0] != "scripting.cancelJob" for c in session_call_action.call_args_list)


@pytest.mark.parametrize("kwargs", [{"timeout": 0}, {"timeout": -1}, {"wait": "yes"}])
def test_generate_invalid_wait(moments, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        moments.generate([M.MAX], **kwargs)
    session_call_action.assert_not_called()


def test_generate_asks_for_each_moment_once(moments, session_call_action):
    moments.generate([M.MAX, M.INTEGRATED, M.MAX], wait=False)
    assert session_call_action.call_args.args[2]["moments"] == [M.MAX, M.INTEGRATED]


@pytest.mark.parametrize(
    "state,message",
    [
        (
            {"status": "done", "progress": 1, "result": {"images": [{"fileId": 3}], "isImageBusy": False}},
            "could not tell which moment",
        ),
        ({"status": "paused", "progress": 0, "result": {"images": [], "isImageBusy": False}}, "unknown status"),
        (
            {
                "status": "done",
                "progress": 1,
                "result": {"images": [{"fileId": 3, "moment": 99}], "isImageBusy": False},
            },
            "new images that cannot be read",
        ),
        (
            {"status": "done", "progress": 1, "result": {"images": [{"moment": 9}], "isImageBusy": False}},
            "new images that cannot be read",
        ),
        (
            {"status": "done", "progress": 1, "result": {"images": [3], "isImageBusy": False}},
            "new images that cannot be read",
        ),
    ],
)
def test_generate_bad_response(moments, session_call_action, mocker, state, message):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [{"id": 4}, *job_states(state)]
    with pytest.raises(CartaBadResponse) as e:
        moments.generate([M.MAX])
    assert message in str(e.value)


# PV IMAGES


@pytest.fixture
def pv(image):
    return PvImages(image)


def test_pv_generate(pv, session_call_action, region):
    session_call_action.return_value = {"id": 6, "status": "running"}
    job = pv.generate(region(RT.POLYLINE, 8), width=3, channels=(2, 20), reverse=True, keep=False, wait=False)
    session_call_action.assert_called_with(
        "scripting.startPv",
        0,
        {"regionId": 8, "keep": False, "width": 3, "reverse": True, "channels": {"min": 2, "max": 20}},
        response_expected=True,
    )
    assert isinstance(job, GenerationJob)
    assert job.job_id == 6


def test_pv_generate_defaults_and_spectral_range(pv, session_call_action, region):
    pv.generate(region(RT.LINE), spectral_range=(230.51, 230.57), spectral_unit=SU.GHZ, wait=False)
    session_call_action.assert_called_with(
        "scripting.startPv",
        0,
        {"regionId": 3, "keep": True, "spectralRange": {"min": 230.51, "max": 230.57, "unit": SU.GHZ}},
        response_expected=True,
    )


@pytest.mark.parametrize("region_type", [RT.RECTANGLE, RT.ANNLINE, RT.POINT])
def test_pv_generate_needs_line_region(pv, session_call_action, region, region_type):
    with pytest.raises(CartaValidationFailed) as e:
        pv.generate(region(region_type))
    assert "line or polyline region" in str(e.value)
    session_call_action.assert_not_called()


@pytest.mark.parametrize("width", [0, 21, 1.5])
def test_pv_generate_invalid_width(pv, session_call_action, region, width):
    with pytest.raises(CartaValidationFailed):
        pv.generate(region(RT.LINE), width=width)
    session_call_action.assert_not_called()


def test_pv_images(pv, image, session, mocker):
    get_value = mocker.patch.object(image, "get_value", return_value=[7, 8])
    mocker.patch.object(session, "get_value", return_value=[0, 8])
    assert [i.image_id for i in pv.images()] == [8]
    get_value.assert_called_with("pvImages", return_path="frameInfo.fileId")


@pytest.mark.parametrize(
    "images,expected",
    [
        ([{"fileId": 9}], 9),
        ([], None),
    ],
)
def test_pv_generate_waits_for_the_image(pv, session_call_action, region, mocker, images, expected):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [
        {"id": 6},
        *job_states({"status": "done", "progress": 1, "result": {"images": images}}),
    ]
    result = pv.generate(region(RT.LINE))
    assert (result.image_id if result else None) == expected
    if result is not None:
        assert isinstance(result, Image)


@pytest.mark.parametrize("images", [[{"id": 9}], [9]])
def test_pv_generate_with_an_image_that_cannot_be_read(pv, session_call_action, region, mocker, images):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [
        {"id": 6},
        *job_states({"status": "done", "progress": 1, "result": {"images": images, "isImageBusy": False}}),
    ]
    with pytest.raises(CartaBadResponse, match="new image that cannot be read"):
        pv.generate(region(RT.LINE))


@pytest.mark.parametrize(
    "state,error,message",
    [
        ({**ended("failed"), "error": "the region was deleted"}, CartaJobFailed, "failed: the region was deleted."),
        (ended("cancelled"), CartaJobCancelled, "was cancelled."),
    ],
)
def test_pv_generate_raises_when_the_job_ends_without_an_image(
    pv, session_call_action, region, mocker, state, error, message
):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [{"id": 6}, *job_states(state)]
    with pytest.raises(error) as e:
        pv.generate(region(RT.LINE))
    assert str(e.value) == f"The PV image job 6 {message}"
    assert e.value.job.job_id == 6


def test_pv_generate_with_region_of_matched_image(pv, session, session_call_action, region):
    pv.generate(region(RT.LINE, 5, owner=Image(session, 1)), wait=False)
    assert session_call_action.call_args.args[2]["regionId"] == 5


def test_pv_generate_needs_region_of_same_session(pv, session_call_action, region):
    with pytest.raises(CartaValidationFailed) as e:
        pv.generate(region(RT.LINE, owner=Image(Session(0, None), 0)))
    assert "belongs to another session" in str(e.value)
    session_call_action.assert_not_called()


def test_pv_generate_leaves_defaults_to_the_frontend(pv, session_call_action, region):
    pv.generate(region(RT.LINE, 4), wait=False)
    session_call_action.assert_called_with(
        "scripting.startPv", 0, {"regionId": 4, "keep": True}, response_expected=True
    )


MOMENT_REQUEST = {
    "regionId": -1,
    "moments": [0, 9],
    "channelRange": {"min": 2, "max": 9},
    "mask": 0,
    "pixelRange": {"min": 0, "max": 0},
    "keep": False,
    "stokes": "Q",
    "restFreq": 2.3e11,
}


@pytest.mark.parametrize(
    "make_job,request_,expected",
    [
        (
            moment_job,
            MOMENT_REQUEST,
            MomentSettings(
                region_id=None,
                moments=(M.MEAN, M.MAX),
                channels=(2, 9),
                mask=MM.NONE,
                pixel_range=None,
                keep=False,
                polarization=Pol.Q,
                rest_frequency=2.3e11,
            ),
        ),
        (
            moment_job,
            {
                **MOMENT_REQUEST,
                "regionId": 5,
                "mask": 1,
                "pixelRange": {"min": 0.5, "max": 2.5},
                "keep": True,
                "stokes": None,
                "restFreq": None,
            },
            MomentSettings(
                region_id=5, moments=(M.MEAN, M.MAX), channels=(2, 9), mask=MM(1), pixel_range=(0.5, 2.5), keep=True
            ),
        ),
        (
            pv_job,
            {"regionId": 4, "width": 3, "channelRange": None, "reverse": False, "keep": True, "stokes": None},
            PvSettings(region_id=4, width=3, channels=None, reverse=False, keep=True),
        ),
        (
            pv_job,
            {
                "regionId": 4,
                "width": 5,
                "channelRange": {"min": 1, "max": 6},
                "reverse": True,
                "keep": False,
                "stokes": "I",
            },
            PvSettings(region_id=4, width=5, channels=(1, 6), reverse=True, keep=False, polarization=Pol.I),
        ),
    ],
)
def test_job_settings(session, session_call_action, make_job, request_, expected):
    session_call_action.return_value = {
        "status": "running",
        "progress": 0,
        "result": {"images": [], "isImageBusy": False},
        "settings": request_,
    }

    settings = make_job(session).settings

    assert settings == expected
    assert type(settings) is type(expected)
    session_call_action.assert_called_with("scripting.getJob", 2, response_expected=True)


def test_job_settings_values_are_wrapper_types(session, session_call_action):
    session_call_action.return_value = {
        "status": "done",
        "progress": 1,
        "result": {"images": [], "isImageBusy": False},
        "settings": MOMENT_REQUEST,
    }

    settings = moment_job(session).settings

    assert all(isinstance(m, M) for m in settings.moments)
    assert isinstance(settings.mask, MM)
    with pytest.raises(AttributeError):
        settings.keep = True


@pytest.mark.parametrize("make_job", [moment_job, pv_job])
def test_job_settings_without_request(session, session_call_action, make_job):
    session_call_action.return_value = {
        "status": "running",
        "progress": 0,
        "result": {"images": [], "isImageBusy": False},
    }
    assert make_job(session).settings is None


@pytest.mark.parametrize(
    "make_job,request_",
    [
        (moment_job, {**MOMENT_REQUEST, "moments": [99]}),
        (moment_job, {key: value for key, value in MOMENT_REQUEST.items() if key != "channelRange"}),
        (pv_job, {"regionId": 4, "width": 3, "channelRange": {"min": 1}, "reverse": False, "keep": True}),
        (pv_job, ["not", "a", "dict"]),
    ],
)
def test_job_settings_that_cannot_be_read(session, session_call_action, make_job, request_):
    session_call_action.return_value = {
        "status": "running",
        "progress": 0,
        "result": {"images": [], "isImageBusy": False},
        "settings": request_,
    }

    with pytest.raises(CartaBadResponse, match="job settings that cannot be read"):
        make_job(session).settings


def test_pv_generate_sends_booleans(pv, session_call_action, region):
    np = pytest.importorskip("numpy")
    pv.generate(region(RT.LINE), reverse=np.True_, keep=np.False_, wait=False)
    settings = session_call_action.call_args.args[2]
    assert settings["reverse"] is True
    assert settings["keep"] is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"spectral_range": (1, 2), "spectral_type": ST.CHANNEL},
        {"spectral_range": (1, 2), "spectral_type": ST.NATIVE},
        {"spectral_range": (1, 2), "spectral_unit": SU.M_SQUARE},
        {"spectral_range": (1, 2), "spectral_unit": SU.ANGSTROM_SQUARE},
        {"timeout": 0},
        {"wait": "no"},
    ],
)
def test_pv_generate_invalid_settings(pv, session_call_action, region, kwargs):
    with pytest.raises(CartaValidationFailed):
        pv.generate(region(RT.LINE), **kwargs)
    session_call_action.assert_not_called()


@pytest.mark.parametrize("response", [None, 4, {"status": "running"}])
def test_generate_without_a_job_id(moments, session_call_action, response):
    session_call_action.return_value = response
    with pytest.raises(CartaBadResponse, match="did not return the ID of the new job"):
        moments.generate([M.MAX], wait=False)


def test_generate_with_a_result_that_cannot_be_read(moments, session_call_action, mocker):
    mocker.patch("carta.jobs.time.sleep")
    session_call_action.side_effect = [{"id": 4}, {"status": "done", "progress": 1, "result": ["not", "a", "dict"]}]
    with pytest.raises(CartaBadResponse, match="job result that cannot be read"):
        moments.generate([M.MAX])


@pytest.mark.parametrize("channels,expected", [(range(2, 6), (2, 5)), ((3, 7), (3, 7)), ([0, 39], (0, 39))])
def test_moment_channels(moments, session_call_action, channels, expected):
    session_call_action.return_value = {"id": 6, "status": "running"}
    moments.generate([M.MAX], channels=channels, wait=False)
    first, last = expected
    assert session_call_action.call_args.args[2]["channels"] == {"min": first, "max": last}


@pytest.mark.parametrize("channels", [(7, 3), (0, 40), range(3, 3), range(0, 10, 2), (True, 2)])
def test_channels_which_are_not_a_range_of_the_image(moments, pv, session_call_action, region, channels):
    with pytest.raises(CartaValidationFailed):
        moments.generate([M.MAX], channels=channels, wait=False)
    with pytest.raises(CartaValidationFailed):
        pv.generate(region(RT.LINE, 8), channels=channels, wait=False)
    with pytest.raises(CartaValidationFailed):
        pv.preview(region(RT.LINE, 8), channels=channels)
    session_call_action.assert_not_called()


def test_failed_moments(session, session_call_action):
    failed = [{"moment": 1, "error": "The image has no rest frequency.", "code": "ERROR_UNSUPPORTED"}]
    session_call_action.return_value = {**ended("done"), "result": {"images": [], "failedMoments": failed}}
    assert moment_job(session).failed_moments == {M.INTEGRATED: "The image has no rest frequency."}
    session_call_action.return_value = ended("done")
    assert pv_job(session).failed_moments == {}
    session_call_action.return_value = {**ended("done"), "result": {"failedMoments": [{"moment": 99}]}}
    with pytest.raises(CartaBadResponse):
        moment_job(session).failed_moments


def test_generate_from_another_polarization(moments, pv, session_call_action, region):
    session_call_action.return_value = {"id": 4}
    moments.generate([M.MAX], polarization=Pol.U, wait=False)
    assert session_call_action.call_args.args[2]["stokes"] == "U"
    pv.generate(region(RT.LINE), polarization=Pol.PTOTAL, wait=False)
    assert session_call_action.call_args.args[2]["stokes"] == "Ptotal"
    pv.preview(region(RT.LINE), polarization=Pol.V, wait=False)
    assert session_call_action.call_args.args[2]["stokes"] == "V"
