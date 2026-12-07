"""Two images side by side, matched on the sky, such as the continuum and a moment map.

Run it with the URL and session ID of an open CARTA window::

    python matched_images.py "http://localhost:3002/?token=..." 123456 continuum.fits mom0.fits pair.png
"""

from carta.constants import PanelMode


def figure(session, paths, output):
    """Make the figure, and return the :obj:`carta.export.ExportResult` of the PNG file."""
    images = [session.open_image(path, append=True) for path in paths]
    session.set_viewer_mode(PanelMode.MULTIPLE)
    session.set_viewer_grid(1, len(images))
    images[0].make_spatial_reference()
    for image in images[1:]:
        image.set_spatial_matching(True)
    session.wcs.set_publication_style()
    return session.export_png(output, background="white", width_cm=17, dpi=300)


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, *paths, output = sys.argv[1:]
    print(figure(Session.interact(url, int(session_id)), paths, output))
