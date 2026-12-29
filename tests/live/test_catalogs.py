"""Live tests of catalog overlays, with the catalog of sources in ``catalog.vot``."""

import pytest

from carta.catalog import Catalog, CatalogColumn
from carta.util import CartaActionFailed, CartaJobFailed, CartaValidationFailed
from tests.live import data

pytestmark = pytest.mark.live


@pytest.fixture
def catalog(session):
    image = session.open_image("image.fits")
    catalog = image.catalogs.load("catalog.vot")
    yield catalog
    if catalog in image.catalogs.list():
        catalog.remove()


def test_load_a_catalog(session, catalog):
    image = session.images()[0]
    assert isinstance(catalog, Catalog) and image.catalogs.list() == [catalog]
    assert catalog.name == "catalog.vot" and catalog.num_rows == data.CATALOG_ROWS
    columns = {c.name: c for c in catalog.columns}
    assert columns["RA"] == CatalogColumn("RA", "Double", "deg", "")
    assert columns["Name"].type == "String"
    assert catalog.num_drawn == 0 and catalog.describe()["overlay"] is None


def test_plot_and_filter_a_catalog(session, catalog, tmp_path):
    assert catalog.plot("RA", "DEC", system="ICRS") is catalog
    assert catalog.num_drawn == data.CATALOG_ROWS
    catalog.plot("RA", "DEC", filters={"Jmag": "<13"})
    assert catalog.filters == {"Jmag": "<13"} and catalog.num_drawn == 3
    catalog.plot("RA", "DEC", filters={}, max_rows=4)
    assert catalog.filters == {} and catalog.num_drawn == 4
    session.export_png(tmp_path / "catalog.png")  # waits until the markers are drawn
    assert (tmp_path / "catalog.png").stat().st_size > 0


def test_plot_with_the_columns_that_carta_chooses(catalog):
    catalog.plot()
    overlay = catalog.describe()["overlay"]
    assert (overlay["xAxis"], overlay["yAxis"]) == ("RA", "DEC") and catalog.num_drawn == data.CATALOG_ROWS


def test_plot_with_an_unknown_column(catalog):
    with pytest.raises(CartaValidationFailed, match="Its columns are: .*RA, DEC") as e:
        catalog.plot("RA", "Dec")
    assert (e.value.reason, e.value.parameter) == ("invalid_settings", "y_column")


def test_catalog_style(catalog):
    catalog.plot("RA", "DEC")
    catalog.set_style(color="#ff0000", shape="cross", size=12, thickness=3)
    style = catalog.style
    assert style["color"].lower() == "#ff0000" and catalog.shape == "cross"
    assert style["size"] == 12 and style["thickness"] == 3
    catalog.set_style(size=5, size_unit="arcsec")
    style = catalog.style
    assert style["displayMode"] == "Custom" and style["canvasSizeUnit"] == "arcsec" and style["size"] == 5
    catalog.set_style(size=500)  # clamped to the largest size in arcseconds
    assert catalog.style["size"] == 120
    catalog.set_style(size_column="Jmag", size_column_unit="arcsec")
    style = catalog.style
    assert style["displayMode"] == "Angular size" and style["worldSizeUnit"] == "arcsec"
    assert style["sizeAxis"]["mapColumn"] == "Jmag"
    catalog.set_style(size_column="")
    style = catalog.style
    assert style["sizeAxis"]["mapColumn"] == "None" and style["displayMode"] == "Custom"
    with pytest.raises(CartaValidationFailed, match="Name"):
        catalog.set_style(size_column="Name")


def test_remove_a_catalog(session, catalog):
    image = session.images()[0]
    catalog.remove()
    assert image.catalogs.list() == []
    with pytest.raises(CartaActionFailed, match="There is no catalog"):
        catalog.describe()


def test_load_a_missing_catalog(session):
    image = session.open_image("image.fits")
    with pytest.raises(CartaJobFailed) as e:
        image.catalogs.load("missing.vot")
    assert e.value.reason == "request_failed"
