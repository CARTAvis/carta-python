import pytest

from carta.constants import Colormap
from carta.catalog import Catalog, CatalogColumn, ImageCatalogs, VizierTable
from carta._tables import table_columns
from carta.jobs import ScriptingJob
from carta.util import CartaBadResponse, CartaValidationFailed
from tests.helpers import with_numpy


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
    "catalogId": 2,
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
    return {"id": 7, "status": "done", "progress": 1, "error": None, "reason": None, "result": result}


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
    assert catalog.__eq__(2) is NotImplemented and catalog != 2


@pytest.mark.parametrize("path", ["", "  ", "catalogs/", ".", "catalogs/.."])
def test_load_a_path_which_is_not_a_file(image, session_call_action, path):
    with pytest.raises(CartaValidationFailed, match="does not name a file"):
        image.catalogs.load(path)
    session_call_action.assert_not_called()


def test_load_without_waiting(image, session_call_action, mocker):
    mocker.patch.object(image.session, "pwd", return_value="/")
    session_call_action.return_value = {"id": 7, "status": "running"}
    assert isinstance(image.catalogs.load("c.vot", wait=False), ScriptingJob)


def test_list_catalogs(image, session_call_action):
    session_call_action.return_value = [DESCRIPTION, dict(DESCRIPTION, catalogId=3)]
    assert [c.catalog_id for c in image.catalogs.list()] == [2, 3]
    assert session_call_action.call_args.args == ("scripting.listCatalogs", 0)
    for result in ([{}], None, 3):
        session_call_action.return_value = result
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
        "scripting.startCatalogOverlay",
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
        ({"size": 1, "size_unit": "arcsec"}, {"size": 1, "displayMode": "Custom", "canvasSizeUnit": "arcsec"}),
        (with_numpy(lambda np: {"size": np.float32(2), "thickness": np.int64(3)}), {"size": 2, "thickness": 3}),
        (
            {"size_column": "Diam", "size_column_unit": "arcmin"},
            {"displayMode": "Angular size", "worldSizeUnit": "arcmin", "sizeAxis": {"mapColumn": "Diam"}},
        ),
        (
            {"size_column_unit": "deg", "raw": {"sizeAxis": {"mapColumn": "Diam"}}},
            {"displayMode": "Angular size", "worldSizeUnit": "deg", "sizeAxis": {"mapColumn": "Diam"}},
        ),
        ({"highlight_color": "#ffffff"}, {"highlightColor": "#ffffff"}),
        ({"size_column": "Jmag"}, {"sizeAxis": {"mapColumn": "Jmag"}}),
        ({"size_column": ""}, {"displayMode": "Custom", "sizeAxis": {"mapColumn": "None"}}),
        (
            {"color_column": "Jmag", "colormap": "viridis", "raw": {"colorAxis": {"inverted": True}, "sizeAxis": {}}},
            {"colorAxis": {"mapColumn": "Jmag", "colorMap": "viridis", "inverted": True}, "sizeAxis": {}},
        ),
        (
            {"size_column": "Diam", "size_column_unit": "arcsec", "raw": {"sizeAxis": None, "colorAxis": None}},
            {
                "displayMode": "Angular size",
                "worldSizeUnit": "arcsec",
                "sizeAxis": {"mapColumn": "Diam"},
                "colorAxis": None,
            },
        ),
        ({"color_column": "Jmag", "raw": {"colorAxis": None}}, {"colorAxis": {"mapColumn": "Jmag"}}),
        ({"colormap": Colormap.GIST_HEAT}, {"colorAxis": {"colorMap": "gist_heat"}}),
    ],
)
def test_set_style(catalog, session_call_action, kwargs, style):
    catalog.set_style(**kwargs)
    assert session_call_action.call_args.args == ("scripting.setCatalogStyle", 2, style)


def test_set_style_size_column_unit_reads_the_current_size_column(catalog, session_call_action):
    session_call_action.return_value = dict(DESCRIPTION, style={"sizeAxis": {"mapColumn": "Diam"}})
    catalog.set_style(size_column_unit="arcsec")
    assert session_call_action.call_args_list[0].args == ("scripting.getCatalog", 2)
    assert session_call_action.call_args.args == (
        "scripting.setCatalogStyle",
        2,
        {"displayMode": "Angular size", "worldSizeUnit": "arcsec"},
    )


