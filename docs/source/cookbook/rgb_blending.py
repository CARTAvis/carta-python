"""An RGB color blending of three images, such as three lines or three bands.

Run it with the URL and session ID of an open CARTA window::

    python rgb_blending.py "http://localhost:3002/?token=..." 123456 red.fits green.fits blue.fits rgb.png
"""

from carta.constants import ColormapSet, PaletteColor, PanelMode


def figure(session, paths, output):
    """Make the figure, and return the :obj:`carta.export.ExportResult` of the PNG file."""
    images = [session.open_image(path, append=True) for path in paths]
    # The images must be aligned on the sky: the blending matches them spatially to the first.
    blending = session.create_color_blending(images)
    blending.set_colormap_set(ColormapSet.RGB)
    blending.make_active()
    session.set_viewer_mode(PanelMode.SINGLE)
    # White labels and axes, for the black background.
    session.wcs.set_publication_style(PaletteColor.WHITE)
    return session.export_png(output, background="black", width_cm=8.5, dpi=300, scale=2)


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, *paths, output = sys.argv[1:]
    print(figure(Session.interact(url, int(session_id)), paths, output))
