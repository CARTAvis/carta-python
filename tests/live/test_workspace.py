"""Live tests of saving and opening workspaces, and of screenshots.

The backend of the live tests stores its workspaces in a temporary home folder, so these tests do not touch the workspaces of the user.
"""

import json

import pytest

from carta.util import CartaActionFailed

pytestmark = pytest.mark.live


def test_save_load_and_delete_a_workspace(session):
    cube = session.open_image("cube.fits")
    cube.set_channel(4)
    assert session.save_workspace(" live test ") == []
    assert "live test" in [info.name for info in session.list_workspaces()]
    try:
        cube.close()
        result = session.load_workspace("live test", timeout=60)
        assert result.name == "live test"
        assert result.issues == []
        [image] = session.images()
        assert image.file_name == "cube.fits"
        assert image.channel == 4
    finally:
        session.delete_workspace("live test")
    assert "live test" not in [info.name for info in session.list_workspaces()]


def test_missing_workspace(session):
    with pytest.raises(CartaActionFailed, match="There is no( valid)? workspace"):
        session.load_workspace("no such workspace")
    with pytest.raises(CartaActionFailed, match="There is no( valid)? workspace"):
        session.delete_workspace("no such workspace")


def test_export_and_import_a_workspace(session, tmp_path):
    session.open_image("image.fits")
    path = tmp_path / "figure.json"
    workspace = session.export_workspace(path)
    assert isinstance(workspace, dict)
    for image in session.images():
        image.close()
    result = session.import_workspace(path, timeout=60)
    assert result.issues == []
    assert [image.file_name for image in session.images()] == ["image.fits"]


def test_a_value_which_a_workspace_cannot_have(session):
    session.open_image("image.fits")
    width = session.wcs.border.width
    # The methods of carta-python refuse such a width, but a raw call does not.
    session.call_action("overlaySettings.border.setWidth", 40)
    try:
        for save in (session.export_workspace, lambda: session.save_workspace("refused")):
            with pytest.raises(CartaActionFailed, match="(?i)border") as e:
                save()
            assert e.value.reason == "invalid_workspace"
        assert "refused" not in [info.name for info in session.list_workspaces()]
    finally:
        session.wcs.border.set_width(width)
    assert isinstance(session.export_workspace(), dict)


def test_open_a_workspace_with_a_value_which_it_cannot_have(session, tmp_path):
    session.open_image("image.fits")
    before = session.wcs.border.width, session.wcs.title.font_size
    try:
        session.wcs.title.set_font_size(30)
        path = tmp_path / "figure.json"
        session.wcs.border.set_width(7.125)
        text = json.dumps(session.export_workspace())
        assert text.count('"width": 7.125') == 1
        path.write_text(text.replace('"width": 7.125', '"width": 40'))
        result = session.import_workspace(path, timeout=60)
        assert len(result.issues) == 1 and "border" in result.issues[0].message.lower()
        # Only that value is left out.
        assert session.wcs.border.width != 40 and session.wcs.title.font_size == 30
        assert [image.file_name for image in session.images()] == ["image.fits"]
    finally:
        session.wcs.border.set_width(before[0])
        session.wcs.title.set_font_size(before[1])


def test_screenshot(session, tmp_path):
    session.open_image("image.fits")
    data = session.screenshot(tmp_path / "view.png", max_width=400)
    assert data.startswith(b"\x89PNG")
    assert (tmp_path / "view.png").read_bytes() == data
    whole = session.screenshot(whole_window=True, format="jpeg", quality=0.5)
    assert whole.startswith(b"\xff\xd8")
