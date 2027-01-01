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
        catalog.close()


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
    # The magnitudes are 10, 11, 12 and so on. Two dots leave out both ends.
    catalog.plot("RA", "DEC", filters={"Jmag": "11..13"})
    assert catalog.num_drawn == 1
    catalog.plot("RA", "DEC", filters={"Jmag": "11...13"})
    assert catalog.num_drawn == 3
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


def test_rows_which_the_user_selects_in_a_plot(session, live_data):
    """The table of CARTA reads the first 50 rows of a file. The rows which are selected here come after them."""
    import numpy as np
    from astropy.io.votable import from_table, writeto
    from astropy.table import Table
    from selenium.webdriver import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait

    row = np.arange(200)
    source = Table(
        {
            "ID": BIG_ID + row,
            "RA": 270.0 + np.cos(row) / 3600,
            "DEC": -22.0 + np.sin(row) / 3600,
            "Flux": np.where(row < 50, 1 + row / 50, 5 + row / 50),
            "Name": [f"star {i}" for i in row],
        }
    )
    source["Flux"][[20, 120]] = np.nan
    writeto(from_table(source), str(live_data / "two-halves.vot"))
    image = session.open_image("image.fits")
    catalog = image.catalogs.load("two-halves.vot")
    catalog.show_scatter_plot("Flux", "DEC", floating=True)

    driver = session._browser.driver
    # The question about usage data would cover the plot. Nothing is sent.
    driver.execute_async_script("""
        const done = arguments[0];
        app.preferenceStore.setPreference("telemetryMode", "none")
            .then(() => app.preferenceStore.setPreference("telemetryConsentShown", true))
            .then(done);
    """)
    wait = WebDriverWait(driver, 10)
    text = '[data-testid="catalog-plot-rows"]'
    wait.until(lambda d: d.find_element(By.CSS_SELECTOR, text).text == "200 rows")
    area = driver.find_element(By.CSS_SELECTOR, '[data-testid="catalog-scatter-plot"] .annotation-stage canvas')
    width, height = area.size["width"], area.size["height"]
    # The right part of the plot, where the flux is above 5. The offsets are from the center.
    drag = ActionChains(driver).move_to_element_with_offset(area, int(0.1 * width), int(-0.35 * height))
    drag.click_and_hold().move_by_offset(int(0.2 * width), int(0.3 * height))
    drag.move_by_offset(int(0.15 * width), int(0.3 * height)).release().perform()
    wait.until(lambda d: catalog.selected_rows)

    numbers = catalog.selected_rows
    assert len(numbers) > 20 and min(numbers) >= 50
    expected = Table.read(live_data / "two-halves.vot")[numbers]
    rows = catalog.read_rows(selected=True)
    assert rows.rows == numbers and rows.num_rows == len(numbers)
    assert rows.columns["ID"] == expected["ID"].tolist() and rows.columns["Name"] == expected["Name"].tolist()
    table = catalog.to_astropy(selected=True)
    for name in ("RA", "DEC", "Flux"):
        np.testing.assert_array_equal(np.ma.filled(table[name], np.nan), np.ma.filled(expected[name], np.nan))
    # The table of CARTA did not have to read them.
    assert len(catalog.read_rows(columns=["ID"]).rows) == 50
    catalog.close()


def test_remove_a_catalog(session, catalog):
    image = session.images()[0]
    catalog.close()
    assert image.catalogs.list() == []
    with pytest.raises(CartaActionFailed, match="There is no catalog"):
        catalog.describe()


def test_load_a_missing_catalog(session):
    image = session.open_image("image.fits")
    with pytest.raises(CartaJobFailed) as e:
        image.catalogs.load("missing.vot")
    assert e.value.reason == "request_failed"


BIG_ID = 4295806720038400001  # a float cannot hold it


@pytest.fixture
def table(session):
    session.remove_added()
    image = session.open_image("image.fits")
    stars = image.catalogs.load("catalog.vot")
    columns = stars.read_rows(columns=["RA", "DEC"]).columns
    stars.close()
    ra, dec = columns["RA"], columns["DEC"]
    n = len(ra)
    table = image.catalogs.add(
        {
            "ID": [BIG_ID + i for i in range(n)],
            "RA": ra,
            "DEC": dec,
            "Flux": [float(n - i) for i in range(n)],
            "Name": [f"s{i}" for i in range(n)],
            "Star": [i % 2 == 0 for i in range(n)],
        },
        "My sources",
        units={"RA": "deg", "DEC": "deg", "Flux": "mJy"},
    )
    yield table
    if table in image.catalogs.list():
        table.close()


