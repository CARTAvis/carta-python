import datetime

import pytest

from carta.constants import RegionType
from carta.util import CartaBadResponse, CartaValidationFailed

RAW = {
    "latest": 9,
    "isIncomplete": False,
    "changes": [
        {
            "id": 7,
            "time": 1767000000.5,
            "event": "regionCreated",
            "source": "user",
            "fileId": 0,
            "regionId": 4,
            "details": {"name": "mine", "regionType": 4},
        },
        {
            "id": 9,
            "time": 1767000001,
            "event": "regionChanged",
            "source": "user",
            "fileId": 0,
            "regionId": 4,
            "details": {"center": {"x": 1, "y": 2}, "rotation": 0},
        },
    ],
}
ITEM = {"kind": "vectorOverlay", "id": 0, "name": "cube.fits", "keptBecause": None}
KEPT = {"kind": "region", "id": 4, "name": "s", "fileId": 0, "keptBecause": "the user has changed it"}


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


def test_changes(session, call_action):
    call_action.return_value = RAW
    changes = session.changes(5, source="user", timeout=2.5)
    assert call_action.call_args.args == ("scripting.getChanges", 5, {"source": "user", "waitMs": 2500})
    assert call_action.call_args.kwargs["timeout"] == 2.5 + session.default_timeout
    assert (changes.latest, changes.incomplete, len(changes)) == (9, False, 2)
    created, moved = changes
    assert (created.event, created.image_id, created.region_id, created.catalog_id) == ("regionCreated", 0, 4, None)
    assert created.details == {"name": "mine", "region_type": RegionType.ELLIPSE}
    assert created.time.tzinfo is datetime.timezone.utc
    assert changes[1].details["center"] == (1, 2)
    session.changes()
    assert call_action.call_args.args == ("scripting.getChanges", 0, {})
    call_action.return_value = {"latest": 1}
    with pytest.raises(CartaBadResponse):
        session.changes()


def test_added(session, call_action):
    call_action.return_value = [ITEM, KEPT]
    overlay, region = session.added()
    assert (overlay.kind, overlay.id, overlay.kept_because) == ("vector overlay", 0, None)
    assert (region.image_id, region.kept_because) == (0, "the user has changed it")
    call_action.return_value = {"removed": [ITEM], "kept": [KEPT]}
    result = session.remove_added({"vector overlay"})
    call_action.assert_called_with("scripting.removeAdded", ["vectorOverlay"], response_expected=True)
    assert (result.removed, result.kept) == ([overlay], [region])
    session.remove_added()
    call_action.assert_called_with("scripting.removeAdded", None, response_expected=True)


def test_wrong_values(session, call_action):
    for call in (
        lambda: session.changes(-1),
        lambda: session.changes(source="me"),
        lambda: session.changes(timeout=0),
        lambda: session.remove_added(["regions"]),
        lambda: session.remove_added("region"),
    ):
        with pytest.raises(CartaValidationFailed):
            call()
    call_action.assert_not_called()


def test_introduce(session, call_action):
    session.introduce("Claude")
    call_action.assert_called_once_with("scripting.introduce", "Claude")
