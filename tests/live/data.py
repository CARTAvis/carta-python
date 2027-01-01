"""Small FITS files for the live tests, made when the tests start, so that the tests need no data files.

:obj:`write_all` writes every file into a folder. The images have a Gaussian source on a 64 x 48 sky grid. Besides an
ordinary cube and a 2D image there are images with the cases which scripts most often meet: no rest frequency, no
spectral axis, a single channel, four polarizations, a spectral axis which is not the third axis, a second cube
whose channels are shifted against the first, and an image without world coordinates.
"""

REST_FREQUENCY = 230.538e9
"""The rest frequency of the cubes, in Hz (CO 2-1)."""

CHANNEL_WIDTH = -1e6
"""The width of a channel of the cubes, in Hz. The frequency decreases with the channel, as in many ALMA cubes."""

WIDTH = 64
HEIGHT = 48
"""The size of the images in pixels. They are not square, so that a swap of width and height is noticed."""

CHANNELS = 16
"""The number of channels of the cubes."""

MATCHING_SHIFT = 3
"""The number of channels by which the channels of ``matching-cube.fits`` are shifted against ``cube.fits``.

Channel ``c`` of ``cube.fits`` has the frequency of channel ``c + MATCHING_SHIFT`` of ``matching-cube.fits``.
"""

SPEED_OF_LIGHT = 299792458.0
"""The speed of light in m/s."""


def frequency(channel, shift=0):
    """The frequency in Hz of a channel of the cubes, or of ``matching-cube.fits`` with ``shift=MATCHING_SHIFT``."""
    return REST_FREQUENCY + (channel + 1 - ((CHANNELS + 1) / 2 + shift)) * CHANNEL_WIDTH


def velocity(channel):
    """The radio velocity in km/s of a channel of ``cube.fits``."""
    return SPEED_OF_LIGHT * (1 - frequency(channel) / REST_FREQUENCY) / 1e3


POLARIZATIONS = ("I", "Q", "U", "V")
"""The polarizations of ``iquv.fits``, in order. The source in each is fainter than in the one before."""

FILES = (
    "cube.fits",
    "image.fits",
    "no-rest.fits",
    "no-spectral.fits",
    "single-channel.fits",
    "iquv.fits",
    "swapped.fits",
    "matching-cube.fits",
    "no-wcs.fits",
    "galactic.fits",
    "rotated.fits",
    "fk5-1975.fits",
    "fk4-1975.fits",
    "catalog.vot",
)
"""The files which :obj:`write_all` writes."""

CATALOG_ROWS = 10
"""The number of sources of ``catalog.vot``. Source ``i`` has the magnitude ``10 + i``."""


def _source(width, height, channels, polarizations=1):
    """Data with axes (polarization, channel, y, x), with a Gaussian source which moves and changes brightness from
    channel to channel, and is fainter in each polarization than in the one before."""
    import numpy as np

    y, x = np.mgrid[0:height, 0:width]
    data = np.empty((polarizations, channels, height, width), dtype=np.float32)
    for channel in range(channels):
        cx = width / 4 + channel * width / (2 * max(channels, 2))
        peak = 1 + np.sin(np.pi * channel / max(channels - 1, 1))
        plane = peak * np.exp(-((x - cx) ** 2 + (y - height / 2) ** 2) / (2 * (height / 8) ** 2))
        for polarization in range(polarizations):
            data[polarization, channel] = plane / (polarization + 1)
    return data


def _axis(header, number, ctype, crval, cdelt, crpix, cunit=None):
    header[f"CTYPE{number}"] = ctype
    header[f"CRVAL{number}"] = crval
    header[f"CDELT{number}"] = cdelt
    header[f"CRPIX{number}"] = crpix
    if cunit:
        header[f"CUNIT{number}"] = cunit


def _header(fits, width=WIDTH, height=HEIGHT, spatial_axes=(1, 2)):
    """A header with the sky axes, the beam and the flux unit."""
    header = fits.Header()
    header["BUNIT"] = "Jy/beam"
    ra, dec = spatial_axes
    _axis(header, ra, "RA---SIN", 270.0, -0.1 / 3600, (width + 1) / 2, "deg")
    _axis(header, dec, "DEC--SIN", -22.0, 0.1 / 3600, (height + 1) / 2, "deg")
    header["RADESYS"] = "ICRS"
    header["BMAJ"] = 0.5 / 3600
    header["BMIN"] = 0.4 / 3600
    header["BPA"] = 30.0
    return header


def _frequency_axis(header, number, channels, shift=0, rest=True):
    """A frequency axis whose channel ``c + shift`` has the frequency of channel ``c`` of an axis without a shift."""
    _axis(header, number, "FREQ", REST_FREQUENCY, CHANNEL_WIDTH, (channels + 1) / 2 + shift, "Hz")
    header["SPECSYS"] = "LSRK"
    if rest:
        header["RESTFRQ"] = REST_FREQUENCY


def write_cube(path, channels=CHANNELS, *, rest=True, spectral=True, shift=0):
    """Write a cube with a frequency axis as the third axis.

    Parameters
    ----------
    path : path
        The file to write.
    channels : int
        The number of channels.
    rest : bool
        Whether the cube has a rest frequency, so that the channels have velocities too.
    spectral : bool
        Whether the third axis is a frequency axis. Without it, the third axis has no type.
    shift : int
        The number of channels by which the channels are shifted against those of a cube without a shift.
    """
    from astropy.io import fits

    data = _source(WIDTH, HEIGHT, channels)[0]
    header = _header(fits)
    if spectral:
        _frequency_axis(header, 3, channels, shift, rest)
    fits.PrimaryHDU(data, header).writeto(path, overwrite=True)


