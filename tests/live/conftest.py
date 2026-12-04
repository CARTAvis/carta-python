"""Fixtures for the live tests, which run carta-python against a real CARTA backend and frontend in headless Chrome.

They are skipped unless ``CARTA_LIVE_BACKEND`` gives the path of a ``carta_backend`` executable. See the
development guide for the other environment variables.
"""

import os

import pytest

from tests.live import data

BACKEND = os.environ.get("CARTA_LIVE_BACKEND")
FRONTEND = os.environ.get("CARTA_LIVE_FRONTEND")
CHROMEDRIVER = os.environ.get("CARTA_LIVE_CHROMEDRIVER")
PORT = os.environ.get("CARTA_LIVE_PORT", "3300")


def pytest_configure(config):
    """Register the marker of the live tests, so that ``-m "not live"`` leaves them out."""
    config.addinivalue_line(
        "markers", "live: runs against a real CARTA backend and frontend (needs CARTA_LIVE_BACKEND)"
    )


def pytest_collection_modifyitems(config, items):
    """Mark the live tests, and skip them unless a backend is given."""
    skip = pytest.mark.skip(reason="set CARTA_LIVE_BACKEND to run the live tests")
    for item in items:
        if "tests/live/" in item.nodeid:
            item.add_marker(pytest.mark.live)
            if not BACKEND:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def live_data(tmp_path_factory):
    """A folder with the test images, which is the top folder of the backend."""
    pytest.importorskip("astropy")
    folder = tmp_path_factory.mktemp("carta-live-data")
    data.write_cube(folder / "cube.fits")
    data.write_image(folder / "image.fits")
    return folder


@pytest.fixture(scope="session")
def live_session(live_data):
    """A session with a new backend and a new headless Chrome, shared by all live tests."""
    pytest.importorskip("selenium")
    from carta.browser import Chrome
    from carta.session import Session

    params = ["--port", PORT, "--no_browser", "--debug_no_auth", str(live_data)]
    if FRONTEND:
        params = ["--frontend_folder", FRONTEND, *params]
    browser = Chrome(driver_path=CHROMEDRIVER) if CHROMEDRIVER else Chrome()
    session = Session.start_and_create(browser, executable_path=BACKEND, params=params, version_mismatch_action="warn")
    yield session
    session.close()


@pytest.fixture
def session(live_session):
    """The shared live session, with no images open at the start of the test."""
    for image in live_session.images():
        image.close()
    return live_session
