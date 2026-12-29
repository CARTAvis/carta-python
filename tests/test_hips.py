import pytest

from carta.constants import HipsProjection
from carta.image import Image
from carta.jobs import ScriptingJob
from carta.util import CartaValidationFailed

QUERY = {"survey": "CDS/P/DSS2/red", "width": 100, "height": 80, "fov": "30arcmin"}
SETTINGS = {
    "survey": "CDS/P/DSS2/red",
    "width": 100,
    "height": 80,
    "fov": 0.5,
    "projection": "TAN",
    "coordinateSystem": "icrs",
    "rotationAngle": 0,
}


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


def test_open_by_object(session, call_action):
    call_action.side_effect = [
        {"id": 4, "status": "running"},
        {"id": 4, "status": "done", "progress": 1, "error": None, "result": {"fileId": 7}},
        None,
    ]
    image = session.open_hips_image(**QUERY, object_name="M 51")
    assert isinstance(image, Image) and image.image_id == 7
    assert call_action.call_args_list[0].args == ("scripting.startHipsImage", {**SETTINGS, "objectName": "M 51"})


def test_open_by_center(session, call_action):
    call_action.return_value = {"id": 4, "status": "running"}
    job = session.open_hips_image(
        **QUERY, center=(10, -20), projection="SIN", coordinate_system="galactic", rotation=30, wait=False
    )
    assert isinstance(job, ScriptingJob)
    expected = {"projection": HipsProjection.SIN, "coordinateSystem": "galactic", "rotationAngle": 30}
    call_action.assert_called_once_with(
        "scripting.startHipsImage",
        {**SETTINGS, **expected, "center": {"ra": 10, "dec": -20}},
        response_expected=True,
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"object_name": " "},
        {"object_name": "M 51", "center": (1, 2)},
        {"center": (1, 91)},
        {"object_name": "M 51", "projection": "FLAT"},
        {"object_name": "M 51", "coordinate_system": "fk5"},
    ],
)
def test_wrong_settings(session, call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        session.open_hips_image(**QUERY, **kwargs)
    call_action.assert_not_called()
