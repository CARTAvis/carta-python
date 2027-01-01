"""Live tests of the changes of a session, and of removing what scripts added. The browser plays the user."""

import threading
import time

import pytest

from carta.constants import Moment

pytestmark = pytest.mark.live


@pytest.fixture
def user(session):
    """Runs code in the page as the GUI does, not as a request of a script."""
    # The other tests share the session, and can have left a widget.
    session.remove_added()
    driver = session._browser.driver
    return lambda code, *args: driver.execute_script(code, *args)


DRAW = """
const region = app.activeFrame.regionSet.addExistingRegion(
    {points: [{x: arguments[1], y: 20}, {x: 5, y: 5}], rotation: 0, regionType: 3, name: arguments[0], color: "red", lineWidth: 2, dashes: []});
return region.regionId;
"""


def test_find_what_the_user_drew(session, user):
    image = session.open_image("cube.fits")
    start = session.changes().latest
    image.set_channel(4)
    region_id = user(DRAW, "mine", 15)
    changes = session.changes(start)
    assert [(c.event, c.source) for c in changes] == [("channelChanged", "script"), ("regionCreated", "user")]
    [change] = session.changes(start, source="user")
    assert (change.image_id, change.region_id, change.details["name"]) == (image.image_id, region_id, "mine")
    assert image.regions.get(change.region_id).name == "mine"
    assert len(session.changes(changes.latest)) == 0


def test_wait_for_the_user(session, user):
    session.open_image("cube.fits")
    start = session.changes().latest
    drawing = threading.Timer(0.5, lambda: user(DRAW, "late", 10))
    drawing.start()
    began = time.monotonic()
    [change] = session.changes(start, source="user", timeout=10)
    assert change.event == "regionCreated" and 0.4 < time.monotonic() - began < 5
    drawing.join()
    began = time.monotonic()
    assert len(session.changes(change.id, source="user", timeout=0.5)) == 0
    assert 0.4 < time.monotonic() - began < 2


def test_the_user_works_while_a_script_works(session, user):
    image = session.open_image("cube.fits")
    region = image.regions.add_rectangle((20, 20), (5, 5))
    start = session.changes().latest
    image.moments.generate([Moment.INTEGRATED])
    assert "user" not in {c.source for c in session.changes(start)}
    user("app.frames[0].regionSet.regionMap.get(arguments[0]).setCenter({x: 30, y: 30})", region.region_id)
    [change] = session.changes(start, source="user")
    assert (change.event, change.details["center"]) == ("regionChanged", (30, 30))


def test_remove_what_a_script_added(session, user):
    image = session.open_image("cube.fits")
    of_the_user = user(DRAW, "of the user", 10)
    mine = image.regions.add_rectangle((20, 20), (5, 5), name="of the script")
    moved = image.regions.add_text((30, 20), text="moved by the user")
    user("app.frames[0].regionSet.regionMap.get(arguments[0]).setCenter({x: 40, y: 30})", moved.region_id)
    moment = image.moments.generate([Moment.INTEGRATED])[Moment.INTEGRATED]
    image.contours.plot(levels=[0.3])
    image.catalogs.load("catalog.vot")
    widget = session.show_widget("histogram")
    added = {(a.kind, a.id): a.kept_because for a in session.added()}
    assert added == {
        ("widget", widget.widget_id): None,
        ("region", mine.region_id): None,
        ("region", moved.region_id): "the user has changed it, or it changed while a script was working",
        ("contours", image.image_id): None,
        ("catalog", image.catalogs.list()[0].catalog_id): None,
        ("image", image.image_id): "it has regions of the user",
        ("image", moment.image_id): None,
    }
    regions = {r["region_id"]: r["is_added_by_script"] for r in image.describe()["regions"]}
    assert regions == {of_the_user: False, mine.region_id: True, moved.region_id: True}

    result = session.remove_added(["region"])
    assert ([a.id for a in result.removed], [a.id for a in result.kept]) == ([mine.region_id], [moved.region_id])
    result = session.remove_added()
    assert {a.kind for a in result.removed} == {"widget", "contours", "catalog", "image"}
    assert [i.image_id for i in session.images()] == [image.image_id]
    assert {r.region_id for r in image.regions.list()} == {of_the_user, moved.region_id}
    assert not image.contours.applied and image.catalogs.list() == []
    assert "histogram" not in [w.type for w in session.widgets()]


def test_the_origin_of_a_region_survives_matching(session, user):
    first = session.open_image("cube.fits")
    second = session.open_image("matching-cube.fits", append=True)
    second.regions.add_rectangle((20, 20), (5, 5), name="of the script")
    second.make_active()
    user(DRAW, "of the user", 10)
    first.make_spatial_reference()
    second.set_spatial_matching(True)
    assert {r["name"]: r["is_added_by_script"] for r in first.describe()["regions"]} == {
        "of the script": True,
        "of the user": False,
    }
    session.remove_added(["region"])
    assert [r.name for r in first.regions.list()] == ["of the user"]


def test_the_overlay_of_the_user_stays(session, user):
    image = session.open_image("cube.fits")
    image.contours.plot(levels=[0.3])
    user(
        "const f = app.frames[0]; f.contourConfig.setContourConfiguration([0.2, 0.5], f.contourConfig.smoothingMode, f.contourConfig.smoothingFactor);"
    )
    assert "contours" not in [a.kind for a in session.added()]


def test_a_matched_channel_has_the_source_of_its_cause(session, user):
    reference = session.open_image("cube.fits")
    other = session.open_image("matching-cube.fits", append=True)
    other.set_spatial_matching(True)
    other.set_spectral_matching(True)
    both = {reference.image_id, other.image_id}
    for source, change in [
        ("script", lambda: reference.set_channel(4)),
        ("script", lambda: other.set_channel(6)),
        ("user", lambda: user("app.frames[0].setChannel(5)")),
    ]:
        start = session.changes().latest
        change()
        changes = session.changes(start)
        assert {(c.event, c.source) for c in changes} == {("channelChanged", source)}
        assert {c.image_id for c in changes} == both
