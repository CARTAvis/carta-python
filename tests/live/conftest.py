"""Fixtures for the live tests, which run carta-python against a real CARTA backend and frontend in headless Chrome.

They are skipped unless ``CARTA_LIVE_BACKEND`` gives the path of a ``carta_backend`` executable. See the
development guide for the other environment variables.
"""

import contextlib
import os

import pytest


def _absolute(path):
    """A path with a folder, made absolute, because the backend starts in another folder; a bare name is kept."""
    return os.path.abspath(path) if path and os.path.dirname(path) else path


BACKEND = _absolute(os.environ.get("CARTA_LIVE_BACKEND"))
FRONTEND = os.path.abspath(os.environ["CARTA_LIVE_FRONTEND"]) if os.environ.get("CARTA_LIVE_FRONTEND") else None
CHROMEDRIVER = os.environ.get("CARTA_LIVE_CHROMEDRIVER")
PORT = os.environ.get("CARTA_LIVE_PORT")
HAS_SURVEY_OPTION = os.environ.get("CARTA_LIVE_HIPS_SERVICE") == "1"


def backend_params(data_folder, survey_service=None):
    """The backend parameters, apart from those which carta-python adds.

    The backend only listens on this computer and only reads the test images, and it ignores the user's and the
    system's CARTA configuration files, so that their folders, host and port do not apply. It uses
    ``CARTA_LIVE_PORT``, or else the first free port from 3002.
    """
    params = ["--host", "127.0.0.1", "--top_level_folder", str(data_folder), "--no_user_config", "--no_system_config"]
    if FRONTEND:
        params += ["--frontend_folder", FRONTEND]
    if PORT:
        params += ["--port", PORT]
    if survey_service:
        params += ["--hips-service", survey_service]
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
    data.write_all(folder)
    return folder


@contextlib.contextmanager
def _home(folder):
    """Set ``HOME`` to *folder* while the backend starts, so that it reads and saves the CARTA preferences there."""
    home = os.environ.get("HOME")
    os.environ["HOME"] = str(folder)
    try:
        yield
    finally:
        if home is None:
            del os.environ["HOME"]
        else:
            os.environ["HOME"] = home


def _start_session(data_folder, home_folder, survey_service=None):
    """A session with a new backend and a new headless Chrome.

    The backend gets an empty home folder, so that it uses the default CARTA preferences rather than those of the user
    who runs the tests, such as the theme, the panels or the spectral matching, and does not change them.
    """
    from carta.browser import Chrome
    from carta.session import Session

    # Chrome is started first, so that Selenium Manager uses the user's own home folder.
    browser = Chrome(driver_path=CHROMEDRIVER) if CHROMEDRIVER else Chrome()
    with _home(home_folder):
        return Session.start_and_create(
            browser,
            executable_path=BACKEND,
            params=backend_params(data_folder, survey_service),
            version_mismatch_action="warn",
        )


@pytest.fixture(scope="session")
def survey_service(live_data):
    """A service for images of sky surveys in this test run, or ``None`` if the backend cannot use another one than the real one."""
    if not HAS_SURVEY_OPTION:
        yield None
        return
    from tests.live.surveys import SurveyService

    with SurveyService(live_data / "image.fits") as service:
        yield service


@pytest.fixture(scope="session")
def live_session(live_data, survey_service, tmp_path_factory):
    """A session shared by all live tests."""
    address = survey_service and survey_service.address
    session = _start_session(live_data, tmp_path_factory.mktemp("carta-live-home"), address)
    yield session
    session.close()


@pytest.fixture
def session(live_session):
    """The shared live session, with no images open at the start of the test.

    Only the images are closed. A test which changes other state, such as color blendings, the viewer grid or the
    CARTA preferences, must restore it, because the later tests share the session.
    """
    for image in live_session.images():
        image.close()
    return live_session
