"""Live tests of images whose pixels are not square, or that have a time axis."""

import pytest

from carta.constants import RegionType as RT, SpectralType

np = pytest.importorskip("numpy")
fits = pytest.importorskip("astropy.io.fits")

pytestmark = pytest.mark.live

ARCSEC = 1 / 3600


@pytest.fixture
def write(live_data, request):
    """Write an image with sky axes, and then the other *axes*, each with its type, first value, step and unit."""

    def func(name, data, pixel_size=(1, 1), axes=()):
        height, width = data.shape[-2:]
        header = fits.Header()
        sky = [
            ("RA---TAN", 150, -pixel_size[0] * ARCSEC, "deg", width / 2),
            ("DEC--TAN", 2, pixel_size[1] * ARCSEC, "deg", height / 2),
        ]
        for i, (ctype, value, step, unit, pixel) in enumerate([*sky, *((*axis, 1) for axis in axes)], start=1):
            header[f"CTYPE{i}"], header[f"CRVAL{i}"], header[f"CDELT{i}"] = ctype, value, step
            header[f"CUNIT{i}"], header[f"CRPIX{i}"] = unit, pixel
        path = live_data / name
        request.addfinalizer(lambda: path.unlink(missing_ok=True))
        fits.writeto(path, data.astype("f4"), header, overwrite=True)
        return name

    return func


def test_ellipse_of_pixels_that_are_not_square(session, write):
    image = session.open_image(write("saved_tall_pixels.fits", np.ones((40, 60)), (1, 2)))
    # The north-south semi-axis comes first. A pixel is 2" high and 1" wide.
    region = image.regions.add_ellipse((30, 20), ('8"', '3"'))
    assert region.semi_axes == pytest.approx((4, 3))
    assert [float(size.rstrip('"')) for size in region.wcs_semi_axes] == pytest.approx([8, 3])
    region.set_semi_axes(('6"', '5"'))
    assert region.semi_axes == pytest.approx((3, 5))


def rotated(degrees, east_step=-1.0, north_step=1.0):
    """The CD matrix of an image whose north is *degrees* to the left of the y axis, with these steps in arcsec for a pixel."""
    sin, cos = np.sin(np.radians(degrees)), np.cos(np.radians(degrees))
    return {
        "CD1_1": east_step * cos * ARCSEC,
        "CD1_2": east_step * sin * ARCSEC,
        "CD2_1": -north_step * sin * ARCSEC,
        "CD2_2": north_step * cos * ARCSEC,
    }