def test_set_style_size_column_unit_with_raw_settings_of_the_size_column(catalog, session_call_action):
    session_call_action.return_value = dict(DESCRIPTION, style={"sizeAxis": {"mapColumn": "Diam"}})
    catalog.set_style(size_column_unit="arcsec", raw={"sizeAxis": {"clipMin": 1}})
    assert session_call_action.call_args.args[2]["sizeAxis"] == {"clipMin": 1}
    for raw in ({"sizeAxis": None}, {"sizeAxis": {"mapColumn": None}}, {"sizeAxis": {"mapColumn": "None"}}):
        session_call_action.reset_mock()
        with pytest.raises(CartaValidationFailed, match="Give a size column"):
            catalog.set_style(size_column_unit="arcsec", raw=raw)
        session_call_action.assert_not_called()


def test_set_style_size_column_unit_without_a_size_column(catalog, session_call_action):
    session_call_action.return_value = dict(DESCRIPTION, style={"sizeAxis": {"mapColumn": "None"}})
    with pytest.raises(CartaValidationFailed, match="size column"):
        catalog.set_style(size_column_unit="arcsec")
    assert session_call_action.call_args.args == ("scripting.getCatalog", 2)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"shape": "star"},
        {"size": 0},
        {"size": float("nan")},
        {"size": float("inf")},
        {"size": True},
        {"thickness": 11},
        {"size_unit": "pc"},
        {"size_column_unit": "image px", "size_column": "Diam"},
        {"size_unit": "arcsec", "size_column_unit": "arcsec", "size_column": "Diam"},
        {"size_column": "", "size_column_unit": "arcsec"},
        {"color": "not a color"},
        {"colormap": "not a colormap"},
    ],
)
def test_set_style_invalid(catalog, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        catalog.set_style(**kwargs)
    session_call_action.assert_not_called()


def test_close(catalog, session_call_action):
    catalog.close()
    assert session_call_action.call_args.args == ("scripting.removeCatalog", 2)


# ONLINE QUERIES


def test_query_simbad_by_name(image, session_call_action, no_sleep):
    result = {"center": {"ra": 275.2, "dec": -16.2}, "catalogs": [DESCRIPTION]}
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(result), None]
    query = image.catalogs.query("simbad", object_name="M17", radius="3arcmin", max_objects=20)
    assert session_call_action.call_args_list[0].args == (
        "scripting.startQueryCatalog",
        0,
        {"database": "simbad", "radius": 0.05, "radiusUnit": "deg", "objectName": "M17", "maxObjects": 20},
    )
    assert query.center == (275.2, -16.2) and len(query) == 1 and query[0] == Catalog(image.session, 2)
    assert list(query) == query.catalogs


def test_query_vizier_at_a_center(image, session_call_action):
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.catalogs.query("vizier", center=(270, -22), radius=0.1, tables=["II/246/out"], wait=False)
    assert session_call_action.call_args.args[2] == {
        "database": "vizier",
        "radius": 0.1,
        "radiusUnit": "deg",
        "center": {"ra": 270, "dec": -22},
        "tables": ["II/246/out"],
    }


