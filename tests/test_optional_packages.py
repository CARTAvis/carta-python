"""Tests of carta-python without the optional packages: numpy, astropy, selenium, websocket-client and keyring.

The other test files skip the tests which need these packages when they are missing. The tests here hide the
packages, so that they also run where the packages are installed.
"""

import subprocess
import sys
import textwrap

import pytest

from carta.constants import CoordinateSystem as CS, SpatialAxis as SA
from carta.units import WorldValue

OPTIONAL_PACKAGES = ("numpy", "astropy", "selenium", "websocket", "keyring", "mcp")


@pytest.fixture
def without_optional_packages(monkeypatch):
    """Make every import of an optional package fail in this test."""
    for name in list(sys.modules):
        if name.split(".")[0] in OPTIONAL_PACKAGES:
            monkeypatch.setitem(sys.modules, name, None)
    for name in OPTIONAL_PACKAGES:
        monkeypatch.setitem(sys.modules, name, None)


def test_every_module_imports_without_optional_packages():
    script = textwrap.dedent(
        f"""
        import importlib
        import importlib.abc
        import pkgutil
        import sys

        OPTIONAL = {OPTIONAL_PACKAGES!r}

        class HideOptionalPackages(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in OPTIONAL:
                    raise ModuleNotFoundError(f"No module named {{name!r}}", name=name)

        sys.meta_path.insert(0, HideOptionalPackages())

        import carta

        for module in pkgutil.walk_packages(carta.__path__, "carta."):
            # The first runs the command, and the second is only imported by it, because it needs an optional package.
            if module.name not in ("carta.__main__", "carta._mcp"):
                importlib.import_module(module.name)
        assert not [name for name in sys.modules if name.split(".")[0] in OPTIONAL]
        """
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def test_world_value_to_quantity_needs_astropy(without_optional_packages):
    value = WorldValue(187.5, SA.X, CS.ICRS)
    assert str(value) == "187.5deg"
    with pytest.raises(ImportError):
        value.to_quantity()


def test_profile_values_are_lists_and_tables_need_astropy(without_optional_packages):
    from carta.results import SpatialProfile

    result = {
        "fileId": 0,
        "regionId": 3,
        "channel": 2,
        "stokes": "I",
        "x": [-1.0, 0.0, 1.0],
        "xUnit": "arcsec",
        "xType": "Offset",
        "y": [0.1, None, 0.3],
        "yUnit": "Jy/beam",
        "width": 3,
    }
    profile = SpatialProfile._from_frontend(result)
    assert profile.y == [0.1, None, 0.3]
    assert profile.to_dict()["y"] == [0.1, None, 0.3]
    with pytest.raises(ImportError):
        profile.to_astropy()
