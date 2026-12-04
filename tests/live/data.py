"""Small FITS files for the live tests, made when the tests start, so that the tests need no data files."""

REST_FREQUENCY = 230.538e9
"""The rest frequency of the cube, in Hz (CO 2-1)."""

CHANNEL_WIDTH = -1e6
"""The width of a channel of the cube, in Hz. The frequency decreases with the channel, as in many ALMA cubes."""

WIDTH = 64
HEIGHT = 48
"""The size of the images in pixels. They are not square, so that a swap of width and height is noticed."""

CHANNELS = 16
"""The number of channels of the cube."""


def _header(fits, shape):
    header = fits.Header()
    header["BUNIT"] = "Jy/beam"
    for axis, (ctype, crval, cdelt, cunit) in enumerate(
        [("RA---SIN", 270.0, -0.1 / 3600, "deg"), ("DEC--SIN", -22.0, 0.1 / 3600, "deg")], start=1
    ):
        header[f"CTYPE{axis}"] = ctype
        header[f"CRVAL{axis}"] = crval
        header[f"CDELT{axis}"] = cdelt
        header[f"CRPIX{axis}"] = (shape[-axis] + 1) / 2
        header[f"CUNIT{axis}"] = cunit
    header["RADESYS"] = "ICRS"
    header["BMAJ"] = 0.5 / 3600
    header["BMIN"] = 0.4 / 3600
    header["BPA"] = 30.0
    return header


def write_cube(path, width=WIDTH, height=HEIGHT, channels=CHANNELS):
    """Write a cube with a Gaussian source which moves and changes brightness from channel to channel.

    The spectral axis is a frequency axis with a rest frequency, so the channels have velocities too.
    """
    import numpy as np
    from astropy.io import fits

    y, x = np.mgrid[0:height, 0:width]
    data = np.empty((channels, height, width), dtype=np.float32)
    for channel in range(channels):
        cx = width / 4 + channel * width / (2 * channels)
        peak = 1 + np.sin(np.pi * channel / (channels - 1))
        data[channel] = peak * np.exp(-((x - cx) ** 2 + (y - height / 2) ** 2) / (2 * (height / 8) ** 2))
    header = _header(fits, data.shape)
    header["CTYPE3"] = "FREQ"
    header["CRVAL3"] = REST_FREQUENCY
    header["CDELT3"] = CHANNEL_WIDTH
    header["CRPIX3"] = (channels + 1) / 2
    header["CUNIT3"] = "Hz"
    header["RESTFRQ"] = REST_FREQUENCY
    header["SPECSYS"] = "LSRK"
    fits.PrimaryHDU(data, header).writeto(path, overwrite=True)


def write_image(path, width=WIDTH, height=HEIGHT):
    """Write a 2D image with a Gaussian source in the middle."""
    import numpy as np
    from astropy.io import fits

    y, x = np.mgrid[0:height, 0:width]
    data = np.exp(-((x - width / 2) ** 2 + (y - height / 2) ** 2) / (2 * (height / 6) ** 2)).astype(np.float32)
    fits.PrimaryHDU(data, _header(fits, data.shape)).writeto(path, overwrite=True)
