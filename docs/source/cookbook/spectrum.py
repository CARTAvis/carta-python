"""The integrated spectrum of a source, in velocity, written to a CSV file.

Run it with the URL and session ID of an open CARTA window, and the centre and size of an ellipse in pixels::

    python spectrum.py "http://localhost:3002/?token=..." 123456 cube.fits spectrum.csv 128,128 20,20
"""

import csv

from carta.constants import SpectralType, SpectralUnit, Statistic


def figure(session, cube_path, output, center, size):
    """Write the spectrum, and return the :obj:`carta.results.SpectralProfile`."""
    cube = session.open_image(cube_path, append=True)
    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)
    source = cube.regions.add_ellipse(center, size)
    # The flux density needs a beam; use Statistic.SUM or Statistic.MEAN for an image without one.
    statistic = Statistic.FLUX_DENSITY if cube.restoring_beam else Statistic.SUM
    spectrum = source.spectral_profile(statistic)
    source.delete()

    with open(output, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["channel", f"velocity ({spectrum.x_unit})", f"{spectrum.statistic} ({spectrum.y_unit})"])
        plain = spectrum.to_dict()
        writer.writerows(zip(plain["channels"], plain["x"], plain["y"]))
    return spectrum


if __name__ == "__main__":
    import sys

    from carta.session import Session

    url, session_id, cube_path, output, center, size = sys.argv[1:7]
    pair = lambda text: tuple(float(v) for v in text.split(","))  # noqa: E731
    print(figure(Session.interact(url, int(session_id)), cube_path, output, pair(center), pair(size)))
