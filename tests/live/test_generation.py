"""Live tests of making moment and PV images."""

import pytest

from carta.constants import JobStatus, Moment, Polarization, Statistic
from carta.generation import GenerationJob
from carta.image import Image
from tests.live import data

pytestmark = pytest.mark.live


def test_moments_of_the_whole_cube(session):
    cube = session.open_image("cube.fits")
    images = cube.moments.generate([Moment.INTEGRATED, Moment.MAX], timeout=60)
    assert list(images) == [Moment.INTEGRATED, Moment.MAX]
    assert all(isinstance(image, Image) for image in images.values())
    assert {image.image_id for image in cube.moments.images()} == {image.image_id for image in images.values()}
    # The moment images are 2D images of the same size as the cube.
    for image in images.values():
        assert image.depth == 1
        assert (image.width, image.height) == (cube.width, cube.height)
    cube.moments.close_all()
    assert cube.moments.images() == []


def test_moments_of_some_channels(session):
    cube = session.open_image("cube.fits")
    images = cube.moments.generate([Moment.INTEGRATED], channels=(2, 5), timeout=60)
    assert list(images) == [Moment.INTEGRATED]


def test_moments_of_a_velocity_range(session):
    cube = session.open_image("cube.fits")
    velocities = sorted((data.velocity(3), data.velocity(8)))
    images = cube.moments.generate([Moment.MAX], spectral_range=velocities, spectral_type="VRAD", timeout=60)
    assert list(images) == [Moment.MAX]


def test_moment_job_without_waiting(session):
    cube = session.open_image("cube.fits")
    job = cube.moments.generate([Moment.INTEGRATED], wait=False)
    assert isinstance(job, GenerationJob)
    images = job.wait(timeout=60)
    assert job.status is JobStatus.DONE
    assert job.progress == 1
    assert list(images) == [Moment.INTEGRATED]
    # A second wait returns the same images without asking the frontend again.
    assert job.result() is images


def test_rest_frequency(session):
    cube = session.open_image("no-rest.fits")
    assert cube.rest_frequency in (None, 0)
    cube.set_rest_frequency(data.REST_FREQUENCY)
    assert cube.rest_frequency == pytest.approx(data.REST_FREQUENCY)
    cube.reset_rest_frequency()
    assert cube.rest_frequency in (None, 0)


def test_pv_image_along_a_line(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((5, 5), (cube.width - 5, cube.height - 5))
    try:
        pv = cube.pv.generate(line, timeout=60)
        assert isinstance(pv, Image)
        assert pv.is_pv
        assert [image.image_id for image in cube.pv.images()] == [pv.image_id]
    finally:
        line.delete()


def test_pv_job_settings(session):
    cube = session.open_image("cube.fits")
    line = cube.regions.add_line((5, 5), (cube.width - 5, 5))
    try:
        job = cube.pv.generate(line, channels=(2, 9), reverse=False, wait=False)
        job.wait(timeout=60)
        settings = job.settings
        # The width is the GUI's default, which the frontend fills in.
        assert settings.width == 3
        assert settings.channels == (2, 9)
        assert settings.reverse is False
        assert settings.region_id == line.region_id
    finally:
        line.delete()


def test_moment_of_another_polarization(session):
    image = session.open_image("iquv.fits")
    job = image.moments.generate([Moment.MAX], polarization=Polarization.U, wait=False)
    [moment] = job.wait(timeout=60).values()
    assert job.settings.polarization is Polarization.U and job.failed_moments == {} and job.notes == []
    expected = data._source(data.WIDTH, data.HEIGHT, 4, 4)[2].max(axis=0)
    assert moment.statistics()[Statistic.MAX] == pytest.approx(expected.max(), rel=1e-5)