def test_query_vizier_with_one_table_and_numpy_numbers(image, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.catalogs.query(
        "vizier",
        center=(np.int64(270), np.float32(-22.5)),
        radius=0.1,
        tables="II/246/out",
        max_objects=np.int64(5),
        wait=False,
    )
    settings = session_call_action.call_args.args[2]
    assert settings["center"] == {"ra": 270.0, "dec": -22.5} and type(settings["center"]["ra"]) is float
    assert settings["tables"] == ["II/246/out"] and settings["maxObjects"] == 5 and type(settings["maxObjects"]) is int


@pytest.mark.parametrize(
    "radius",
    [with_numpy(lambda np: np.float32(2)), with_numpy(lambda np: np.int64(2)), with_numpy(lambda np: np.float64(2))],
)
def test_query_with_a_numpy_radius(image, session, session_call_action, radius):
    session_call_action.return_value = {"id": 7, "status": "running"}
    image.catalogs.query("simbad", object_name="M17", radius=radius, wait=False)
    settings = session_call_action.call_args.args[2]
    assert settings["radius"] == 2 and type(settings["radius"]) is float
    session.search_vizier_tables(object_name="M17", radius=radius, wait=False)
    settings = session_call_action.call_args.args[1]
    assert settings["radius"] == 2 and type(settings["radius"]) is float


def test_query_at_a_skycoord(image, session_call_action):
    SkyCoord = pytest.importorskip("astropy.coordinates").SkyCoord

    session_call_action.return_value = {"id": 7, "status": "running"}
    image.catalogs.query("simbad", center=SkyCoord(0, 0, unit="deg", frame="galactic"), radius="1arcmin", wait=False)
    center = session_call_action.call_args.args[2]["center"]
    assert center["ra"] == pytest.approx(266.405, abs=1e-3) and center["dec"] == pytest.approx(-28.936, abs=1e-3)


@pytest.mark.parametrize("ra, dec", [(float("nan"), 0), (0, float("nan")), (float("inf"), 0)])
def test_query_at_a_skycoord_which_is_not_finite(image, session_call_action, ra, dec):
    SkyCoord = pytest.importorskip("astropy.coordinates").SkyCoord

    with pytest.raises(CartaValidationFailed, match="an astropy SkyCoord with finite coordinates"):
        image.catalogs.query("simbad", center=SkyCoord(ra, dec, unit="deg"), radius="1arcmin")
    session_call_action.assert_not_called()


@pytest.mark.parametrize(
    "database, kwargs, message",
    [
        ("simbad", {"radius": 1}, "either the center or the object name"),
        ("simbad", {"radius": 1, "center": (1, 2), "object_name": "M17"}, "either the center or the object name"),
        ("simbad", {"radius": 0, "object_name": "M17"}, "positive"),
        ("simbad", {"radius": 1, "object_name": "M17", "tables": ["I/1"]}, "no tables for SIMBAD"),
        ("vizier", {"radius": 1, "object_name": "M17"}, "tables for VizieR"),
        ("ned", {"radius": 1, "object_name": "M17"}, "ned"),
        ("simbad", {"radius": 1, "center": (1, 2, 3)}, "pair of finite numbers"),
        ("simbad", {"radius": 1, "center": (1, float("nan"))}, "pair of finite numbers"),
        ("simbad", {"radius": 1, "center": (float("inf"), 2)}, "pair of finite numbers"),
        ("simbad", {"radius": 1, "center": (True, 2)}, "pair of finite numbers"),
        ("simbad", {"radius": 1, "center": (1, 90.5)}, "declination"),
        ("simbad", {"radius": float("nan"), "object_name": "M17"}, "is not finite"),
        ("simbad", {"radius": float("inf"), "object_name": "M17"}, "is not finite"),
        ("simbad", {"radius": 10**400, "object_name": "M17"}, "finite"),
        ("simbad", with_numpy(lambda np: {"radius": np.float32("nan"), "object_name": "M17"}), "is not finite"),
        ("simbad", {"radius": 1, "center": (10**400, 2)}, "pair of finite numbers"),
        ("simbad", {"radius": 1, "object_name": "  "}, "blank"),
        ("simbad", {"radius": 1, "object_name": ""}, "blank"),
        ("vizier", {"radius": 1, "object_name": "M17", "tables": ["II/246/out", " "]}, "blank"),
        ("vizier", {"radius": 1, "object_name": "M17", "tables": [1]}, "table name"),
        ("simbad", {"radius": 1, "object_name": "M17", "max_objects": 0}, "0"),
        ("simbad", {"radius": 1, "object_name": "M17", "max_objects": True}, "True"),
    ],
)
def test_query_invalid(image, session_call_action, database, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        image.catalogs.query(database, **kwargs)
    session_call_action.assert_not_called()


def test_query_result_that_cannot_be_read(image, session_call_action, no_sleep):
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done({"catalogs": []}), None]
    with pytest.raises(CartaBadResponse):
        image.catalogs.query("simbad", object_name="M17", radius=1)


def test_search_vizier_tables(session, session_call_action, no_sleep):
    tables = {
        "center": {"ra": 1, "dec": 2},
        "tables": [{"name": "II/246/out", "id": "II/246", "description": "2MASS", "coordinateSystem": "FK5"}],
    }
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done(tables), None]
    assert session.search_vizier_tables(center=(1, 2), radius="2arcmin", keywords="2MASS") == [
        VizierTable("II/246/out", "II/246", "2MASS", "FK5")
    ]
    assert session_call_action.call_args_list[0].args == (
        "scripting.startSearchVizierTables",
        {"radius": pytest.approx(2 / 60), "radiusUnit": "deg", "center": {"ra": 1, "dec": 2}, "keywords": "2MASS"},
    )
    session_call_action.side_effect = [{"id": 7, "status": "running"}, done({"tables": [{}]}), None]
    with pytest.raises(CartaBadResponse):
        session.search_vizier_tables(object_name="M17", radius=1)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"object_name": " ", "radius": 1},
        {"center": (1, -91), "radius": 1},
        {"center": (1, 2), "radius": float("nan")},
        {"center": (1, 2), "radius": 10**400},
        with_numpy(lambda np: {"center": (1, 2), "radius": np.bool_(True)}),
    ],
)
def test_search_vizier_tables_invalid(session, session_call_action, kwargs):
    with pytest.raises(CartaValidationFailed):
        session.search_vizier_tables(**kwargs)
    session_call_action.assert_not_called()