@pytest.mark.parametrize(
    "header",
    [
        pytest.param({}, id="usual"),
        pytest.param(rotated(30), id="rotated"),
        pytest.param(rotated(30, east_step=1), id="rotated, with east on the right"),
        pytest.param(rotated(0, north_step=2), id="pixels of 1:2"),
        pytest.param({"CRPIX1": 20000, "CRPIX2": -15000, "CRVAL2": 60}, id="far from the reference point"),
        pytest.param({"CRVAL2": 90 - 20 * ARCSEC}, id="near a pole"),
        pytest.param({"CTYPE1": "GLON-TAN", "CTYPE2": "GLAT-TAN"}, id="galactic"),
        pytest.param(
            {"CTYPE1": "DEC--TAN", "CTYPE2": "RA---TAN", "CRVAL1": 2, "CRVAL2": 150}, id="declination along x"
        ),
    ],
)
def test_position_angle_of_a_fit(session, write, live_data, header):
    from astropy import units as u
    from astropy.coordinates import SkyCoord
    from astropy.wcs import WCS

    # A Gaussian with the FWHM 12 and 6 pixels, at 50 degrees counter-clockwise from the y axis
    center, fwhm, angle = np.array([48.0, 33.0]), (12, 6), np.radians(50)
    first, second = np.array([-np.sin(angle), np.cos(angle)]), np.array([np.cos(angle), np.sin(angle)])
    y, x = np.mgrid[:60, :100]
    along, across = ((x - center[0]) * v[0] + (y - center[1]) * v[1] for v in (first, second))
    data = np.exp(-4 * np.log(2) * ((along / fwhm[0]) ** 2 + (across / fwhm[1]) ** 2))
    name = write("saved_tilted.fits", data)
    with fits.open(live_data / name, mode="update") as hdus:
        if "CD1_1" in header:
            hdus[0].header.remove("CDELT1")
            hdus[0].header.remove("CDELT2")
        hdus[0].header.update(header)

    [component] = session.open_image(name).fit_gaussians(1)

    # The point of the ellipse that is farthest from the center on the sky, and the nearest one
    wcs = WCS(fits.getheader(live_data / name))
    turn = np.linspace(0, np.pi, 100001)
    # Small steps, because the pixels are not the same everywhere
    points = center + 1e-3 * (np.outer(np.cos(turn), first * fwhm[0]) + np.outer(np.sin(turn), second * fwhm[1]))
    # pixel_to_world orders the axes of the sky, whatever the order in the file is.
    sky = wcs.pixel_to_world(points[:, 0], points[:, 1])
    middle = wcs.pixel_to_world(*center)
    assert isinstance(sky, SkyCoord)
    distance = middle.separation(sky).to_value(u.arcsec) * 1e3
    pa = middle.position_angle(sky[np.argmax(distance)]).to_value(u.deg) % 180

    assert component.angle % 180 == pytest.approx(50, abs=1e-3)
    assert component.fwhm_arcsec == pytest.approx((distance.max(), distance.min()), rel=1e-4)
    assert 0 <= component.pa < 180
    assert component.pa == pytest.approx(pa, abs=0.02)


def test_frequency_after_a_time_axis(session, write):
    axes = [("TIME", 0, 60, "s"), ("FREQ", 1.4e9, 1e6, "Hz")]
    image = session.open_image(write("saved_time.fits", np.ones((5, 1, 20, 30)), axes=axes))
    axis = image.spectral_axis
    assert axis.spectral_type == SpectralType.FREQ
    assert axis.values == pytest.approx([1.4, 1.401, 1.402, 1.403, 1.404])


def test_rotated_regions_of_pixels_that_are_not_square(session, write, live_data, request):
    # CARTA cannot rotate regions on such an image, so they come as polygons.
    image = session.open_image(write("saved_tall_pixels.fits", np.ones((60, 80)), (1, 2)))
    path = live_data / "saved_rotated.reg"
    request.addfinalizer(lambda: path.unlink(missing_ok=True))
    x, y = 150 - 0.5 * ARCSEC, 2.0
    shapes = [f'ellipse({x},{y},12",6",30)', f'box({x},{y},20",10",30)', f'box({x},{y},20",10",90)']
    shapes.append(f'ellipse({x},{y},6",3",12",6",30)')
    path.write_text("\n".join(["# Region file format: DS9", "icrs", *shapes, ""]))
    session.alerts()
    image.regions.import_from(path.name)

    ellipse, box, upright = image.regions.list()
    assert [r.region_type for r in (ellipse, box, upright)] == [RT.POLYGON, RT.POLYGON, RT.RECTANGLE]
    assert upright.size == pytest.approx((10, 10), abs=1e-3)
    # Back in arcsec, the corners have the distances and the directions of the file.
    center = np.array(upright.center)
    turn = np.radians(30)
    along, across = np.array([np.cos(turn), np.sin(turn)]), np.array([-np.sin(turn), np.cos(turn)])

    def in_shape(region):
        offsets = (np.array(region.vertices) - center) * (1, 2)
        return offsets @ along, offsets @ across

    a, b = in_shape(box)
    assert np.abs(a) == pytest.approx(10, abs=1e-3) and np.abs(b) == pytest.approx(5, abs=1e-3)
    a, b = in_shape(ellipse)
    assert len(a) == 64 and (a / 12) ** 2 + (b / 6) ** 2 == pytest.approx(1, abs=1e-3)
    notes = " ".join(alert.text for alert in session.alerts())
    assert "polygons" in notes and "annulus" in notes and "not square" in notes
