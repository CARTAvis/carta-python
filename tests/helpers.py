"""Helpers shared by test modules. Fixtures belong in conftest.py."""

import importlib.util
import pathlib

import pytest


SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"


def load_script(name):
    """Import a script from the scripts directory as a module."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Later:
    """A test parameter which needs optional packages, so it is made only when its test runs.

    ``make`` gets the imported modules as arguments. Without one of them, the test with this parameter is skipped and
    the other parameters still run. ``conftest.py`` makes the value.

    A ``Later`` must be the whole value of a parameter of the test function. Inside a tuple or a list, or as the
    parameter of a fixture, it is not made, and the code gets the ``Later`` object itself.
    """

    def __init__(self, make, *modules):
        self.make = make
        self.modules = modules

    def value(self):
        """Import the modules and make the value, or skip the test if a module is missing."""
        return self.make(*(pytest.importorskip(module) for module in self.modules))


def with_numpy(make):
    """A parameter made with numpy, for example ``with_numpy(lambda np: np.int64(3))``."""
    return Later(make, "numpy")


def with_units(make):
    """A parameter made with ``astropy.units``, for example ``with_units(lambda u: 2 * u.arcsec)``."""
    return Later(make, "astropy.units")


def with_astropy(make):
    """A parameter made with ``astropy.units`` and ``astropy.coordinates``.

    For example ``with_astropy(lambda u, coords: coords.SkyCoord(1 * u.deg, 2 * u.deg))``.
    """
    return Later(make, "astropy.units", "astropy.coordinates")
