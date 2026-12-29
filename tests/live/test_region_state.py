"""Live tests of the regions in the state, the selection, text boxes, and of what is not replaced or deleted by mistake."""

import pytest

from carta.constants import CoordinateType, FileType
from carta.util import CartaActionFailed, CartaValidationFailed

pytestmark = pytest.mark.live


def test_the_selection(session):
    image = session.open_image("image.fits")
    first = image.regions.add_rectangle((20, 20), (10, 6), name="first")
    second = image.regions.add_ellipse((40, 30), (4, 4), rotation=30, name="second")
    image.regions.select([first])
    assert image.regions.selected == [first]
    [summary] = session.describe()["images"]
    assert (summary["num_regions"], summary["selected_regions"]) == (2, [first.region_id])
    selected, other = image.describe()["regions"]
    assert (selected["name"], selected["is_selected"], other["name"], other["is_selected"]) == (
        "first",
        True,
        "second",
        False,
    )
    assert (selected["region_type"], selected["center"], selected["size"]) == ("RECTANGLE", [20, 20], [10, 6])
    assert (other["rotation"], other["center"]) == (30, list(second.center))
    image.regions.select([first, second.region_id])
    assert image.regions.selected == [first, second]
    image.regions.select([])
    assert image.regions.selected == []
    with pytest.raises(CartaValidationFailed) as e:
        image.regions.select([first, 9999])
    assert (e.value.parameter, e.value.reason) == ("regions", "unknown_region")


def test_the_widgets_and_the_animator(session):
    session.open_image("cube.fits")
    described = session.describe()
    assert "image-view" in [widget["type"] for widget in described["widgets"]]
    assert described["animator"]["mode"] == "channel" and not described["animator"]["playing"]


def test_a_text_which_fits(session):
    image = session.open_image("image.fits")
    text = image.regions.add_text((30, 20), text="S1: 5.77 +- 0.06 Jy")
    assert not text.is_cut_off
    width, height = text.size
    assert width > 100 and 15 < height < 40
    text.set_text("S1: 5.77 +- 0.06 Jy, the brightest source of this image")
    assert text.is_cut_off
    text.fit_to_text()
    assert not text.is_cut_off and text.size[0] > width and text.center == (30, 20)
    text.set_text("two\nlines")
    text.fit_to_text()
    assert not text.is_cut_off and text.size[1] > height


def test_a_text_which_does_not_fit(session, caplog):
    image = session.open_image("image.fits")
    text = image.regions.add_text((30, 20), (60, 8), "S1: 5.77 +- 0.06 Jy")
    assert text.is_cut_off and "fit_to_text()" in caplog.text


def test_a_text_on_a_matched_image(session):
    first = session.open_image("cube.fits")
    second = session.open_image("matching-cube.fits", append=True)
    first.make_spatial_reference()
    second.set_spatial_matching(True)
    assert not second.regions.add_text((30, 20), text="a label").is_cut_off


def test_regions_of_a_matched_image_are_not_deleted_by_mistake(session):
    first = session.open_image("cube.fits")
    second = session.open_image("matching-cube.fits", append=True)
    of_the_user = first.regions.add_rectangle((20, 20), (10, 10))
    first.make_spatial_reference()
    second.set_spatial_matching(True)
    assert second.describe()["regions_shared_with"] == [first.image_id]
    with pytest.raises(CartaActionFailed) as e:
        second.regions.clear()
    assert e.value.reason == "regions_shared"
    assert first.regions.list() == [of_the_user]
    second.regions.clear(shared=True)
    assert first.regions.list() == []
    second.set_spatial_matching(False)
    second.regions.add_point((5, 5))
    second.regions.clear()
    assert second.regions.list() == []


def test_export_the_regions_of_this_image_and_keep_an_existing_file(session, live_data):
    first = session.open_image("image.fits")
    second = session.open_image("cube.fits", append=True)
    first.regions.add_rectangle((20, 20), (10, 10), name="of the first")
    a = second.regions.add_rectangle((10, 10), (4, 4), name="a")
    b = second.regions.add_rectangle((30, 30), (4, 4), name="b")
    a.delete()
    # The IDs are not the places in the list any more, and the other image is active.
    first.make_active()
    b.export_to("only-b.reg", CoordinateType.PIXEL, FileType.DS9_REG)
    text = (live_data / "only-b.reg").read_text()
    assert "31" in text and text.count("box(") == 1
    with pytest.raises(CartaValidationFailed) as e:
        first.regions.export_to("only-b.reg")
    assert (e.value.reason, e.value.parameter) == ("file_exists", "path")
    assert (live_data / "only-b.reg").read_text() == text
    first.regions.export_to("only-b.reg", overwrite=True)
    assert (live_data / "only-b.reg").read_text() != text
    with pytest.raises(CartaValidationFailed):
        first.regions.export_to("other.crtf", region_ids=[b.region_id])


def test_a_workspace_is_not_replaced_by_mistake(session):
    session.open_image("image.fits")
    session.save_workspace("live overwrite")
    try:
        with pytest.raises(CartaValidationFailed) as e:
            session.save_workspace("live overwrite")
        assert (e.value.reason, e.value.parameter) == ("workspace_exists", "name")
        session.save_workspace("live overwrite", overwrite=True)
    finally:
        session.delete_workspace("live overwrite")


def test_zoom_to_fit(session):
    image = session.open_image("image.fits")
    fitted = image.zoom_level
    image.set_zoom_level(40)
    image.set_center(5, 5)
    image.zoom_to_fit()
    assert image.zoom_level == pytest.approx(fitted)
    bounds = image.view_bounds
    assert bounds.x_min <= -0.5 and bounds.x_max >= image.width - 0.5
    assert bounds.y_min <= -0.5 + 1e-6 and bounds.y_max >= image.height - 0.5 - 1e-6
