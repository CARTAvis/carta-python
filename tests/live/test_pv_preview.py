"""Live tests of PV previews along a line of ``cube.fits``."""

import pytest

from carta.constants import JobStatus, Polarization
from carta.generation import PvPreview
from carta.util import CartaActionFailed
from tests.live import data

pytestmark = pytest.mark.live


def test_preview_follows_the_line(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((10, 24), (50, 24))
    with cube.pv.preview(line) as preview:
        assert isinstance(preview, PvPreview) and cube.pv.previews() == [preview]
        assert preview.is_running
        width, height = preview.size
        assert height == data.CHANNELS and width == pytest.approx(41, abs=1)
        assert session.active_view.image_id == cube.image_id
        assert len(session.images()) == 1  # the preview is not an image of the session
        count = preview.update_count
        line.set_endpoints(end=(30, 24))
        preview.wait_for_update(timeout=30, after=count)
        assert preview.update_count > count and preview.size[0] == pytest.approx(21, abs=1)
        line.set_endpoints(end=(40, 24))
        preview.wait_for_update(timeout=30)
        assert preview.size[0] == pytest.approx(31, abs=1)
        line.set_endpoints(end=(30, 24))
        preview.wait_for_update(timeout=30)
        session.screenshot(whole_window=True)  # waits until the preview is drawn
        assert preview.size[0] == pytest.approx(21, abs=1)
    assert not preview.is_running and cube.pv.previews() == []


def test_preview_follows_a_polyline(session):
    cube = session.open_image("cube.fits")
    polyline = cube.regions.add_polyline([(10, 10), (30, 10), (30, 30)])
    with cube.pv.preview(polyline) as preview:
        count, width = preview.update_count, preview.size[0]
        polyline.set_vertices([(10, 10), (50, 10), (50, 30)])
        preview.wait_for_update(timeout=30, after=count)
        assert preview.size[0] == pytest.approx(width + 20, abs=1)


def test_preview_of_a_polarization(session):
    image = session.open_image("iquv.fits")
    line = image.regions.add_line((10, 24), (50, 24))
    with image.pv.preview(line, polarization=Polarization.Q) as preview:
        assert preview.describe()["settings"]["stokes"] == "Q"


def test_preview_settings(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((10, 24), (50, 24))
    box = cube.regions.add_rectangle((32, 24), (60, 40))
    preview = cube.pv.preview(line, channels=(2, 9), reverse=True, xy_rebin=2, region=box)
    try:
        width, height = preview.size
        assert width == 8 and height == pytest.approx(20, abs=1)
        settings = preview.describe()["settings"]
        assert settings["xyRebin"] == 2 and settings["previewRegionId"] == box.region_id and settings["reverse"]
    finally:
        preview.stop()
    with pytest.raises(CartaActionFailed, match="There is no PV preview"):
        preview.describe()


def stop_previews(image):
    for preview in image.pv.previews():
        preview.stop()


def test_two_previews_of_one_image(session):
    cube = session.open_image("cube.fits")
    first = cube.regions.add_line((10, 24), (50, 24))
    second = cube.regions.add_line((32, 5), (32, 40))
    try:
        with cube.pv.preview(first) as a, cube.pv.preview(second) as b:
            assert cube.pv.previews() == [a, b]
            assert a.size[0] == pytest.approx(41, abs=1) and b.size[0] == pytest.approx(36, abs=1)
            a.stop()
            assert b.is_running and cube.pv.previews() == [b]
        # The preview of a small cube can be ready before the next request comes, so send both in one request.
        start = "app.scripting.startPvPreview(app.frames[0].frameInfo.fileId, {regionId: arguments[0]})"
        error = session._browser.driver.execute_script(
            f"{start}; try {{ {start.replace('[0]})', '[1]})')}; }} catch (e) {{ return e.message; }}",
            first.region_id,
            second.region_id,
        )
        assert "is making a PV image or a PV preview" in error
    finally:
        stop_previews(cube)


def test_cancel_a_preview(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((10, 24), (50, 24))
    try:
        job = cube.pv.preview(line, wait=False)
        job.cancel()
        if job.status == JobStatus.DONE:
            # The small cube can start the preview before the cancel arrives, and then the cancel does nothing.
            [preview] = cube.pv.previews()
            preview.stop()
        else:
            assert job.status == JobStatus.CANCELLED
        assert cube.pv.previews() == []
    finally:
        stop_previews(cube)


def test_preview_ends_when_its_image_closes(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((10, 24), (50, 24))
    with cube.pv.preview(line) as preview:
        assert preview.preview_id >= 1000
        cube.close()
        assert not preview.is_running
        assert preview.describe()["previewId"] == preview.preview_id  # still listed until it is stopped
    with pytest.raises(CartaActionFailed, match="There is no PV preview"):
        preview.describe()
