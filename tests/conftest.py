# Shared fixtures

import pytest

from carta.session import Session
from carta.image import Image

from tests.helpers import Later


@pytest.fixture(autouse=True)
def isolated_logins(tmp_path_factory, monkeypatch):
    """Keep every test away from the user's stored controller logins and keyring."""
    config_dir = tmp_path_factory.mktemp("carta-python-config")
    monkeypatch.setenv("CARTA_PYTHON_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("CARTA_REFRESH_TOKEN", raising=False)
    monkeypatch.setattr("carta.auth._keyring_module", lambda: None)
    monkeypatch.setattr("carta.auth._refresh_urls", {})
    return config_dir


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    """Make the parameters which need optional packages just before the test runs."""
    for name, value in list(pyfuncitem.funcargs.items()):
        if isinstance(value, Later):
            pyfuncitem.funcargs[name] = value.value()


@pytest.fixture
def session():
    return Session(0, None)


@pytest.fixture
def image(session):
    return Image(session, 0)


@pytest.fixture
def mock_get_value(mocker):
    def func(obj):
        return mocker.patch.object(obj, "get_value")

    return func


@pytest.fixture
def mock_call_action(mocker):
    def func(obj):
        return mocker.patch.object(obj, "call_action")

    return func


@pytest.fixture
def mock_property(mocker):
    def func_outer(class_path):
        def func_inner(property_name, mock_value):
            return mocker.patch(
                f"{class_path}.{property_name}", new_callable=mocker.PropertyMock, return_value=mock_value
            )

        return func_inner

    return func_outer


@pytest.fixture
def mock_method(mocker):
    def func_outer(obj):
        def func_inner(method_name, return_values):
            return mocker.patch.object(obj, method_name, side_effect=return_values)

        return func_inner

    return func_outer


@pytest.fixture
def strict_mode():
    """Enable strict units for one test."""
    from carta.units import set_strict_units

    set_strict_units(True)
    yield
    set_strict_units(False)