TABLE_DESCRIPTION = {**DESCRIPTION, "type": "table"}


def columns_of(session_call_action):
    [call] = session_call_action.call_args_list
    assert call.args[:2] == ("scripting.addCatalogTable", 0)
    return {c["name"]: c for c in call.args[2]["columns"]}


def test_add_a_dictionary(session, image, session_call_action):
    session_call_action.side_effect = [TABLE_DESCRIPTION]
    table = {
        "RA": [1, 2.5, float("nan")],
        "ID": [2**60 + 1, None, 3],
        "Name": ["a", b"b", None],
        "star": [True, None, False],
        "Flux": [float("inf"), None, 1.0],
    }
    assert image.catalogs.add(table, "Mine", units={"RA": "deg"}, system="FK5") == Catalog(session, 2)
    settings = session_call_action.call_args.args[2]
    assert (settings["name"], settings["system"]) == ("Mine", "FK5")
    assert settings["columns"] == [
        {"name": "RA", "type": "number", "values": [1.0, 2.5, None], "unit": "deg"},
        {"name": "ID", "type": "integer", "values": [str(2**60 + 1), None, 3]},
        {"name": "Name", "type": "string", "values": ["a", "b", None]},
        {"name": "star", "type": "boolean", "values": [True, None, False]},
        {"name": "Flux", "type": "number", "values": [None, None, 1.0]},
    ]


def test_add_an_astropy_table(image, session_call_action):
    np = pytest.importorskip("numpy")
    astropy_table = pytest.importorskip("astropy.table")
    u = pytest.importorskip("astropy.units")
    session_call_action.side_effect = [TABLE_DESCRIPTION]
    table = astropy_table.QTable()
    table["RA"] = np.array([1.5, 2.5]) * u.deg
    table["ID"] = astropy_table.MaskedColumn(
        np.array([2**63 + 1, 5], dtype=np.uint64), mask=[False, True], description="the ID"
    )
    table["Name"] = np.array([b"a", b"bc"])
    image.catalogs.add(table)
    assert columns_of(session_call_action) == {
        "RA": {"name": "RA", "type": "number", "values": [1.5, 2.5], "unit": "deg"},
        "ID": {"name": "ID", "type": "integer", "values": [str(2**63 + 1), None], "description": "the ID"},
        "Name": {"name": "Name", "type": "string", "values": ["a", "bc"]},
    }


def test_add_a_masked_quantity(image, session_call_action):
    masked = pytest.importorskip("astropy.utils.masked")
    u = pytest.importorskip("astropy.units")
    session_call_action.side_effect = [TABLE_DESCRIPTION]
    image.catalogs.add({"x": masked.Masked([1.0, 2.0] * u.Jy, mask=[True, False])})
    assert columns_of(session_call_action)["x"] == {"name": "x", "type": "number", "values": [None, 2.0], "unit": "Jy"}


