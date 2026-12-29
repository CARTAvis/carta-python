"""Live tests of saving images, which write into the temporary data folder of the live tests and remove the files afterwards."""

import shutil

import pytest

from carta.constants import FileType, Moment, Polarization
from carta.util import CartaJobFailed
from tests.live import data

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def remove_saved_files(session, live_data):
    """Remove the saved files after each test, because other tests check the files of the data folder."""
    yield
    for image in session.images():
        image.close()
    for path in live_data.glob("saved_*"):
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def read(live_data, path):
    from astropy.io import fits

    with fits.open(live_data / path.lstrip("/")) as hdus:
        return hdus[0].data, hdus[0].header


def test_save_some_channels(session, live_data):
    cube = session.open_image("cube.fits")
    path = cube.save("saved_channels.fits", channels=range(2, 5), timeout=60)
    assert path == "/saved_channels.fits"
    saved, _ = read(live_data, path)
    source = data._source(data.WIDTH, data.HEIGHT, data.CHANNELS, 1)
    assert saved.shape[-3:] == (3, data.HEIGHT, data.WIDTH)
    assert saved[..., 1, :, :].squeeze() == pytest.approx(source[0, 3], rel=1e-6)


def test_save_refuses_an_existing_file_unless_overwrite(session):
    cube = session.open_image("cube.fits")
    cube.save("saved_twice.fits", channels=(0, 0), timeout=60)
    with pytest.raises(CartaJobFailed) as e:
        cube.save("saved_twice.fits", channels=(0, 0), timeout=60)
    assert e.value.code == "file_exists" and e.value.error_code == "ERROR_FILE_EXISTS"
    assert cube.save("saved_twice.fits", channels=(1, 1), overwrite=True, timeout=60) == "/saved_twice.fits"


def test_save_every_third_channel(session, live_data):
    cube = session.open_image("cube.fits")
    saved, _ = read(live_data, cube.save("saved_step.fits", channels=range(1, 12, 3), timeout=60))
    source = data._source(data.WIDTH, data.HEIGHT, data.CHANNELS, 1)
    assert saved.squeeze() == pytest.approx(source[0, 1:12:3], rel=1e-6)


def test_save_a_region_and_drop_degenerate_axes(session, live_data):
    cube = session.open_image("cube.fits")
    region = cube.regions.add_rectangle((16, 24), (9, 9))
    path = cube.save("saved_cut.fits", region=region, channels=(5, 5), drop_degenerate_axes=True, timeout=60)
    saved, _ = read(live_data, path)
    assert saved.shape == (9, 9)


@pytest.mark.parametrize("polarizations", [["U"], ["Q", "V"]])
def test_save_polarizations(session, live_data, polarizations):
    image = session.open_image("iquv.fits")
    name = "saved_" + "".join(polarizations).lower() + ".fits"
    path = image.save(name, polarizations=[Polarization[p] for p in polarizations], timeout=60)
    saved, _ = read(live_data, path)
    source = data._source(data.WIDTH, data.HEIGHT, 4, len(data.POLARIZATIONS))
    expected = source[[data.POLARIZATIONS.index(p) for p in polarizations]]
    assert saved.shape == expected.shape
    assert saved == pytest.approx(expected, rel=1e-6)


def test_save_a_moment_image(session, live_data):
    cube = session.open_image("cube.fits")
    [moment] = cube.moments.generate([Moment.MAX], timeout=60).values()
    # A generated image is saved as a CASA image by default.
    path = moment.save("saved_moment.fits", file_type=FileType.FITS, timeout=60)
    saved, _ = read(live_data, path)
    assert saved.squeeze() == pytest.approx(
        data._source(data.WIDTH, data.HEIGHT, data.CHANNELS, 1)[0].max(axis=0), rel=1e-5
    )
    # The moment image can be opened again from the file.
    reopened = session.open_image("saved_moment.fits", append=True)
    assert (reopened.width, reopened.height) == (data.WIDTH, data.HEIGHT)
