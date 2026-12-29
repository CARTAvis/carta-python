import ast
import importlib
import importlib.metadata
import pathlib
import subprocess
import sys
from unittest import mock

import pytest

import carta
from carta.browser import Chrome
from carta.constants import VersionMismatchAction
from carta.session import Session
from carta.token import BackendToken, ControllerToken
from carta.util import CartaScriptingException


TOP_LEVEL_EXCEPTIONS = [
    "CartaActionFailed",
    "CartaBadID",
    "CartaBadIndex",
    "CartaBadRequest",
    "CartaBadResponse",
    "CartaBadSession",
    "CartaBadToken",
    "CartaBadUrl",
    "CartaConnectionError",
    "CartaJobCancelled",
    "CartaJobFailed",
    "CartaJobTimeout",
    "CartaLoginFailed",
    "CartaMissingResponse",
    "CartaRequestFailed",
    "CartaScriptingException",
    "CartaStoppedByUser",
    "CartaTimeout",
    "CartaUnsupportedVersion",
    "CartaValidationFailed",
]

TOP_LEVEL_ENUMS = [
    "Auto",
    "Colormap",
    "ContourDashMode",
    "CoordinateSystem",
    "FileType",
    "JobStatus",
    "NumberFormat",
    "PaletteColor",
    "PanelMode",
    "Polarization",
    "RegionType",
    "Scaling",
    "SmoothingMode",
    "SpectralSystem",
    "SpectralType",
    "SpectralUnit",
    "VersionMismatchAction",
]


def test_top_level_exports():
    assert carta.Session is Session
    assert carta.Chrome is Chrome
    assert carta.BackendToken is BackendToken
    assert carta.ControllerToken is ControllerToken
    assert carta.VersionMismatchAction is VersionMismatchAction
    assert carta.CartaScriptingException is CartaScriptingException
    assert set(carta.__all__) == {
        "BackendToken",
        "Chrome",
        "ColorBlending",
        "ControllerToken",
        "Gaussian",
        "Image",
        "Job",
        "Line",
        "Region",
        "Session",
        "WorldValue",
        "agent_guide",
        "capabilities",
        "set_strict_units",
        "strict_units",
        *TOP_LEVEL_EXCEPTIONS,
        *TOP_LEVEL_ENUMS,
    }
    assert carta.WorldValue is carta.units.WorldValue
    assert carta.set_strict_units is carta.units.set_strict_units
    assert carta.strict_units is carta.units.strict_units
    assert carta.Image is carta.image.Image
    assert carta.ColorBlending is carta.color_blending.ColorBlending
    assert carta.Region is carta.region.Region
    assert carta.Gaussian is carta.fitting.Gaussian
    assert carta.Line is carta.profiles.Line


@pytest.mark.parametrize("name", TOP_LEVEL_EXCEPTIONS)
def test_top_level_exceptions_are_the_util_classes(name):
    assert getattr(carta, name) is getattr(carta.util, name)


def test_every_util_exception_is_exported():
    exceptions = {
        name
        for name, value in vars(carta.util).items()
        if isinstance(value, type) and issubclass(value, CartaScriptingException) and not name.startswith("_")
    }
    assert exceptions == set(TOP_LEVEL_EXCEPTIONS)


@pytest.mark.parametrize("name", TOP_LEVEL_ENUMS)
def test_top_level_enums_are_the_constants(name):
    assert getattr(carta, name) is getattr(carta.constants, name)


def test_version_comes_from_package_metadata():
    assert carta.__version__ == importlib.metadata.version("carta-python")


def test_version_when_package_is_not_installed():
    not_found = importlib.metadata.PackageNotFoundError("carta-python")
    try:
        with mock.patch.object(importlib.metadata, "version", side_effect=not_found):
            importlib.reload(carta)
            assert carta.__version__ == "0+unknown"
    finally:
        importlib.reload(carta)


@pytest.mark.parametrize("module", ["carta", "carta.browser", "carta.session", "carta._launch"])
def test_module_imports_in_fresh_interpreter(module):
    subprocess.run([sys.executable, "-c", f"import {module}"], check=True)


@pytest.mark.parametrize("module", ["session", "_launch"])
def test_session_assembly_does_not_import_browser(module):
    source = (pathlib.Path(carta.__file__).parent / f"{module}.py").read_text()
    tree = ast.parse(source)
    # Imports which only type checkers run are allowed.
    type_checking_only = {
        id(child)
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
        for statement in node.body
        for child in ast.walk(statement)
    }
    imported = set()
    for node in ast.walk(tree):
        if id(node) in type_checking_only:
            continue
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            package = "carta." * node.level if node.level else ""
            base = f"{package}{node.module}" if node.module else package.rstrip(".")
            imported.add(base)
            imported.update(f"{base}.{alias.name}" for alias in node.names)

    # Covers "from .browser import ...", "from . import browser" and "import carta.browser".
    assert not {name for name in imported if name == "carta.browser" or name.startswith("carta.browser.")}


def test_package_imports_without_docstrings():
    # python -OO removes docstrings, which some decorators edit at import time.
    result = subprocess.run(
        [sys.executable, "-OO", "-c", "import carta, carta.browser, carta.session"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
