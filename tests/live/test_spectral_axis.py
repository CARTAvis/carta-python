"""Live tests of the spectral system and the spectral coordinate, and of what CARTA refuses."""

import pytest

from carta.constants import SpectralSystem, SpectralType, SpectralUnit
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


def test_spectral_coordinate(session):
    cube = session.open_image("cube.fits")
    for spectral_type in sorted(cube.spectral_coordinate_types_supported):
        cube.set_spectral_coordinate(spectral_type)
        assert cube.spectral_coordinate == (spectral_type, spectral_type.default_unit)
        for unit in spectral_type.units:
            cube.set_spectral_coordinate(spectral_type, unit)
            assert cube.spectral_coordinate == (spectral_type, unit)
    with pytest.raises(CartaValidationFailed, match="cannot have the unit Hz") as e:
        cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.HZ)
    assert e.value.parameter == "spectral_unit"


def test_spectral_system(session):
    cube = session.open_image("cube.fits")
    supported = cube.spectral_systems_supported
    for system in supported:
        cube.set_spectral_system(system)
        assert cube.spectral_system is system
    for system in set(SpectralSystem) - supported:
        with pytest.raises(CartaValidationFailed, match="cannot use the spectral system") as e:
            cube.set_spectral_system(system)
        assert e.value.parameter == "spectral_system"


def test_an_image_without_a_spectral_axis(session):
    image = session.open_image("image.fits")
    with pytest.raises(CartaValidationFailed, match="no spectral axis"):
        image.set_spectral_coordinate(SpectralType.FREQ)
    with pytest.raises(CartaValidationFailed, match="no spectral system"):
        image.set_spectral_system(SpectralSystem.LSRK)
