"""Live tests of online catalog queries. The browser asks SIMBAD and VizieR, so the tests are skipped if no mirror can
be reached. The mirrors outside CDS are tried first; afterwards the mirrors are set back to the default order."""

import pytest

from carta.catalog import Catalog, CatalogQuery, VizierTable
from carta.util import CartaActionFailed, CartaJobFailed, CartaValidationFailed

pytestmark = pytest.mark.live

# The mirrors to try first, and the default order of the frontend.
MIRRORS = {
    "catalogQuerySimbadEnabledMirrors": (
        ["simbad.cfa.harvard.edu", "simbad.u-strasbg.fr", "simbad.idia.ac.za"],
        ["simbad.u-strasbg.fr", "simbad.cfa.harvard.edu", "simbad.idia.ac.za"],
    ),
    "catalogQueryVizierEnabledMirrors": (
        ["vizier.idia.ac.za", "vizier.cfa.harvard.edu", "vizier.china-vo.org"],
        [
            "vizier.cds.unistra.fr",
            "vizier.nao.ac.jp",
            "vizier.iucaa.in",
            "vizier.inasan.ru",
            "vizier.china-vo.org",
            "vizier.cfa.harvard.edu",
            "vizier.idia.ac.za",
        ],
    ),
}


@pytest.fixture
def mirrors(session):
    for name, (first, _) in MIRRORS.items():
        session.call_action("preferenceStore.setPreference", name, first)
    yield
    for name, (_, default) in MIRRORS.items():
        session.call_action("preferenceStore.setPreference", name, default)


def online(call):
    try:
        return call()
    except CartaJobFailed as e:
        if e.reason in ("offline", "request_failed"):
            pytest.skip(f"The catalog service cannot be reached: {e}")
        raise
    except CartaActionFailed as e:
        # The frontend refuses to start a query while the browser is offline.
        if e.reason == "offline":
            pytest.skip(f"The catalog service cannot be reached: {e}")
        raise


def test_query_simbad_by_name(session, mirrors):
    image = session.open_image("image.fits")
    query = online(lambda: image.catalogs.query("simbad", object_name="M17", radius="3arcmin", max_objects=20))
    assert isinstance(query, CatalogQuery)
    assert query.center == pytest.approx((275.196, -16.172), abs=0.01)
    [catalog] = query
    assert isinstance(catalog, Catalog) and image.catalogs.list() == [catalog]
    description = catalog.describe()
    assert description["type"] == "simbad" and description["numRows"] == 20
    catalog.remove()


def test_query_simbad_finds_nothing_in_an_empty_area(session, mirrors):
    image = session.open_image("image.fits")
    query = online(lambda: image.catalogs.query("simbad", center=(270.0, -22.0), radius="1arcsec"))
    assert query.center == pytest.approx((270.0, -22.0)) and len(query) == 0


def test_unknown_object(session, mirrors):
    image = session.open_image("image.fits")
    with pytest.raises(CartaValidationFailed) as e:
        online(lambda: image.catalogs.query("simbad", object_name="no such object 12345", radius="1arcmin"))
    assert (e.value.reason, e.value.parameter) == ("not_found", "object_name")


def test_query_vizier(session, mirrors):
    # Coordinates, because an object name needs SIMBAD
    center = (275.196, -16.172)
    tables = online(lambda: session.search_vizier_tables(center=center, radius="3arcmin", keywords="2MASS"))
    assert all(isinstance(t, VizierTable) for t in tables)
    assert "II/246/out" in [t.name for t in tables]
    image = session.open_image("image.fits")
    query = online(
        lambda: image.catalogs.query("vizier", center=center, radius="3arcmin", tables=["II/246/out"], max_objects=30)
    )
    [catalog] = query
    description = catalog.describe()
    assert description["type"] == "vizier" and description["numRows"] == 30
    catalog.remove()
