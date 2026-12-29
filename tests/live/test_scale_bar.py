"""Live tests of the scale bar."""

import base64

import pytest

from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


MEASURE = """
const [data, done] = arguments, image = new Image();
image.onload = () => {
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [image.width, image.height];
    const context = canvas.getContext("2d");
    context.drawImage(image, 0, 0);
    const pixels = context.getImageData(0, 0, image.width, image.height).data;
    let longest = 0;
    for (let y = 0; y < image.height; y++) {
        let green = 0;
        for (let i = 4 * y * image.width; i < 4 * (y + 1) * image.width; i += 4)
            green += pixels[i + 1] > 200 && pixels[i] < 60 && pixels[i + 2] < 60;
        longest = Math.max(longest, green);
    }
    done(longest);
};
image.src = "data:image/png;base64," + data;
"""


def bar_in_picture(session, path):
    """The number of green pixels in the row which has most of them, measured by the browser."""
    data = base64.b64encode(path.read_bytes()).decode()
    return session._browser.driver.execute_async_script(MEASURE, data)


def test_a_fixed_length_is_as_long_as_the_pixels(session, tmp_path):
    image = session.open_image("image.fits")
    assert image.scale_bar is None
    bar = image.add_scale_bar("2arcsec", color="#00ff00", line_width=4, corner="top-left")
    assert (bar.length, bar.label) == ("2 arcsec", '2"')
    state = session.call_action("scripting.getScaleBar", image.image_id, response_expected=True)
    width = state["drawn"]["widthPixels"]
    lengths = []
    for scale in (1, 2):
        path = tmp_path / f"scale{scale}.png"
        session.export_png(path, scale=scale)
        # The caps at the ends add half of the line width each.
        lengths.append(bar_in_picture(session, path))
    assert lengths == pytest.approx([width + 4, 2 * (width + 4)], abs=2)
    image.set_zoom_level(image.zoom_level * 2)
    assert session.call_action("scripting.getScaleBar", image.image_id, response_expected=True)["drawn"][
        "widthPixels"
    ] == pytest.approx(2 * width, rel=1e-3)
    bar.delete()
    assert (image.scale_bar, bar.length) == (None, None)


def test_an_automatic_length_follows_the_zoom(session):
    image = session.open_image("image.fits")
    bar = image.add_scale_bar()
    before = float(bar.length.split()[0])
    image.set_zoom_level(image.zoom_level * 10)
    assert bar.length.split()[1] != "au"
    assert bar.length != f"{before:g} arcsec"
    assert image.add_scale_bar(distance="140 pc").length.split()[1] in ("au", "pc")


@pytest.mark.parametrize(
    "length, distance, expected",
    [
        ("1000 au", "0.14 kpc", ("1000 au", "1000 au")),
        ("0.0005 Mpc", "40 Mpc", ("0.5 kpc", "0.0005 Mpc")),
        ("5000000uas", None, ("5000 mas", "5000000 µas")),
    ],
)
def test_units(session, length, distance, expected):
    bar = session.open_image("image.fits").add_scale_bar(length, distance=distance)
    assert (bar.length, bar.label) == expected


def test_what_is_refused(session):
    image = session.open_image("image.fits")
    image.add_scale_bar("5arcsec", label="five")
    with pytest.raises(CartaValidationFailed, match="longer than the view"):
        image.add_scale_bar("10deg")
    assert (image.scale_bar.length, image.scale_bar.label) == ("5 arcsec", "five")
    no_wcs = session.open_image("no-wcs.fits", append=True)
    with pytest.raises(CartaValidationFailed, match="no pixel size on the sky"):
        no_wcs.add_scale_bar("5arcsec")
    assert no_wcs.scale_bar is None
