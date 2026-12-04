"""A position-velocity diagram along a cut through a line cube, with contours at multiples of the noise.

Run it with the URL and session ID of an open CARTA window, and the start and end of the cut in pixels::

    python pv_diagram.py "http://localhost:3002/?token=..." 123456 cube.fits pv.png 10,20 50,30
"""

from carta.constants import Colormap, PanelMode, SpectralType, SpectralUnit, Statistic


def figure(session, cube_path, output, start, end, *, width=3, sigmas=(3, 6, 12)):
    """Make the figure, and return the :obj:`carta.export.ExportResult` of the PNG file."""
    cube = session.open_image(cube_path, append=True)
    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)
    cut = cube.regions.add_line(start, end)
    pv = cube.pv.generate(cut, width=width)
    pv.make_active()
    session.set_viewer_mode(PanelMode.SINGLE)
    pv.raster.set_colormap(Colormap.GRAY, invert=True)

    # The noise of the PV image, in the first channels, where this cube has no emission. Choose a box without
    # emission for your data.
    noise = pv.regions.add_rectangle((pv.width / 2, pv.height / 8), (pv.width, pv.height / 4))
    rms = noise.statistics()[Statistic.RMS]
    noise.delete()
    pv.contours.plot(levels=[n * rms for n in sigmas], color="red")

    session.wcs.set_publication_style()
    return session.export_png(output, background="white", width_cm=8.5, dpi=300, scale=2)


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, cube_path, output, start, end = sys.argv[1:7]
    point = lambda text: tuple(float(v) for v in text.split(","))  # noqa: E731
    print(figure(Session.interact(url, int(session_id)), cube_path, output, point(start), point(end)))