def test_add_a_structured_array(image, session_call_action):
    np = pytest.importorskip("numpy")
    session_call_action.side_effect = [TABLE_DESCRIPTION]
    image.catalogs.add(np.array([(1, 2.5), (3, 4.5)], dtype=[("a", "i4"), ("b", "f4")]))
    columns = columns_of(session_call_action)
    assert (columns["a"]["type"], columns["a"]["values"]) == ("integer", [1, 3])
    assert (columns["b"]["type"], columns["b"]["values"]) == ("number", [2.5, 4.5])


@pytest.mark.parametrize(
    "table, kwargs, message",
    [
        ([1, 2], {}, "not list"),
        ({}, {}, "no rows"),
        ({"a": []}, {}, "no rows"),
        ({"a": [1], "b": [1, 2]}, {}, "same length"),
        ({"a": "text"}, {}, "not a list"),
        ({"a": 3}, {}, "not a list"),
        ({"a": [1, "b"]}, {}, "'a' must have only numbers.*int, str"),
        ({"a": [1, True]}, {}, "bool, int"),
        ({"a": [[1, 2]]}, {}, "list"),
        ({"a": [1]}, {"units": {"b": "deg"}}, "no columns \\['b'\\]"),
        ({"a": [1]}, {"system": "x"}, "not one of ICRS"),
    ],
)
def test_add_a_bad_table(image, session_call_action, table, kwargs, message):
    with pytest.raises(CartaValidationFailed, match=message):
        image.catalogs.add(table, **kwargs)
    session_call_action.assert_not_called()


def test_read_rows(catalog, session_call_action):
    raw = {
        "rows": [4, 0],
        "numRows": 9,
        "columns": [
            {"name": "ID", "type": "Int64", "values": [str(2**60 + 1), None]},
            {"name": "Name", "type": "String", "values": ["12", None]},
        ],
    }
    session_call_action.side_effect = [raw]
    rows = catalog.read_rows(selected=True, columns=["ID", "Name"], start=1, max_rows=2)
    assert (rows.rows, rows.num_rows) == ([4, 0], 9)
    assert rows.columns == {"ID": [2**60 + 1, None], "Name": ["12", None]}
    session_call_action.assert_called_with(
        "scripting.getCatalogRows",
        2,
        {"isSelectedOnly": True, "columns": ["ID", "Name"], "start": 1, "maxRows": 2},
        response_expected=True,
        timeout=catalog.session.DRAW_TIMEOUT + catalog.session._default_timeout,
    )
    # CARTA has the other rows already.
    session_call_action.side_effect = [raw]
    catalog.read_rows()
    session_call_action.assert_called_with(
        "scripting.getCatalogRows",
        2,
        {"isSelectedOnly": False, "start": 0},
        response_expected=True,
        timeout=catalog.session._default_timeout,
    )
    session_call_action.side_effect = [{"rows": [7, 2], "numRows": 2, "columns": []}]
    assert catalog.selected_rows == [7, 2]
    assert session_call_action.call_args.args[2] == {"isSelectedOnly": True, "columns": []}
    session_call_action.side_effect = [{"rows": []}]
    with pytest.raises(CartaBadResponse):
        catalog.selected_rows


def test_select_and_show(catalog, session_call_action):
    catalog.select([3, 1], center=True)
    session_call_action.assert_called_with("scripting.selectCatalogRows", 2, [3, 1], {"isCentered": True})
    widget = {"id": "catalog-plot-0", "type": "catalog-plot", "title": "Plot", "place": "floating"}
    session_call_action.side_effect = [widget] * 3
    assert catalog.show_table().widget_id == "catalog-plot-0"
    session_call_action.assert_called_with(
        "scripting.showCatalogTable", 2, {"isFloating": False}, response_expected=True
    )
    catalog.show_scatter_plot("a", "b")
    session_call_action.assert_called_with(
        "scripting.showCatalogPlot",
        2,
        {"type": "scatter", "xColumn": "a", "yColumn": "b", "isFloating": False},
        response_expected=True,
    )
    catalog.show_histogram("a", bins=5, log_scale=False, floating=True)
    session_call_action.assert_called_with(
        "scripting.showCatalogPlot",
        2,
        {"type": "histogram", "xColumn": "a", "numBins": 5, "isLogScale": False, "isFloating": True},
        response_expected=True,
    )


