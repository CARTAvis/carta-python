import pytest

from carta.catalog import Catalog, CatalogColumn, ImageCatalogs
from carta.jobs import ScriptingJob
from carta.util import CartaBadResponse, CartaValidationFailed


@pytest.fixture
def session_call_action(session, mock_call_action):
    return mock_call_action(session)


@pytest.fixture
def no_sleep(mocker):
    mocker.patch("carta.jobs.time.sleep")


@pytest.fixture
def catalog(session):
    return Catalog(session, 2)


DESCRIPTION = {
    "catalogFileId": 2,
    "imageFileId": 0,
    "type": "file",
    "name": "catalog.vot",
    "directory": "/data",
    "numRows": 10,
    "columns": [
        {"name": "RA", "type": "Double", "unit": "deg", "description": ""},
        {"name": "Name", "type": "String", "unit": "", "description": "source name"},
    ],
    "coordinateSystem": "ICRS",
    "maxRows": 1000,
    "filters": {"Jmag": "<12"},
    "numMatchingRows": 3,
    "overlay": {"xAxis": "RA", "yAxis": "DEC", "system": "ICRS", "maxRows": 1000, "numDrawn": 3},
    "style": {"color": "#00ffff", "shape": 16, "size": 10},
    "isLoading": False,
}


def done(result):
    return {"id": 7, "status": "done", "progress": 1, "error": None, "code": None, "result": result}


def test_image_has_catalogs(image):
    assert isinstance(image.catalogs, ImageCatalogs) and image.catalogs.image is image


def test_load_a_catalog(image, session_call_action, mocker, no_sleep):
    mocker.patch.object(image.session, "pwd", return_value="/data/run1")
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(DESCRIPTION), None]
    catalog = image.catalogs.load("../catalogs/catalog.vot")
    assert session_call_action.call_args_list[0].args == (
        "scripting.startLoadCatalog",
        0,
        {"directory": "/data/catalogs", "filename": "catalog.vot"},
    )
    assert catalog == Catalog(image.session, 2) and hash(catalog) == hash(Catalog(image.session, 2))
    assert repr(catalog) == "Catalog(catalog_id=2)"


def test_load_without_waiting(image, session_call_action, mocker):
    mocker.patch.object(image.session, "pwd", return_value="/")
    session_call_action.return_value = {"id": 7, "status": "running"}
    assert isinstance(image.catalogs.load("c.vot", wait=False), ScriptingJob)


def test_list_catalogs(image, session_call_action):
    session_call_action.return_value = [DESCRIPTION, dict(DESCRIPTION, catalogFileId=3)]
    assert [c.catalog_id for c in image.catalogs.list()] == [2, 3]
    assert session_call_action.call_args.args == ("scripting.listCatalogs", 0)
    session_call_action.return_value = [{}]
    with pytest.raises(CartaBadResponse):
        image.catalogs.list()


def test_catalog_properties(catalog, session_call_action):
    session_call_action.return_value = DESCRIPTION
    assert catalog.name == "catalog.vot" and catalog.num_rows == 10
    assert catalog.columns[1] == CatalogColumn("Name", "String", "", "source name")
    assert catalog.filters == {"Jmag": "<12"} and catalog.num_matching_rows == 3 and catalog.num_drawn == 3
    assert catalog.style["size"] == 10 and catalog.shape == "cross"
    assert session_call_action.call_args.args == ("scripting.getCatalog", 2)
    session_call_action.return_value = dict(DESCRIPTION, overlay=None, style={"shape": 17})
    assert catalog.num_drawn == 0 and catalog.shape == 17


def test_plot(catalog, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(DESCRIPTION), None]
    assert catalog.plot("RA", "DEC", system="FK5", max_rows=50, filters={"Jmag": "<12"}) is catalog
    assert session_call_action.call_args_list[0].args == (
        "scripting.startPlotCatalog",
        2,
        {"xColumn": "RA", "yColumn": "DEC", "system": "FK5", "maxRows": 50, "filters": {"Jmag": "<12"}},
    )


def test_plot_keeps_or_clears_the_filters(catalog, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    catalog.plot("RA", "DEC", wait=False)
    assert session_call_action.call_args.args[2] == {"xColumn": "RA", "yColumn": "DEC"}
    catalog.plot("RA", "DEC", filters={}, wait=False)
    assert session_call_action.call_args.args[2]["filters"] == {}


@pytest.mark.parametrize("kwargs", [{"system": "J2000"}, {"max_rows": 0}, {"filters": {"Jmag": 12}}])
def test_plot_invalid(catalog, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        catalog.plot("RA", "DEC", **kwargs)
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "kwargs, style",
    [
        ({"color": "red", "shape": "box", "thickness": 2}, {"color": "red", "shape": 1, "thickness": 2}),
        ({"size": 5, "size_unit": "image px"}, {"size": 5, "displayMode": "Custom", "canvasSizeUnit": "image px"}),
        ({"size": 1, "size_unit": "arcsec"}, {"size": 1, "displayMode": "Angular size", "worldSizeUnit": "arcsec"}),
        ({"highlight_color": "#ffffff"}, {"highlightColor": "#ffffff"}),
        ({"size_column": "Jmag"}, {"sizeAxis": {"mapColumn": "Jmag"}}),
        ({"size_column": ""}, {"sizeAxis": {"mapColumn": "None"}}),
        (
            {"color_column": "Jmag", "colormap": "viridis", "raw": {"colorAxis": {"inverted": True}, "sizeAxis": {}}},
            {"colorAxis": {"mapColumn": "Jmag", "colorMap": "viridis", "inverted": True}, "sizeAxis": {}},
        ),
    ],
)
def test_set_style(catalog, session_call_action, kwargs, style):
    catalog.set_style(**kwargs)
    assert session_call_action.call_args.args == ("scripting.setCatalogStyle", 2, style)


@pytest.mark.parametrize(
    "kwargs",
    [{}, {"shape": "star"}, {"size": 0}, {"thickness": 11}, {"size_unit": "pc"}, {"color": "not a color"}],
)
def test_set_style_invalid(catalog, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        catalog.set_style(**kwargs)
    session_call_action.assert_not_called()


def test_remove(catalog, session_call_action):
    catalog.remove()
    assert session_call_action.call_args.args == ("scripting.removeCatalog", 2)
