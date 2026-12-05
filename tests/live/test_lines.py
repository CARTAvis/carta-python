"""Live tests of spectral line searches. The frontend asks Splatalogue, so they are skipped if it cannot be reached."""

import pytest

from carta.util import CartaActionFailed, CartaJobFailed
from tests.live import data

pytestmark = pytest.mark.live


def search(target, *args, **kwargs):
    try:
        return target.search_lines(*args, **kwargs)
    except CartaJobFailed as e:
        if e.code in ("offline", "request_failed"):
            pytest.skip(f"Splatalogue cannot be reached: {e}")
        raise
    except CartaActionFailed as e:
        # The frontend refuses to start a search while the browser is offline.
        if "[offline]" in str(e):
            pytest.skip(f"Splatalogue cannot be reached: {e}")
        raise


def test_search_the_frequency_range_of_a_cube(session):
    cube = session.open_image("cube.fits")
    lines = search(cube, intensity_limit=-6)
    low, high = lines.frequency_range
    width = abs(data.CHANNEL_WIDTH) * data.CHANNELS
    assert low == pytest.approx(data.REST_FREQUENCY - width / 2, abs=1e3)
    assert high == pytest.approx(data.REST_FREQUENCY + width / 2, abs=1e3)
    # Splatalogue gives some lines, such as CO 2-1, only a measured frequency.
    frequencies = [line["restFrequency"] or line["measuredFrequency"] for line in lines]
    assert all(low / 1e6 <= f <= high / 1e6 for f in frequencies if f is not None)
    co = [f for line, f in zip(lines, frequencies) if line["species"] == "CO v = 0"]
    assert co and co[0] == pytest.approx(230538.0, abs=0.01)


def test_search_lines_limits_the_rows(session):
    lines = search(session, ("230.5 GHz", "230.6 GHz"), max_rows=5)
    assert len(lines) == 5 and lines.truncated


def test_search_lines_can_be_cancelled(session):
    job = session.search_lines(("230 GHz", "240 GHz"), wait=False)
    job.cancel()
    assert job.status.name in ("CANCELLED", "DONE")
