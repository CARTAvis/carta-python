"""A moment 0 map of a line cube, with contours at multiples of the noise and the beam.

Run it with the URL and session ID of an open CARTA window::

    python moment0_contours.py "http://localhost:3002/?token=..." 123456 cube.fits mom0.png
"""

from carta.constants import Colormap, Moment, PanelMode, Statistic


def figure(session, cube_path, output, *, channels=None, sigmas=(3, 5, 10, 20)):
    """Make the figure, and return the :obj:`carta.export.ExportResult` of the PNG file."""
    cube = session.open_image(cube_path, append=True)
    mom0 = cube.moments.generate([Moment.INTEGRATED], channels=channels)[Moment.INTEGRATED]
    mom0.make_active()
    # Show only the active image, not the cube next to it.
    session.set_viewer_mode(PanelMode.SINGLE)
    mom0.raster.set_colormap(Colormap.INFERNO)

    # Measure the noise in a corner without emission, not in the whole image.
    noise = mom0.regions.add_rectangle((mom0.width / 8, mom0.height / 8), (mom0.width / 4, mom0.height / 4))
    rms = noise.statistics()[Statistic.RMS]
    noise.delete()
    mom0.contours.plot(levels=[n * rms for n in sigmas], color="white")

    session.wcs.set_publication_style()
    return session.export_png(output, background="white", width_cm=8.5, dpi=300, scale=2)


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, cube_path, output = sys.argv[1:5]
    print(figure(Session.interact(url, int(session_id)), cube_path, output))