def test_save_a_catalog(mocker, session, catalog, session_call_action):
    mocker.patch.object(session, "resolve_file_path", side_effect=lambda path: path)
    session_call_action.side_effect = [{"numRows": 2}, {"numRows": 1}]
    assert catalog.save("/results/a.vot", "selected", overwrite=True) == 2
    action, catalog_id, settings = session_call_action.call_args.args
    assert (action, catalog_id) == ("scripting.saveCatalog", 2)
    assert settings == {"directory": "/results", "filename": "a.vot", "rows": "selected", "canOverwrite": True}
    assert catalog.save("/a.vot", rows=[4]) == 1
    assert session_call_action.call_args.args[2] == {
        "directory": "/",
        "filename": "a.vot",
        "rows": [4],
        "canOverwrite": False,
    }
    for rows in ("some", [-1], 3):
        with pytest.raises(CartaValidationFailed, match="list of row numbers"):
            catalog.save("/a.vot", rows)


def test_catalog_to_astropy(catalog, session_call_action):
    np = pytest.importorskip("numpy")
    pytest.importorskip("astropy")
    headers = [
        {"name": "ID", "type": "Int64", "unit": "", "description": "the ID"},
        {"name": "Big", "type": "Uint64", "unit": "", "description": ""},
        {"name": "Flux", "type": "Double", "unit": "mJy/beam", "description": ""},
        {"name": "Odd", "type": "Float", "unit": "H:M:S", "description": "time"},
        {"name": "Name", "type": "String", "unit": "", "description": ""},
        {"name": "Hidden", "type": "Double", "unit": "", "description": ""},
    ]
    rows = {
        "rows": [0, 3],
        "numRows": 2,
        "columns": [
            {"name": "ID", "type": "Int64", "values": [str(2**60 + 1), None]},
            {"name": "Big", "type": "Uint64", "values": [str(2**64 - 1), 1]},
            {"name": "Flux", "type": "Double", "values": [1.5, None]},
            {"name": "Odd", "type": "Float", "values": [0.5, 1]},
            {"name": "Name", "type": "String", "values": ["a", None]},
        ],
    }
    session_call_action.side_effect = [{**DESCRIPTION, "columns": headers}, rows]
    table = catalog.to_astropy(selected=True)
    assert session_call_action.call_args.args[2] == {"isSelectedOnly": True, "start": 0}
    assert session_call_action.call_args.kwargs["timeout"] >= catalog.session.DRAW_TIMEOUT
    assert table.colnames == ["ID", "Big", "Flux", "Odd", "Name"] and table.meta == {"name": "catalog.vot"}
    assert table["ID"].tolist() == [2**60 + 1, None] and table["ID"].dtype == np.int64
    assert table["Big"].tolist() == [2**64 - 1, 1] and table["Big"].dtype == np.uint64
    assert table["Flux"].tolist() == [1.5, None] and str(table["Flux"].unit) == "mJy / beam"
    assert table["Odd"].unit is None and table["Odd"].description == "time [H:M:S]"
    assert table["Odd"].dtype == np.float32 and table["Name"].tolist() == ["a", None]


def test_missing_values_round_no_integer_and_are_no_text():
    table = {"ID": [2**60 + 1, float("nan"), 3], "Name": ["a", None, ""], "Other": ["a", float("nan"), "b"]}
    columns = {column["name"]: (column["type"], column["values"]) for column in table_columns(table)}
    assert columns == {
        "ID": ("integer", ["1152921504606846977", None, 3]),
        "Name": ("string", ["a", None, ""]),
        "Other": ("string", ["a", None, "b"]),
    }
    with pytest.raises(CartaValidationFailed, match="would round it"):
        table_columns({"x": [2**60 + 1, 1.5]})
    assert table_columns({"x": [2**60, 1.5]})[0]["type"] == "number"
