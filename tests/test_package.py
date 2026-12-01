import importlib.metadata
import pathlib

import carta
from carta.browser import Chrome
from carta.protocol import Protocol
from carta.session import Session
from carta.token import BackendToken, ControllerToken


def test_top_level_exports():
    assert carta.Session is Session
    assert carta.Chrome is Chrome
    assert carta.BackendToken is BackendToken
    assert carta.ControllerToken is ControllerToken
    assert carta.Protocol is Protocol
    assert isinstance(carta.__version__, str)
    assert carta.__version__
    assert set(carta.__all__) == {
        "BackendToken",
        "Chrome",
        "ControllerToken",
        "Protocol",
        "Session",
        "__version__",
    }


def test_load_version_prefers_installed_metadata(mocker):
    mocker.patch.object(importlib.metadata, "version", return_value="2.1.0")
    assert carta._load_version() == "2.1.0"


def test_load_version_falls_back_to_version_file(mocker):
    mocker.patch.object(
        importlib.metadata,
        "version",
        side_effect=importlib.metadata.PackageNotFoundError("carta-python"),
    )
    expected = (
        (pathlib.Path(carta.__file__).resolve().parent.parent / "VERSION.txt").read_text(encoding="utf-8").strip()
    )
    assert carta._load_version() == expected


def test_load_version_falls_back_when_version_file_missing(mocker):
    mocker.patch.object(
        importlib.metadata,
        "version",
        side_effect=importlib.metadata.PackageNotFoundError("carta-python"),
    )
    mocker.patch.object(pathlib.Path, "is_file", return_value=False)
    assert carta._load_version() == "0.0.0"
