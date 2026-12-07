import itertools

import pytest

from carta.constants import RegionType
from carta.generation import PvPreview
from carta.jobs import ScriptingJob
from carta.region import Region
from carta.util import (
    CartaActionFailed,
    CartaBadResponse,
    CartaTimeout,
    CartaUnsupportedVersion,
    CartaValidationFailed,
)


@pytest.fixture(autouse=True)
def depth(mocker):
    """The test images have 40 channels, so that channel ranges can be checked."""
    return mocker.patch("carta.image.Image.depth", new_callable=mocker.PropertyMock, return_value=40)


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")
    mocker.patch("carta.generation.time.sleep")


def make_region(image, mocker, region_id, region_type):
    """A region of a type. Regions which were not made by this function are rectangles."""
    types = getattr(Region, "_test_types", None)
    if types is None:
        types = {}
        mocker.patch.object(Region, "_test_types", types, create=True)
        mocker.patch.object(Region, "region_type", property(lambda r: types.get(r.region_id, RegionType.RECTANGLE)))
    types[region_id] = region_type
    return Region(image.regions, region_id)


DESCRIPTION = {
    "previewId": 5,
    "fileId": 0,
    "regionId": 3,
    "isRunning": True,
    "isUpdating": False,
    "width": 41,
    "height": 16,
    "settings": {},
}


def done(result):
    return {"id": 7, "status": "done", "progress": 1, "error": None, "code": None, "result": result}


def test_preview(image, session_call_action, mocker, no_sleep):
    line = make_region(image, mocker, 3, RegionType.LINE)
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(DESCRIPTION), None]
    preview = image.pv.preview(line, width=5, channels=(2, 9), reverse=True, xy_rebin=2, z_rebin=3)
    assert session_call_action.call_args_list[0].args == (
        "scripting.startPvPreview",
        0,
        {"regionId": 3, "xyRebin": 2, "zRebin": 3, "width": 5, "reverse": True, "channels": {"min": 2, "max": 9}},
    )
    assert preview == PvPreview(image.session, 5) and repr(preview) == "PvPreview(preview_id=5)"
    assert hash(preview) == hash(PvPreview(image.session, 5))
    assert preview.__eq__(5) is NotImplemented and preview != 5


def test_preview_limited_by_a_rectangle(image, session_call_action, mocker):
    line = make_region(image, mocker, 3, RegionType.LINE)
    box = Region(image.regions, 4)
    session_call_action.return_value = {"id": 7, "status": "running"}
    assert isinstance(image.pv.preview(line, region=box, wait=False), ScriptingJob)
    assert session_call_action.call_args.args[2] == {"regionId": 3, "xyRebin": 1, "zRebin": 1, "previewRegionId": 4}


def test_preview_needs_a_line(image, session_call_action, mocker):
    box = make_region(image, mocker, 3, RegionType.RECTANGLE)
    with pytest.raises(CartaValidationFailed, match="line or polyline"):
        image.pv.preview(box)
    session_call_action.assert_not_called()


def test_preview_region_must_be_a_rectangle(image, session_call_action, mocker):
    line = make_region(image, mocker, 3, RegionType.LINE)
    with pytest.raises(CartaValidationFailed, match="rectangle"):
        image.pv.preview(line, region=make_region(image, mocker, 4, RegionType.ELLIPSE))
    session_call_action.assert_not_called()


@pytest.mark.parametrize("kwargs", [{"xy_rebin": 0}, {"z_rebin": 1.5}, {"width": 0}])
def test_preview_invalid(image, session_call_action, mocker, kwargs):
    line = make_region(image, mocker, 3, RegionType.LINE)
    with pytest.raises(CartaValidationFailed):
        image.pv.preview(line, **kwargs)
    session_call_action.assert_not_called()


def test_preview_result_that_cannot_be_read(image, session_call_action, mocker, no_sleep):
    line = make_region(image, mocker, 3, RegionType.LINE)
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done({}), None]
    with pytest.raises(CartaBadResponse):
        image.pv.preview(line)


def test_previews_of_an_image(image, session_call_action):
    session_call_action.return_value = [DESCRIPTION, dict(DESCRIPTION, previewId=6, fileId=1)]
    assert image.pv.previews() == [PvPreview(image.session, 5)]
    assert session_call_action.call_args.args == ("scripting.listPvPreviews",)


@pytest.mark.parametrize("result", [None, [{"fileId": 0}], [{"previewId": 5}], [{"previewId": "x", "fileId": 0}]])
def test_previews_that_cannot_be_read(image, session_call_action, result):
    session_call_action.return_value = result
    with pytest.raises(CartaBadResponse):
        image.pv.previews()


def test_preview_state(session, session_call_action):
    preview = PvPreview(session, 5)
    session_call_action.return_value = DESCRIPTION
    assert preview.is_running and preview.size == (41, 16)
    assert session_call_action.call_args.args == ("scripting.getPvPreview", 5)
    session_call_action.return_value = dict(DESCRIPTION, width=None, height=None, isRunning=False)
    assert preview.size is None and not preview.is_running


