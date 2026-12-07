"""A channel map of a line cube in velocity, with a label in each panel.

Run it with the URL and session ID of an open CARTA window::

    python channel_map.py "http://localhost:3002/?token=..." 123456 cube.fits channels.png
"""

from carta.constants import Colormap, SpectralType, SpectralUnit


def figure(session, cube_path, output, *, start_channel=0, columns=4, rows=3, step=1):
    """Make the figure, and return the :obj:`carta.export.ExportResult` of the PNG file."""
    cube = session.open_image(cube_path, append=True)
    cube.make_active()
    cube.raster.set_colormap(Colormap.VIRIDIS)
    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)

    channel_map = session.channel_map
    # Enable first: enabling moves the start channel to the image's channel if the grid does not show that channel.
    channel_map.enable()
    try:
        channel_map.set_grid(columns=columns, rows=rows)
        channel_map.set_channel_step(step)
        channel_map.set_start_channel(start_channel)
        channel_map.set_labels(velocity=True, velocity_unit=True)
        return session.export_png(output, background="white", width_cm=17, dpi=300)
    finally:
        channel_map.disable()


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, cube_path, output = sys.argv[1:5]
    print(figure(Session.interact(url, int(session_id)), cube_path, output))
