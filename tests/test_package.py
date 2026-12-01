import importlib
import importlib.metadata

import carta
from carta.browser import Chrome
from carta.constants import VersionMismatchAction
from carta.session import Session
from carta.token import BackendToken, ControllerToken
from carta.util import CartaScriptingException


def test_top_level_exports():
    assert carta.Session is Session
    assert carta.Chrome is Chrome
    assert carta.BackendToken is BackendToken
    assert carta.ControllerToken is ControllerToken
    assert carta.VersionMismatchAction is VersionMismatchAction
    assert carta.CartaScriptingException is CartaScriptingException
    assert set(carta.__all__) == {
        "BackendToken",
        "CartaScriptingException",
        "Chrome",
        "ControllerToken",
        "Session",
        "VersionMismatchAction",
    }


def test_version_comes_from_package_metadata():
    assert carta.__version__ == importlib.metadata.version("carta-python")


def test_version_when_package_is_not_installed(mocker):
    mocker.patch.object(
        importlib.metadata,
        "version",
        side_effect=importlib.metadata.PackageNotFoundError("carta-python"),
    )
    try:
        importlib.reload(carta)
        assert carta.__version__ == "0+unknown"
    finally:
        mocker.stopall()
        importlib.reload(carta)