def test_add_a_table(session, table):
    assert (table.name, table.num_rows, table.describe()["type"]) == ("My sources", data.CATALOG_ROWS, "table")
    rows = table.read_rows()
    assert rows.columns["ID"] == [BIG_ID + i for i in range(data.CATALOG_ROWS)]
    assert rows.columns["Star"][:2] == [True, False] and rows.columns["Name"][0] == "s0"
    table.plot()  # CARTA finds the position columns
    assert table.num_drawn == data.CATALOG_ROWS
    table.plot(filters={"Flux": "<=2"})
    assert table.num_drawn == 2 and table.read_rows().rows == [data.CATALOG_ROWS - 2, data.CATALOG_ROWS - 1]
    assert [a.kind for a in session.added()].count("catalog") == 1


def test_select_rows(session, table):
    table.plot()
    start = session.changes().latest
    table.select([3, 1], center=True)
    assert table.selected_rows == [1, 3]
    assert table.read_rows(selected=True, columns=["ID"]).columns == {"ID": [BIG_ID + 1, BIG_ID + 3]}
    assert "catalogSelectionChanged" in {change.event for change in session.changes(start)}
    table.select([])
    assert table.selected_rows == []
    with pytest.raises(CartaValidationFailed, match="does not show row 999"):
        table.select([999])


def test_show_a_table_and_plots(session, table, tmp_path):
    widgets = [
        table.show_table(),
        table.show_scatter_plot("Flux", "RA"),
        table.show_histogram("Flux", bins=4, log_scale=False),
    ]
    assert [w.type for w in widgets] == ["catalog-overlay", "catalog-plot", "catalog-plot"]
    # A plot keeps its catalog and its columns when it moves
    widgets[1] = widgets[1].move((50, 60), (500, 350))
    assert widgets[1].place == "floating" and "My sources" in session.widgets()[-1].title
    assert len({w.widget_id for w in widgets}) == 3 and {w.widget_id for w in widgets} <= {
        w.widget_id for w in session.widgets()
    }
    assert table.show_table().widget_id == widgets[0].widget_id
    with pytest.raises(CartaValidationFailed) as e:
        table.show_histogram("Name")
    assert e.value.parameter == "x_column"
    for widget in widgets:
        widget.close()


def check_restored(session):
    [restored] = session.images()[0].catalogs.list()
    assert restored.name == "My sources" and restored.filters == {"Flux": ">1"}
    assert restored.num_drawn == data.CATALOG_ROWS - 1
    assert restored.read_rows(selected=True, columns=["ID"]).columns == {"ID": [BIG_ID + 2]}
    assert restored.read_rows(columns=["Star"]).columns["Star"][:2] == [True, False]
    assert [column.unit for column in restored.columns][:3] == ["", "deg", "deg"]
    restored.close()


def test_a_workspace_keeps_a_table(session, table):
    table.plot(filters={"Flux": ">1"})
    table.select([2])
    assert session.save_workspace("live-table", overwrite=True) == []
    table.close()
    try:
        assert session.load_workspace("live-table", timeout=60).issues == []
        check_restored(session)
    finally:
        session.delete_workspace("live-table")


def test_an_exported_workspace_has_the_table(session, table, tmp_path):
    table.plot(filters={"Flux": ">1"})
    table.select([2])
    session.export_workspace(tmp_path / "table.json")
    table.close()
    # Another person, who has only the file
    assert session.import_workspace(tmp_path / "table.json", timeout=60).issues == []
    check_restored(session)


def test_save_a_catalog_on_the_server(session, table, tmp_path):
    image = session.images()[0]
    table.select([2])
    assert table.save("saved.vot", overwrite=True) == data.CATALOG_ROWS
    with pytest.raises(CartaValidationFailed) as e:
        table.save("saved.vot")
    assert (e.value.reason, e.value.parameter) == ("file_exists", "path")
    with pytest.raises(CartaValidationFailed, match="must end in .vot"):
        table.save("saved.fits")

    opened = image.catalogs.load("saved.vot")
    assert opened.read_rows().columns == table.read_rows().columns
    assert [c.unit for c in opened.columns] == [c.unit for c in table.columns]
    with pytest.raises(CartaActionFailed) as refused:
        opened.save("again.vot")
    assert refused.value.reason == "unsupported_catalog"
    opened.close()

    assert table.save("saved.vot", "selected", overwrite=True) == 1
    opened = image.catalogs.load("saved.vot")
    assert opened.read_rows().columns["ID"] == [BIG_ID + 2]
    opened.close()


def test_a_catalog_as_an_astropy_table(table):
    pytest.importorskip("astropy")
    values = table.to_astropy()
    assert values["ID"].tolist() == [BIG_ID + i for i in range(data.CATALOG_ROWS)]
    assert str(values["RA"].unit) == "deg" and values.meta["name"] == "My sources"


def test_a_table_with_missing_values_comes_back_as_it_was(session):
    image = session.open_image("cube.fits")
    table = {"ID": [BIG_ID, float("nan"), 3], "Name": ["a", None, ""], "RA": [1.0, 2.0, 3.0]}
    catalog = image.catalogs.add(table)
    columns = catalog.read_rows().columns
    assert columns["ID"] == [BIG_ID, None, 3]
    assert columns["Name"] == ["a", None, ""]
