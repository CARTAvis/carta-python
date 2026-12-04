"""Fixtures for the live tests, which run carta-python against a real CARTA backend and frontend in headless Chrome.

They are skipped unless ``CARTA_LIVE_BACKEND`` gives the path of a ``carta_backend`` executable. See the
development guide for the other environment variables.
"""

import os

import pytest

BACKEND = os.environ.get("CARTA_LIVE_BACKEND")
FRONTEND = os.environ.get("CARTA_LIVE_FRONTEND")
CHROMEDRIVER = os.environ.get("CARTA_LIVE_CHROMEDRIVER")
PORT = os.environ.get("CARTA_LIVE_PORT")


def backend_params(data_folder):
    """The backend parameters, apart from those which carta-python adds.

    The backend only listens on this computer and only reads the test images, and it ignores the user's and the
    system's CARTA configuration files, so that their folders, host and port do not apply. It uses the first free
    port from 3002 unless ``CARTA_LIVE_PORT`` is set.
    """
    params = ["--host", "127.0.0.1", "--top_level_folder", str(data_folder), "--no_user_config", "--no_system_config"]
    if FRONTEND:
        params += ["--frontend_folder", FRONTEND]
    if PORT:
        params += ["--port", PORT]
    return [*params, str(data_folder)]


@pytest.fixture(scope="session")
def live_data(tmp_path_factory):
    """A folder with the test images, which is the top-level and the starting folder of the backend.

    The backend gives paths relative to its top-level folder, so the tests open the images by their file names.
    """
    if not BACKEND:
        pytest.skip("set CARTA_LIVE_BACKEND to run the live tests")
    # The live tests were asked for, so a missing package is an error, not a reason to skip them.
    from tests.live import data

    folder = tmp_path_factory.mktemp("carta-live-data")
    data.write_cube(folder / "cube.fits")
    data.write_image(folder / "image.fits")
    return folder


@pytest.fixture(scope="session")
def live_session(live_data):
    """A session with a new backend and a new headless Chrome, shared by all live tests."""
    from carta.browser import Chrome
    from carta.session import Session

    browser = Chrome(driver_path=CHROMEDRIVER) if CHROMEDRIVER else Chrome()
    session = Session.start_and_create(
        browser, executable_path=BACKEND, params=backend_params(live_data), version_mismatch_action="warn"
    )
    yield session
    session.close()


@pytest.fixture
def session(live_session):
    """The shared live session, with no images open at the start of the test.

    Only the images are closed. A test which changes other state, such as color blendings, the viewer grid or the
    CARTA preferences, must restore it, because the later tests share the session, and the backend saves the
    preferences of the user who runs it.
    """
    for image in live_session.images():
        image.close()
    return live_session
