"""Files on the computer of the script are not replaced unless the script asks for it."""

import pytest

from carta.export import _check_output_file
from carta.image import Image
from carta.util import CartaValidationFailed


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "figure_3.png"
    path.write_text("a figure of the user")
    return path


def test_an_existing_file_is_refused(path, tmp_path):
    with pytest.raises(CartaValidationFailed, match="overwrite=True") as e:
        _check_output_file(str(path), False)
    assert (e.value.reason, e.value.parameter) == ("file_exists", "path")
    _check_output_file(str(path), True)
    _check_output_file(str(tmp_path / "new.png"), False)


def test_every_method_which_writes_a_file(session, mocker, path, tmp_path):
    call_action = mocker.patch.object(session, "call_action")
    mocker.patch.object(session, "get_value", return_value=5)
    image = Image(session, 0)
    for write in (
        lambda: session.export_png(path),
        lambda: session.screenshot(path),
        lambda: session.export_workspace(path),
        lambda: image.export_channels(tmp_path / "figure_{channel}.png", channels=[1, 3]),
    ):
        with pytest.raises(CartaValidationFailed, match="already exists"):
            write()
    call_action.assert_not_called()
    assert path.read_text() == "a figure of the user"