def write_image(path):
    """Write a 2D image with a Gaussian source."""
    from astropy.io import fits

    data = _source(WIDTH, HEIGHT, 1)[0, 0]
    fits.PrimaryHDU(data, _header(fits)).writeto(path, overwrite=True)


def write_rotated_image(path):
    """Write an image of the same sky and source as ``image.fits``, with pixels of twice the size and turned by 90 degrees."""
    from astropy.io import fits

    header = _header(fits, HEIGHT // 2, WIDTH // 2)
    header["CDELT1"] *= 2
    header["CDELT2"] *= 2
    header["PC1_1"], header["PC1_2"], header["PC2_1"], header["PC2_2"] = 0.0, 1.0, -1.0, 0.0
    # The middle of the image has the same position, and a step to the right here is a step up or down there.
    data = _source(WIDTH, HEIGHT, 1)[0, 0]
    small = (data[::2, ::2] + data[1::2, ::2] + data[::2, 1::2] + data[1::2, 1::2]) / 4
    fits.PrimaryHDU(small.T[:, ::-1], header).writeto(path, overwrite=True)


def write_galactic_image(path):
    """Write a 2D image with the galactic coordinates (30, 5) in its middle."""
    from astropy.io import fits

    header = _header(fits)
    del header["RADESYS"]
    _axis(header, 1, "GLON-SIN", 30.0, -0.1 / 3600, (WIDTH + 1) / 2, "deg")
    _axis(header, 2, "GLAT-SIN", 5.0, 0.1 / 3600, (HEIGHT + 1) / 2, "deg")
    fits.PrimaryHDU(_source(WIDTH, HEIGHT, 1)[0, 0], header).writeto(path, overwrite=True)


def write_image_of_1975(path, system):
    """Write a 2D image with the coordinates (270, -22) in its middle, in FK5 or FK4 with the equinox 1975."""
    from astropy.io import fits

    header = _header(fits)
    header["RADESYS"] = system
    header["EQUINOX"] = 1975.0
    header["MJD-OBS"] = 42413.0
    fits.PrimaryHDU(_source(WIDTH, HEIGHT, 1)[0, 0], header).writeto(path, overwrite=True)


def write_image_without_wcs(path):
    """Write a 2D image with a Gaussian source and no world coordinates."""
    from astropy.io import fits

    header = fits.Header()
    header["BUNIT"] = "Jy/beam"
    fits.PrimaryHDU(_source(WIDTH, HEIGHT, 1)[0, 0], header).writeto(path, overwrite=True)


def write_iquv(path, channels=4):
    """Write a cube with a Stokes axis of the polarizations I, Q, U and V as the fourth axis."""
    from astropy.io import fits

    data = _source(WIDTH, HEIGHT, channels, len(POLARIZATIONS))
    header = _header(fits)
    _frequency_axis(header, 3, channels)
    _axis(header, 4, "STOKES", 1, 1, 1)
    fits.PrimaryHDU(data, header).writeto(path, overwrite=True)


def write_swapped(path, channels=CHANNELS):
    """Write a cube whose axes are RA, frequency and Dec, so that the spectral axis is the second axis."""
    import numpy as np
    from astropy.io import fits

    # (channel, y, x) -> (y, channel, x), which FITS gives as NAXIS1 = x, NAXIS2 = channel, NAXIS3 = y.
    data = np.ascontiguousarray(_source(WIDTH, HEIGHT, channels)[0].transpose(1, 0, 2))
    header = _header(fits, spatial_axes=(1, 3))
    _frequency_axis(header, 2, channels)
    fits.PrimaryHDU(data, header).writeto(path, overwrite=True)


def write_catalog(path):
    """Write a VOTable catalog of sources inside ``image.fits``, with ICRS positions in degrees, a magnitude and a name."""
    import numpy as np
    from astropy.io.votable import from_table
    from astropy.table import Table

    i = np.arange(CATALOG_ROWS)
    # Up to 2 arcsec from the center of the images, whose pixels are 0.1 arcsec.
    ra = 270.0 + (i - 4.5) * 0.4 / 3600 / np.cos(np.radians(22.0))
    dec = -22.0 + (i % 3 - 1) * 0.8 / 3600
    table = Table({"RA": ra, "DEC": dec, "Jmag": 10.0 + i, "Name": np.array([f"src{n}" for n in i], dtype="S")})
    table["RA"].unit = "deg"
    table["DEC"].unit = "deg"
    table["Jmag"].unit = "mag"
    votable = from_table(table)
    votable.resources[0].tables[0].fields[0].ucd = "pos.eq.ra;meta.main"
    votable.resources[0].tables[0].fields[1].ucd = "pos.eq.dec;meta.main"
    votable.to_xml(str(path))


def write_all(folder):
    """Write all the files of :obj:`FILES` into *folder*."""
    write_cube(folder / "cube.fits")
    write_image(folder / "image.fits")
    write_cube(folder / "no-rest.fits", rest=False)
    write_cube(folder / "no-spectral.fits", spectral=False)
    write_cube(folder / "single-channel.fits", channels=1)
    write_iquv(folder / "iquv.fits")
    write_swapped(folder / "swapped.fits")
    write_cube(folder / "matching-cube.fits", shift=MATCHING_SHIFT)
    write_image_without_wcs(folder / "no-wcs.fits")
    write_rotated_image(folder / "rotated.fits")
    write_galactic_image(folder / "galactic.fits")
    write_image_of_1975(folder / "fk5-1975.fits", "FK5")
    write_image_of_1975(folder / "fk4-1975.fits", "FK4")
    write_catalog(folder / "catalog.vot")