def test_update_count(session, session_call_action):
    session_call_action.return_value = dict(DESCRIPTION, updateCount=3)
    assert PvPreview(session, 5).update_count == 3
    session_call_action.return_value = DESCRIPTION
    assert PvPreview(session, 5).update_count is None


def unknown_preview():
    message = "[unknown_preview] There is no PV preview with the ID 5"
    return CartaActionFailed(f"failed: {message}", frontend_message=message, code="unknown_preview")


def test_stopped_preview_is_not_running(session, session_call_action):
    session_call_action.side_effect = unknown_preview()
    assert not PvPreview(session, 5).is_running
    session_call_action.side_effect = CartaActionFailed("[other] failed")
    with pytest.raises(CartaActionFailed):
        PvPreview(session, 5).is_running


def test_preview_as_a_context_manager(session, session_call_action):
    with PvPreview(session, 5) as preview:
        assert isinstance(preview, PvPreview)
    assert session_call_action.call_args.args == ("scripting.stopPvPreview", 5)
    session_call_action.side_effect = unknown_preview()
    with PvPreview(session, 5):
        pass
    session_call_action.side_effect = CartaActionFailed("[other] failed")
    with pytest.raises(CartaActionFailed), PvPreview(session, 5):
        pass
    # Only the code counts, not the message.
    session_call_action.side_effect = CartaActionFailed(
        "failed: [unknown_preview] gone", frontend_message="[unknown_preview] gone", code="other"
    )
    with pytest.raises(CartaActionFailed), PvPreview(session, 5):
        pass


def test_wait_for_update(session, session_call_action, no_sleep, mocker):
    session_call_action.side_effect = [dict(DESCRIPTION, isUpdating=True), DESCRIPTION]
    PvPreview(session, 5).wait_for_update()
    assert session_call_action.call_count == 2
    session_call_action.side_effect = None
    session_call_action.return_value = dict(DESCRIPTION, isUpdating=True)
    mocker.patch("carta.generation.time.monotonic", side_effect=itertools.count())
    with pytest.raises(CartaTimeout):
        PvPreview(session, 5).wait_for_update(timeout=1)


def test_wait_for_update_after_a_count(session, session_call_action, no_sleep):
    session_call_action.side_effect = [
        dict(DESCRIPTION, updateCount=1),
        dict(DESCRIPTION, isUpdating=True, updateCount=1),
        dict(DESCRIPTION, isUpdating=True, updateCount=2),
        dict(DESCRIPTION, updateCount=2),
    ]
    PvPreview(session, 5).wait_for_update(after=1)
    assert session_call_action.call_count == 4


def test_wait_for_update_after_a_count_on_an_older_frontend(session, session_call_action):
    session_call_action.return_value = DESCRIPTION
    with pytest.raises(CartaUnsupportedVersion):
        PvPreview(session, 5).wait_for_update(after=1)


def test_wait_for_update_of_a_preview_which_is_not_running(session, session_call_action):
    session_call_action.return_value = dict(DESCRIPTION, isRunning=False)
    with pytest.raises(CartaActionFailed, match="not running"):
        PvPreview(session, 5).wait_for_update()
    session_call_action.side_effect = CartaActionFailed(
        "[unknown_preview] PV preview 5 was stopped", code="unknown_preview"
    )
    with pytest.raises(CartaActionFailed, match="unknown_preview"):
        PvPreview(session, 5).wait_for_update()


def test_wait_for_update_of_a_preview_which_is_starting(session, session_call_action, no_sleep):
    starting = dict(DESCRIPTION, isRunning=False, isUpdating=True, width=None, height=None, updateCount=0)
    session_call_action.side_effect = [starting, starting, dict(DESCRIPTION, updateCount=1)]
    PvPreview(session, 5).wait_for_update()
    assert session_call_action.call_count == 3
    session_call_action.reset_mock()
    session_call_action.side_effect = [
        starting,
        dict(DESCRIPTION, isUpdating=True, updateCount=0),
        dict(DESCRIPTION, updateCount=1),
    ]
    PvPreview(session, 5).wait_for_update(after=0)
    assert session_call_action.call_count == 3


def test_wait_for_update_of_a_preview_which_ends_while_waiting(session, session_call_action, no_sleep):
    ended = dict(DESCRIPTION, isRunning=False, isUpdating=False, width=None, height=None, updateCount=1)
    session_call_action.side_effect = [dict(DESCRIPTION, isUpdating=True, updateCount=1), ended]
    with pytest.raises(CartaActionFailed, match="not running"):
        PvPreview(session, 5).wait_for_update(after=1)
    assert session_call_action.call_count == 2


@pytest.mark.parametrize("kwargs", [{"timeout": 0}, {"timeout": "1"}, {"after": -1}, {"after": 1.5}, {"after": True}])
def test_wait_for_update_invalid(session, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        PvPreview(session, 5).wait_for_update(**kwargs)
    session_call_action.assert_not_called()
