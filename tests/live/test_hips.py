"""Live tests of the images of sky surveys, with a service of the tests instead of the real one."""

import time

import pytest

from carta.jobs import JobStatus
from carta.util import CartaJobFailed, CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live

QUERY = {"width": data.WIDTH, "height": data.HEIGHT, "fov": "30arcmin"}


@pytest.fixture
def service(survey_service):
    if survey_service is None:
        pytest.skip("set CARTA_LIVE_HIPS_SERVICE=1 for a backend with the option --hips-service")
    survey_service.requests.clear()
    survey_service.closed.clear()
    return survey_service


def test_open_by_object_and_by_center(session, service):
    first = session.open_image("cube.fits")
    image = session.open_hips_image("CDS/P/DSS2/red", object_name="M 51", timeout=20, **QUERY)
    assert (image.width, image.height) == (data.WIDTH, data.HEIGHT)
    assert [i.image_id for i in session.images()] == [first.image_id, image.image_id]
    assert session.active_view.image_id == image.image_id
    assert image.statistics()
    session.open_hips_image(
        "CDS/P/DSS2/red", center=(10.5, -20), projection="SIN", coordinate_system="galactic", rotation=30, **QUERY
    )
    by_object, by_center = service.requests
    assert (by_object["object"], by_object["fov"], by_object["width"]) == ("M 51", "0.5", str(data.WIDTH))
    assert "ra" not in by_object and "object" not in by_center
    names = ("ra", "dec", "projection", "coordsys", "rotation_angle")
    assert [by_center[name] for name in names] == ["10.5", "-20", "SIN", "galactic", "30"]


def test_a_center_keeps_its_precision(session, service):
    # With 32 bits, a right ascension near 360 degrees is up to 0.05 arcsec off.
    ra, dec = 359.123456789, -21.987654321
    session.open_hips_image("CDS/P/DSS2/red", center=(ra, dec), **{**QUERY, "fov": "1arcsec"})
    [request] = service.requests
    sent = [float(request[name]) for name in ("ra", "dec", "fov")]
    assert sent == pytest.approx([ra, dec, 1 / 3600], rel=1e-12)


def test_an_unknown_survey(session, service):
    with pytest.raises(CartaJobFailed, match="No such survey") as e:
        session.open_hips_image("unknown", object_name="M 51", timeout=20, **QUERY)
    assert e.value.reason == "request_failed"
    assert not session.images()
    assert not [alert for alert in session.alerts() if "survey" in alert.text]


def test_cancel(session, service):
    job = session.open_hips_image("slow", object_name="M 51", wait=False, **QUERY)
    end = time.monotonic() + 10
    while not service.requests and time.monotonic() < end:
        time.sleep(0.05)
    job.cancel()
    assert job.status == JobStatus.CANCELLED
    # The backend ends the download at once.
    assert service.closed.wait(5)
    # The next query works.
    assert session.open_hips_image("CDS/P/DSS2/red", object_name="M 51", timeout=20, **QUERY) in session.images()
    assert len(session.images()) == 1


@pytest.mark.parametrize("name, value", [("width", 4), ("fov", 361), ("rotation", 400)])
def test_the_limits(session, service, name, value):
    with pytest.raises(CartaValidationFailed) as e:
        session.open_hips_image("CDS/P/DSS2/red", object_name="M 51", **{**QUERY, name: value})
    assert e.value.parameter == name
    assert not service.requests
