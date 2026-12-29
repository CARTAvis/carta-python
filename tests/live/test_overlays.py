"""Live tests of drawing contours and vector overlays."""

import pytest

from carta.constants import JobStatus, SmoothingMode, VectorOverlaySource
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


def test_contours_wait_and_return_the_vertices(session):
    image = session.open_image("cube.fits")
    vertices = image.contours.plot(levels=[0.2, 0.5, 50], smoothing_mode=SmoothingMode.NO_SMOOTHING, color="red")
    assert list(vertices) == [0.2, 0.5, 50] and vertices[0.2] > 0 and vertices[50] == 0
    assert image.contours.applied
    # The same settings again
    assert image.contours.apply(timeout=10) == vertices


def test_contours_of_an_image_that_is_not_shown(session):
    cube = session.open_image("cube.fits")
    session.open_image("image.fits", append=True)
    cube.set_channel(5)
    assert cube.contours.plot(levels=[0.3], timeout=10)[0.3] > 0


def test_contours_without_waiting(session):
    image = session.open_image("cube.fits")
    job = image.contours.plot(levels=[0.2], wait=False)
    assert job.wait(timeout=10)[0.2] > 0 and job.status == JobStatus.DONE


def test_contours_without_levels(session):
    image = session.open_image("image.fits")
    with pytest.raises(CartaValidationFailed, match="levels"):
        image.contours.apply()


def test_vector_overlay(session):
    image = session.open_image("iquv.fits")
    assert image.vectors.plot(pixel_averaging=2, timeout=10) is None
    assert image.vectors.applied
    image.vectors.plot(angular_source=VectorOverlaySource.CURRENT, threshold=0.5, timeout=10)


def test_vector_overlay_without_linear_polarization(session):
    image = session.open_image("cube.fits")
    with pytest.raises(CartaValidationFailed, match="Stokes Q and U"):
        image.vectors.plot(angular_source=VectorOverlaySource.COMPUTED)
    assert not image.vectors.applied
