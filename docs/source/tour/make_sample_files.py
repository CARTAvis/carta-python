"""Write the small files of the tour into a folder. It needs astropy.

Run it as::

    python make_sample_files.py FOLDER
"""

import pathlib

import numpy as np
from astropy import units as u
from astropy.io import fits
from astropy.table import Table

SIZE = 128
CHANNELS = 40
PIXEL = 0.5 / 3600  # degrees
CENTER = (270.0, -22.0)  # right ascension and declination in degrees
REST_FREQUENCY = 230.538e9  # CO 2-1, in Hz
CHANNEL_WIDTH = 0.4e6  # Hz, about 0.5 km/s


def sky_header():
    """The header of the two sky axes and the beam."""
    header = fits.Header()
    header["BUNIT"] = "Jy/beam"
    header["BMAJ"], header["BMIN"], header["BPA"] = 6 * PIXEL, 4 * PIXEL, 30.0
    header["RADESYS"] = "ICRS"
    for axis, name, value, step in ((1, "RA---SIN", CENTER[0], -PIXEL), (2, "DEC--SIN", CENTER[1], PIXEL)):
        header[f"CTYPE{axis}"], header[f"CUNIT{axis}"] = name, "deg"
        header[f"CRVAL{axis}"], header[f"CDELT{axis}"], header[f"CRPIX{axis}"] = value, step, SIZE / 2 + 0.5
    return header


def gaussian(x0, y0, width):
    """A round Gaussian source with the peak 1."""
    y, x = np.mgrid[:SIZE, :SIZE]
    return np.exp(-((x - x0) ** 2 + (y - y0) ** 2) / (2 * width**2))


def write_files(folder):
    """Write cube.fits, continuum.fits, polarization.fits and sources.vot."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(1)
    middle = (SIZE - 1) / 2

    # A line whose position moves with the channel, as in a rotating disk
    cube = rng.normal(0, 0.02, (CHANNELS, SIZE, SIZE))
    for channel in range(CHANNELS):
        offset = channel - (CHANNELS - 1) / 2
        cube[channel] += np.exp(-(offset**2) / (2 * 6**2)) * gaussian(middle + 2 * offset, middle + offset, 7)
    header = sky_header()
    header["CTYPE3"], header["CUNIT3"], header["RESTFRQ"] = "FREQ", "Hz", REST_FREQUENCY
    header["CRVAL3"], header["CDELT3"], header["CRPIX3"] = REST_FREQUENCY, -CHANNEL_WIDTH, (CHANNELS + 1) / 2
    fits.writeto(folder / "cube.fits", cube.astype("float32"), header, overwrite=True)

    # Two continuum sources
    continuum = rng.normal(0, 0.01, (SIZE, SIZE)) + gaussian(50, 60, 5) + 0.5 * gaussian(85, 75, 4)
    fits.writeto(folder / "continuum.fits", continuum.astype("float32"), sky_header(), overwrite=True)

    # Stokes I, Q and U of a source whose polarization angle turns with the position
    y, x = np.mgrid[:SIZE, :SIZE]
    angle = np.arctan2(y - middle, x - middle)
    total = gaussian(middle, middle, 15)
    stokes = np.stack([total, 0.2 * total * np.cos(2 * angle), 0.2 * total * np.sin(2 * angle)])[:, np.newaxis]
    header = sky_header()
    header["CTYPE3"], header["CUNIT3"], header["CRVAL3"], header["CDELT3"], header["CRPIX3"] = (
        "FREQ",
        "Hz",
        REST_FREQUENCY,
        1e9,
        1.0,
    )
    header["CTYPE4"], header["CRVAL4"], header["CDELT4"], header["CRPIX4"] = "STOKES", 1.0, 1.0, 1.0
    fits.writeto(folder / "polarization.fits", stokes.astype("float32"), header, overwrite=True)

    # A catalog of five sources around the center
    table = Table()
    table["RA"] = (CENTER[0] + np.array([-40, -15, 0, 20, 45]) * PIXEL) * u.deg
    table["DEC"] = (CENTER[1] + np.array([30, -20, 0, 15, -35]) * PIXEL) * u.deg
    table["Mag"] = np.array([10.0, 11.0, 12.0, 13.0, 14.0]) * u.mag
    table.write(folder / "sources.vot", format="votable", overwrite=True)


if __name__ == "__main__":
    import sys

    write_files(sys.argv[1])
