"""This module provides catalog overlays: tables of sources which are drawn as markers on an image.

The catalogs of an image are reached through :obj:`carta.image.Image.catalogs`, which is an :obj:`carta.catalog.ImageCatalogs` object. :obj:`carta.catalog.ImageCatalogs.load` loads a catalog file, :obj:`carta.catalog.ImageCatalogs.add` adds a table from Python, and :obj:`carta.catalog.ImageCatalogs.query` queries SIMBAD or VizieR. They give :obj:`carta.catalog.Catalog` objects, and :obj:`carta.catalog.Catalog.plot` draws their rows on the image. No catalog widget is opened until :obj:`carta.catalog.Catalog.show_table`, :obj:`carta.catalog.Catalog.show_scatter_plot` or :obj:`carta.catalog.Catalog.show_histogram`. These classes should not be instantiated directly.
"""

from __future__ import annotations

import math
import posixpath
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, overload

from ._paths import split_server_path
from ._tables import read_values, table_columns, to_astropy
from .constants import Colormap
from .jobs import ScriptingJob, _scripting_job_id, finish
from .results import _read
from .units import ANGLE
from .util import CartaBadResponse, CartaValidationFailed
from .validation import (
    Any as AnyParameter,
    Boolean,
    Color,
    Constant,
    IterableOf,
    MapOf,
    NoneOr,
    Number,
    OneOf,
    PhysicalQuantity,
    SkyCoordParameter,
    String,
    Union,
    validate,
)
from .widgets import Widget

if TYPE_CHECKING:
    from astropy.table import Table

    from ._typing import PhysicalValue
    from .image import Image
    from .session import Session

SHAPES = {
    "box": 1,
    "filled_circle": 2,
    "circle": 3,
    "hexagon": 5,
    "rhomb": 7,
    "triangle_up": 9,
    "ellipse": 11,
    "triangle_down": 13,
    "hexagon_2": 15,
    "cross": 16,
    "x": 18,
    "line_segment": 20,
}
"""The marker shapes, by name, as the catalog widget offers them, with their numbers in the frontend."""

_SHAPE_NAMES = {number: name for name, number in SHAPES.items()}

SYSTEMS = ("ICRS", "FK5", "FK4", "GALACTIC", "ECLIPTIC", "Pixel0", "Pixel1")
"""The coordinate systems of catalog columns. ``Pixel0`` and ``Pixel1`` are pixel coordinates which start at 0 and at 1."""

SIZE_UNITS = ("screen px", "image px", "milliarcsec", "arcsec", "arcmin", "deg")
"""The units of a fixed marker size."""

SIZE_RANGES = {
    "screen px": (1, 50),
    "image px": (1, 50),
    "milliarcsec": (0.01, 200),
    "arcsec": (0.01, 120),
    "arcmin": (0.01, 120),
    "deg": (0.01, 10),
}
"""The smallest and largest fixed marker size in each unit of :obj:`carta.catalog.SIZE_UNITS`. The frontend clamps a size to this range."""

SIZE_COLUMN_UNITS = ("milliarcsec", "arcsec", "arcmin", "deg")
"""The angular units of the values of a size column."""


def _axis(style: dict[str, Any], key: str) -> dict[str, Any]:
    """The settings of a size or color axis in a style, which replace a value in *raw* that is not a mapping."""
    if not isinstance(style.get(key), dict):
        style[key] = {}
    return style[key]


@dataclass(frozen=True)
class CatalogColumn:
    """A column of a catalog.

    Attributes
    ----------
    name : string
        The name of the column.
    type : string
        The type of the values, such as ``"Double"``, ``"Int32"``, ``"String"`` or ``"Bool"``.
    unit : string
        The unit, or ``""``.
    description : string
        The description from the file, or ``""``.
    """

    name: str
    type: str
    unit: str
    description: str


@dataclass(frozen=True)
class CatalogRows:
    """Rows of a catalog, in the order of its table.

    Attributes
    ----------
    rows : list of integers
        The numbers of the rows, from 0, which :obj:`carta.catalog.Catalog.select` takes. For a table from Python and for an online catalog, they are the first order of the rows, whatever the filters and the sorting. For a file, they count the rows which CARTA has read, and change with the filters and the sorting.
    num_rows : integer
        How many rows there are, also those which *start* and *max_rows* leave out.
    columns : dictionary of lists
        The values of each column, by name. An astropy table or a pandas data frame can be made from it. A missing value and a number which is not finite are ``None``. Integers are exact.
    """

    rows: list[int]
    num_rows: int
    columns: dict[str, list[Any]]


DATABASES = ("simbad", "vizier")
"""The online catalog databases."""

CENTER = Union(
    IterableOf(Number(), min_size=2, max_size=2),
    SkyCoordParameter(),
    description="a pair of finite numbers (ICRS right ascension and declination in degrees) or an astropy SkyCoord with finite coordinates",
)
"""The validator of the center of an online query."""

RADIUS = PhysicalQuantity(ANGLE)
"""The validator of the radius of an online query."""


def _place(center: Any, object_name: str | None) -> dict[str, Any]:
    """The center of an online query, as the scripting store of the frontend reads it."""
    if object_name is not None and not object_name.strip():
        raise CartaValidationFailed("The object name must not be blank.")
    if (center is None) == (object_name is None):
        raise CartaValidationFailed("Give either the center or the object name.")
    if object_name is not None:
        return {"objectName": object_name.strip()}
    if hasattr(center, "icrs"):
        icrs = center.icrs
        ra, dec = float(icrs.ra.deg), float(icrs.dec.deg)
        if not (math.isfinite(ra) and math.isfinite(dec)):
            raise CartaValidationFailed(f"The center must have a finite right ascension and declination, not {center}.")
    else:
        ra, dec = (float(v) for v in center)
        if abs(dec) > 90:
            raise CartaValidationFailed(f"The declination must be from -90 to 90 degrees, not {dec}.")
    return {"center": {"ra": ra, "dec": dec}}


def _area(center: Any, object_name: str | None, radius: PhysicalValue) -> dict[str, Any]:
    """The area of an online query, as the scripting store of the frontend reads it."""
    area = {"radius": ANGLE.value_in_unit(radius), "radiusUnit": "deg", **_place(center, object_name)}
    if not area["radius"] > 0:
        raise CartaValidationFailed(f"The radius must be a positive angle, not {radius}.")
    return area


def _center(result: Any) -> tuple[float, float]:
    return result["center"]["ra"], result["center"]["dec"]


@dataclass(frozen=True)
class VizierTable:
    """A VizieR table which covers an area.

    Attributes
    ----------
    name : string
        The name of the table, such as ``"II/246/out"``, which :obj:`carta.catalog.ImageCatalogs.query` takes.
    id : string
        The ID of the table in VizieR.
    description : string
        The description of the table.
    coordinate_system : string
        The coordinate system of its positions, such as ``"FK5"``.
    """

    name: str
    id: str
    description: str
    coordinate_system: str


@dataclass(frozen=True)
class CatalogQuery:
    """The catalogs which an online query loaded.

    It is a sequence of the catalogs: ``len(query)``, ``query[0]`` and ``for catalog in query`` work.

    Attributes
    ----------
    center : pair of floats
        The center of the query, as ICRS right ascension and declination in degrees. For a query by object name it is the position of the object.
    catalogs : list of :obj:`carta.catalog.Catalog`
        One catalog for SIMBAD, or one for each VizieR table which has sources in the area. It is empty if no source was found.
    """

    center: tuple[float, float]
    catalogs: list[Catalog]

    def __len__(self) -> int:
        """The number of catalogs."""
        return len(self.catalogs)

    def __getitem__(self, index: int) -> Catalog:
        """The catalog with this index."""
        return self.catalogs[index]

    def __iter__(self) -> Iterator[Catalog]:
        """Iterate over the catalogs."""
        return iter(self.catalogs)


def _search_vizier_tables(
    session: Session,
    radius: PhysicalValue,
    center: Any,
    object_name: str | None,
    keywords: str | None,
    wait: bool,
    timeout: float | None,
) -> list[VizierTable] | ScriptingJob:
    settings = _area(center, object_name, radius)
    if keywords:
        settings["keywords"] = keywords
    state = session.call_action("scripting.startSearchVizierTables", settings, response_expected=True)

    def convert(result: Any) -> list[VizierTable]:
        try:
            return [
                VizierTable(
                    name=t["name"], id=t["id"], description=t["description"], coordinate_system=t["coordinateSystem"]
                )
                for t in result["tables"]
            ]
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned VizieR tables which cannot be read: {result!r}.") from e

    job = ScriptingJob(
        session, _scripting_job_id(state), "VizieR table search", convert_result=convert, delete_when_done=True
    )
    return finish(job, wait, timeout)


def _description_reader(session: Session) -> Any:
    def read(result: Any) -> Catalog:
        try:
            return Catalog(session, int(result["catalogId"]))
        except (KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The frontend returned a catalog which cannot be read: {result!r}.") from e

    return read


class Catalog:
    """A catalog which is loaded onto an image.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session.
    catalog_id : integer
        The ID of the catalog in the frontend.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session.
    catalog_id : integer
        The ID of the catalog in the frontend.
    """

    def __init__(self, session: Session, catalog_id: int) -> None:
        self.session = session
        self.catalog_id = catalog_id

    def __repr__(self) -> str:
        """A representation with the catalog ID."""
        return f"{self.__class__.__name__}(catalog_id={self.catalog_id})"

    def __eq__(self, other: object) -> bool:
        """Whether *other* is the same catalog of the same session."""
        if not isinstance(other, Catalog):
            return NotImplemented
        return other.session is self.session and other.catalog_id == self.catalog_id

    def __hash__(self) -> int:
        """A hash of the session and the catalog ID."""
        return hash((id(self.session), self.catalog_id))

    def describe(self) -> dict[str, Any]:
        """The state of the catalog, as the frontend describes it.

        Returns
        -------
        dict
            The keys are ``catalogId``, ``imageFileId``, ``type`` (``"file"``, ``"simbad"``, ``"vizier"`` or ``"table"``), ``name``, ``directory``, ``numRows``, ``columns``, ``coordinateSystem``, ``maxRows``, ``filters``, ``numMatchingRows``, ``overlay`` (the drawn columns, system, row limit and ``numDrawn``, or ``None`` before :obj:`carta.catalog.Catalog.plot`), ``style`` and ``isLoading``.
        """
        return self.session.call_action("scripting.getCatalog", self.catalog_id, response_expected=True)

    @property
    def name(self) -> str:
        """The name of the catalog file, or of the online query."""
        return self.describe()["name"]

    @property
    def num_rows(self) -> int:
        """The number of rows of the catalog."""
        return self.describe()["numRows"]

    @property
    def columns(self) -> list[CatalogColumn]:
        """The columns of the catalog."""
        return [
            CatalogColumn(name=c["name"], type=c["type"], unit=c["unit"], description=c["description"])
            for c in self.describe()["columns"]
        ]

    @property
    def filters(self) -> dict[str, str]:
        """The filter of each filtered column, with the syntax of the catalog widget."""
        return dict(self.describe()["filters"])

    @property
    def num_matching_rows(self) -> int | None:
        """The number of rows which match the filters, or ``None`` until the backend has counted them."""
        return self.describe()["numMatchingRows"]

    @property
    def num_drawn(self) -> int:
        """The number of rows which are drawn on the image, or 0 before :obj:`carta.catalog.Catalog.plot`."""
        overlay = self.describe()["overlay"]
        return 0 if overlay is None else overlay["numDrawn"]

    @property
    def style(self) -> dict[str, Any]:
        """The style of the markers, in the format which a workspace saves and :obj:`carta.catalog.Catalog.set_style` takes as *raw*."""
        return dict(self.describe()["style"])

    @property
    def shape(self) -> str | int:
        """The marker shape, as a name from :obj:`carta.catalog.SHAPES`, or the number of a shape which this version does not know."""
        number = self.describe()["style"]["shape"]
        return _SHAPE_NAMES.get(number, number)

    @overload
    def plot(
        self,
        x_column: str | None = None,
        y_column: str | None = None,
        *,
        system: str | None = None,
        max_rows: int | None = None,
        filters: Mapping[str, str] | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> Catalog: ...
    @overload
    def plot(
        self,
        x_column: str | None = None,
        y_column: str | None = None,
        *,
        system: str | None = None,
        max_rows: int | None = None,
        filters: Mapping[str, str] | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def plot(
        self,
        x_column: str | None = None,
        y_column: str | None = None,
        *,
        system: str | None = None,
        max_rows: int | None = None,
        filters: Mapping[str, str] | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Catalog | ScriptingJob: ...

    @validate(
        NoneOr(String()),
        NoneOr(String()),
        NoneOr(OneOf(*SYSTEMS)),
        NoneOr(Number(min=1, step=1)),
        NoneOr(MapOf(String(), String())),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def plot(
        self,
        x_column: str | None = None,
        y_column: str | None = None,
        *,
        system: str | None = None,
        max_rows: int | None = None,
        filters: Mapping[str, str] | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Catalog | ScriptingJob:
        """Draw the rows of the catalog on its image, as the Plot button of the catalog widget does.

        The rows which match the filters are drawn, up to *max_rows*. Plotting again replaces the drawn rows.

        Parameters
        ----------
        x_column : {0}
            The column of the x coordinate, such as the right ascension. By default CARTA chooses it from the names and the units of the columns.
        y_column : {1}
            The column of the y coordinate, such as the declination. By default CARTA chooses it.
        system : {2}
            The coordinate system of the columns. The default is the system of the catalog file. It also becomes the system of the catalog.
        max_rows : {3}
            The largest number of rows to draw. The default is the row limit of the catalog.
        filters : {4}
            The filter of each column, with the syntax of the catalog widget: for example ``{{"Jmag": "<12"}}``, ``">=3"``, ``"1..5"`` (between, without the ends), ``"1...5"`` (with the ends), ``"==2"``, ``"!=2"``, or text which the values must contain. These filters replace every filter, and ``{{}}`` removes them. By default the filters stay as they are.
        wait : {5}
            Whether to wait until every row is drawn. The default is ``True``.
        timeout : {6}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.catalog.Catalog` or :obj:`carta.jobs.ScriptingJob`
            This catalog if *wait* is ``True``, otherwise the job. Cancelling the job only stops waiting for the rows.

        Raises
        ------
        CartaValidationFailed
            If CARTA cannot choose the columns (the message lists them), for an unknown column, a column which cannot hold coordinates, or a filter which is not valid.
        CartaActionFailed
            If the frontend cannot start, for example if the catalog is reading rows or was removed.
        CartaJobFailed
            If the rows cannot be drawn, for example because the image or the catalog was closed. The exception's ``reason`` says why.
        CartaJobTimeout
            If the rows are not drawn after *timeout* seconds.
        """
        settings: dict[str, Any] = {}
        if x_column is not None:
            settings["xColumn"] = x_column
        if y_column is not None:
            settings["yColumn"] = y_column
        if system is not None:
            settings["system"] = system
        if max_rows is not None:
            settings["maxRows"] = int(max_rows)
        if filters is not None:
            settings["filters"] = dict(filters)
        state = self.session.call_action(
            "scripting.startCatalogOverlay", self.catalog_id, settings, response_expected=True
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "catalog plot",
            convert_result=lambda result: self,
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @validate(
        NoneOr(Color()),
        NoneOr(Color()),
        NoneOr(OneOf(*SHAPES)),
        NoneOr(Number(min=0, interval=Number.EXCLUDE)),
        NoneOr(OneOf(*SIZE_UNITS)),
        NoneOr(Number(min=1, max=10)),
        NoneOr(String()),
        NoneOr(OneOf(*SIZE_COLUMN_UNITS)),
        NoneOr(String()),
        NoneOr(Constant(Colormap)),
        NoneOr(MapOf(String(), AnyParameter())),
    )
    def set_style(
        self,
        color: str | None = None,
        highlight_color: str | None = None,
        shape: str | None = None,
        size: float | None = None,
        size_unit: str | None = None,
        thickness: float | None = None,
        size_column: str | None = None,
        size_column_unit: str | None = None,
        color_column: str | None = None,
        colormap: Colormap | None = None,
        raw: Mapping[str, Any] | None = None,
    ) -> None:
        """Change the style of the markers.

        Parameters which are not given keep their value.

        The markers have one of two size modes, as in the Mode buttons of the catalog widget:

        * A fixed size (``"Custom"`` in the widget). Every marker has the size *size* in *size_unit*, which may be pixels or an angle on the sky. A *size_column* in this mode scales the markers between the smallest and the largest size of ``"sizeAxis"`` in *raw*, in *size_unit*. Giving *size_unit* chooses this mode.
        * Angular sizes from a column (``"Angular size"`` in the widget). Each marker is as large on the sky as the value of *size_column*, read in *size_column_unit*. The values are diameters, or radii with ``raw={{"sourceRadiusType": "radius"}}``. Without a size column, no marker is drawn. Giving *size_column_unit* chooses this mode. The widget offers only circles and ellipses in this mode.

        Parameters
        ----------
        color : {0}
            The color of the markers.
        highlight_color : {1}
            The color of selected markers.
        shape : {2}
            The marker shape.
        size : {3}
            The fixed size of the markers, in *size_unit*. The frontend clamps it to the range of the unit in :obj:`carta.catalog.SIZE_RANGES`: 1 to 50 screen or image pixels, 0.01 to 200 milliarcseconds, 0.01 to 120 arcseconds or arcminutes, or 0.01 to 10 degrees. It is not used while the sizes come from a column in *size_column_unit*.
        size_unit : {4}
            The unit of the fixed size. Giving it chooses the fixed size mode, even if *size* is not given; then the current size is clamped to the range of the new unit.
        thickness : {5}
            The line width of the markers, from 1 to 10.
        size_column : {6}
            A numeric column which sets the size of each marker, or ``""`` to give every marker the fixed size. ``""`` also chooses the fixed size mode.
        size_column_unit : {7}
            The angular unit of the values of *size_column*. Giving it chooses the mode of angular sizes from a column. It needs a size column: *size_column*, or the size column which the catalog already has.
        color_column : {8}
            A numeric column which sets the color of each marker, or ``""`` to use *color* for every marker.
        colormap : {9}
            The colormap of *color_column*.
        raw : {10}
            More settings, in the format of :obj:`carta.catalog.Catalog.style`, which a workspace saves, for example the clip and scaling of the size column under ``"sizeAxis"``. They are merged with the other parameters, which take precedence.

        Raises
        ------
        CartaValidationFailed
            If both *size_unit* and *size_column_unit* are given, or if *size_column_unit* is given without a size column, or for an unknown or non-numeric column.
        CartaActionFailed
            If the catalog is reading rows or was removed.
        """
        style: dict[str, Any] = (
            {} if raw is None else {k: dict(v) if isinstance(v, Mapping) else v for k, v in raw.items()}
        )
        if color is not None:
            style["color"] = color
        if highlight_color is not None:
            style["highlightColor"] = highlight_color
        if shape is not None:
            style["shape"] = SHAPES[shape]
        if size is not None:
            style["size"] = float(size)
        if size_unit is not None and size_column_unit is not None:
            raise CartaValidationFailed(
                "Give size_unit for a fixed size, or size_column_unit for angular sizes from a column, not both."
            )
        if size_unit is not None or size_column == "":
            style["displayMode"] = "Custom"
        if size_unit is not None:
            style["canvasSizeUnit"] = size_unit
        if size_column_unit is not None:
            column = size_column
            if column is None and "sizeAxis" in style:
                # A size axis in raw which is not a mapping, or a column of None, gives no column.
                size_axis = style["sizeAxis"]
                if not isinstance(size_axis, Mapping):
                    column = ""
                elif "mapColumn" in size_axis:
                    column = size_axis["mapColumn"]
            if column is None and "mapColumn" not in style.get("sizeAxis", {}):
                column = self.style.get("sizeAxis", {}).get("mapColumn", "None")
            if not isinstance(column, str) or column in ("", "None"):
                raise CartaValidationFailed("Give a size column with size_column_unit.")
            style["displayMode"] = "Angular size"
            style["worldSizeUnit"] = size_column_unit
        if thickness is not None:
            style["thickness"] = float(thickness)
        if size_column is not None:
            _axis(style, "sizeAxis")["mapColumn"] = size_column or "None"
        if color_column is not None:
            _axis(style, "colorAxis")["mapColumn"] = color_column or "None"
        if colormap is not None:
            _axis(style, "colorAxis")["colorMap"] = Colormap(colormap).value
        if not style:
            raise CartaValidationFailed("Give at least one setting of the style.")
        self.session.call_action("scripting.setCatalogStyle", self.catalog_id, style, response_expected=True)

    @validate(
        Boolean(),
        NoneOr(IterableOf(String(), min_size=1)),
        Number(min=0, step=1),
        NoneOr(Number(min=1, step=1)),
    )
    def read_rows(
        self,
        selected: bool = False,
        *,
        columns: Sequence[str] | None = None,
        start: int = 0,
        max_rows: int | None = None,
    ) -> CatalogRows:
        """The rows of the catalog, or only those which are selected.

        The user selects rows with a click in the table, on the markers or in a plot, and a script with :obj:`carta.catalog.Catalog.select`. :obj:`carta.session.Session.changes` can wait for a selection, which is the change ``"catalogSelectionChanged"``.

        These are the rows which match the filters. Of a file, CARTA has read only the first ones, and only the columns which its table shows, until :obj:`carta.catalog.Catalog.plot` reads all up to its *max_rows*. Selected rows are all given: CARTA first reads those which its table has not read, such as rows which the user selected in a plot. This is usually fast, but it can take half a minute for many rows far apart in a large file, over a slow connection. Giving only the *columns* which are needed makes it faster.

        Parameters
        ----------
        selected : {0}
            Whether to give only the selected rows.
        columns : {1}
            The names of the columns to give. By default, all which CARTA has read.
        start : {2}
            How many rows to leave out at the start.
        max_rows : {3}
            The most rows to give. By default, all.

        Returns
        -------
        :obj:`carta.catalog.CatalogRows`
            The rows.

        Raises
        ------
        CartaValidationFailed
            For a column which the catalog does not have, or which CARTA has not read.
        CartaActionFailed
            If the catalog is reading rows, or was removed, or if the filters or the order change while the selected rows are read.
        """
        options: dict[str, Any] = {"isSelectedOnly": bool(selected), "start": int(start)}
        if columns is not None:
            options["columns"] = list(columns)
        if max_rows is not None:
            options["maxRows"] = int(max_rows)
        return self._read_rows(options)

    def _read_rows(self, options: dict[str, Any]) -> CatalogRows:
        # The server sends the selected rows which the table does not have, in the worst case with hundreds of requests.
        extra_time = self.session.DRAW_TIMEOUT if options["isSelectedOnly"] else 0
        raw = self.session.call_action(
            "scripting.getCatalogRows",
            self.catalog_id,
            options,
            response_expected=True,
            timeout=extra_time + self.session._default_timeout,
        )
        return _read(
            "rows of a catalog",
            lambda raw: CatalogRows(
                rows=[int(row) for row in raw["rows"]],
                num_rows=int(raw["numRows"]),
                columns={column["name"]: read_values(column) for column in raw["columns"]},
            ),
            raw,
        )

    def to_astropy(self, selected: bool = False) -> Table:
        """The rows of the catalog as an astropy table, with the units and the descriptions of the columns.

        These are the rows and columns of :obj:`carta.catalog.Catalog.read_rows`: those which match the filters, and of a file only those which CARTA has read. Selected rows are all given, also those which the table of CARTA has not read.

        Parameters
        ----------
        selected : bool
            Whether to give only the selected rows. CARTA may have to read them first, as for :obj:`carta.catalog.Catalog.read_rows`.

        Returns
        -------
        :obj:`astropy.table.Table`
            The table. A column with missing values is masked. Integers are exact. The name of the catalog is in ``meta["name"]``.

        Raises
        ------
        ImportError
            If astropy is not installed.
        CartaActionFailed
            If the catalog is reading rows, or was removed.
        """
        description = self.describe()
        rows = self.read_rows(selected)
        return to_astropy(description["name"], description["columns"], rows.columns)

    @validate(
        String(),
        Union(
            OneOf("all", "filtered", "selected"),
            IterableOf(Number(min=0, step=1)),
            description='"all", "filtered", "selected" or a list of row numbers',
        ),
        Boolean(),
    )
    def save(self, path: str, rows: str | Sequence[int] = "all", *, overwrite: bool = False) -> int:
        """Save the catalog to a VOTable on the server.

        The file has every column, also those which the table hides, with their units and descriptions, and the coordinate system. Integers are exact. CARTA can open the file with :obj:`carta.catalog.ImageCatalogs.load`, and astropy with :obj:`astropy.table.Table.read`.

        This works for the results of online queries and for tables from Python. A catalog from a file is a file already.

        Parameters
        ----------
        path : {0}
            The new file, which ends with ``.vot`` or ``.xml``. It is relative to the current folder of the session, or absolute from the top-level folder of the backend.
        rows : {1}
            Which rows to save: all, those which match the filters, those which are selected, or the rows with these numbers (see :obj:`carta.catalog.CatalogRows.rows`). They are saved in the first order of the catalog.
        overwrite : {2}
            Whether to replace a file which exists. The default is ``False``.

        Returns
        -------
        integer
            The number of rows which were saved.

        Raises
        ------
        CartaValidationFailed
            If the file exists and *overwrite* is not set (the ``reason`` is ``"file_exists"``), if the path does not end with ``.vot`` or ``.xml``, or if there are no such rows.
        CartaActionFailed
            If the catalog is from a file, if the server is read-only, or if the file cannot be written.
        """
        directory, file_name = split_server_path(path)
        settings = {
            "directory": self.session.resolve_file_path(directory),
            "filename": file_name,
            "rows": rows if isinstance(rows, str) else [int(row) for row in rows],
            "canOverwrite": bool(overwrite),
        }
        # The browser sends the whole file to the server.
        raw = self.session.call_action(
            "scripting.saveCatalog",
            self.catalog_id,
            settings,
            response_expected=True,
            timeout=self.session.DRAW_TIMEOUT + self.session._default_timeout,
        )
        return _read("saved catalog", lambda raw: int(raw["numRows"]), raw)

    @property
    def selected_rows(self) -> list[int]:
        """The numbers of the selected rows. :obj:`carta.catalog.Catalog.read_rows` gives their values."""
        # Without columns, CARTA does not have to read the rows.
        return self._read_rows({"isSelectedOnly": True, "columns": []}).rows

    @validate(IterableOf(Number(min=0, step=1)), Boolean())
    def select(self, rows: Sequence[int], *, center: bool = False) -> None:
        """Select rows. They are marked in the table, in the plots and on the image.

        Parameters
        ----------
        rows : {0}
            The numbers of the rows, as :obj:`carta.catalog.CatalogRows.rows` has them. They replace the selection, and an empty list clears it.
        center : {1}
            Whether to move the view of the image to the selected rows, as a click in the table does. The catalog must be drawn on the image.

        Raises
        ------
        CartaValidationFailed
            For a row which the table does not have, or which the filters hide.
        CartaActionFailed
            If the catalog is reading rows, or was removed.
        """
        self.session.call_action(
            "scripting.selectCatalogRows",
            self.catalog_id,
            [int(row) for row in rows],
            {"isCentered": bool(center)},
        )

    @validate(Boolean())
    def show_table(self, *, floating: bool = False) -> Widget:
        """Show the catalog to the user in a table, where they can filter, sort and select rows.

        The table widget which is open shows it, and a new one opens if there is none. The image of the catalog becomes the active image.

        Parameters
        ----------
        floating : {0}
            Whether to open a new widget where the menu of the GUI opens it, above the layout, where it can cover the image. By default it is beside the image: a tab of the largest panel which has no image, or above the other panels if that panel is too small for it.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget.
        """
        raw = self.session.call_action(
            "scripting.showCatalogTable", self.catalog_id, {"isFloating": bool(floating)}, response_expected=True
        )
        return Widget._from_frontend(self.session, raw)

    def _show_plot(self, **settings: Any) -> Widget:
        given = {name: value for name, value in settings.items() if value is not None}
        raw = self.session.call_action("scripting.showCatalogPlot", self.catalog_id, given, response_expected=True)
        return Widget._from_frontend(self.session, raw)

    @validate(String(), String(), Boolean())
    def show_scatter_plot(self, x_column: str, y_column: str, *, floating: bool = False) -> Widget:
        """Show the user a scatter plot of two columns, in a new widget.

        Points which the user selects in the plot are selected in the table and on the image too. The image of the catalog becomes the active image.

        Parameters
        ----------
        x_column : {0}
            The column of the x axis. It must have numbers.
        y_column : {1}
            The column of the y axis. It must have numbers.
        floating : {2}
            Whether to open a new widget where the menu of the GUI opens it, above the layout, where it can cover the image. By default it is beside the image: a tab of the largest panel which has no image, or above the other panels if that panel is too small for it.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget.

        Raises
        ------
        CartaValidationFailed
            For a column which the catalog does not have, or which has no numbers.
        CartaActionFailed
            If the catalog is reading rows, or was removed.
        """
        return self._show_plot(type="scatter", xColumn=x_column, yColumn=y_column, isFloating=bool(floating))

    @validate(String(), NoneOr(Number(min=1, step=1)), NoneOr(Boolean()), Boolean())
    def show_histogram(
        self, x_column: str, *, bins: int | None = None, log_scale: bool | None = None, floating: bool = False
    ) -> Widget:
        """Show the user a histogram of a column, in a new widget.

        Parameters
        ----------
        x_column : {0}
            The column. It must have numbers.
        bins : {1}
            The number of bins. By default, CARTA chooses it.
        log_scale : {2}
            Whether the axis of the counts is logarithmic. It is by default, as in the histograms which the user opens.
        floating : {3}
            Whether to open a new widget where the menu of the GUI opens it, above the layout, where it can cover the image. By default it is beside the image: a tab of the largest panel which has no image, or above the other panels if that panel is too small for it.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget.

        Raises
        ------
        CartaValidationFailed
            For a column which the catalog does not have, or which has no numbers.
        CartaActionFailed
            If the catalog is reading rows, or was removed.
        """
        return self._show_plot(
            type="histogram",
            xColumn=x_column,
            numBins=None if bins is None else int(bins),
            isLogScale=log_scale,
            isFloating=bool(floating),
        )

    def close(self) -> None:
        """Close the catalog and remove its markers."""
        self.session.call_action("scripting.removeCatalog", self.catalog_id)


class ImageCatalogs:
    """The catalogs of an image.

    This object is :obj:`carta.image.Image.catalogs`; it should not be instantiated directly.

    Parameters
    ----------
    image : :obj:`carta.image.Image`
        The image.

    Attributes
    ----------
    image : :obj:`carta.image.Image`
        The image.
    session : :obj:`carta.session.Session`
        The session.
    """

    def __init__(self, image: Image) -> None:
        self.image = image
        self.session = image.session

    def list(self) -> list[Catalog]:
        """The catalogs of this image.

        Returns
        -------
        list of :obj:`carta.catalog.Catalog`
            The catalogs, in the order in which they were loaded.
        """
        result = self.session.call_action("scripting.listCatalogs", self.image.image_id, response_expected=True)
        read = _description_reader(self.session)
        try:
            return [read(item) for item in result]
        except TypeError as e:
            raise CartaBadResponse(f"The frontend returned a list of catalogs which cannot be read: {result!r}.") from e

    @overload
    def load(self, path: str, *, wait: Literal[True] = True, timeout: float | None = None) -> Catalog: ...
    @overload
    def load(self, path: str, *, wait: Literal[False], timeout: float | None = None) -> ScriptingJob: ...
    @overload
    def load(self, path: str, *, wait: bool = True, timeout: float | None = None) -> Catalog | ScriptingJob: ...

    @validate(String(), Boolean(), NoneOr(Number.POSITIVE))
    def load(self, path: str, *, wait: bool = True, timeout: float | None = None) -> Catalog | ScriptingJob:
        """Load a catalog file onto this image.

        CARTA reads VOTable and FITS table files. The catalog is not drawn until :obj:`carta.catalog.Catalog.plot` chooses its coordinate columns. No catalog widget is opened.

        Parameters
        ----------
        path : {0}
            The path of the catalog file on the computer where the backend runs, relative to the current folder of the session or to the top-level folder of the backend.
        wait : {1}
            Whether to wait until the catalog is loaded. The default is ``True``.
        timeout : {2}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.catalog.Catalog` or :obj:`carta.jobs.ScriptingJob`
            The catalog if *wait* is ``True``, otherwise the job. Cancelling the job closes the catalog if the backend has read it.

        Raises
        ------
        CartaValidationFailed
            If *path* does not name a file, for example ``""`` or a path which ends with ``"/"``.
        CartaJobFailed
            If the catalog cannot be loaded, for example because the file cannot be read (code ``"request_failed"``) or the image was closed.
        CartaJobTimeout
            If the catalog is not loaded after *timeout* seconds.
        """
        if split_server_path(path.strip())[1] in ("", ".", ".."):
            raise CartaValidationFailed(
                f"The catalog path {path!r} does not name a file. Give the path of a catalog file."
            )
        directory, filename = posixpath.split(self.session.resolve_file_path(path))
        state = self.session.call_action(
            "scripting.startLoadCatalog",
            self.image.image_id,
            {"directory": directory, "filename": filename},
            response_expected=True,
        )
        job = ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "catalog load",
            convert_result=_description_reader(self.session),
            delete_when_done=True,
        )
        return finish(job, wait, timeout)

    @validate(AnyParameter(), String(), NoneOr(MapOf(String(), String())), NoneOr(OneOf(*SYSTEMS)))
    def add(
        self,
        table: Any,
        name: str = "Table",
        *,
        units: Mapping[str, str] | None = None,
        system: str | None = None,
    ) -> Catalog:
        """Add a table from Python to this image, as a catalog.

        No file is needed, so it also works with a server where you cannot write. The user can filter, sort and select the rows, and a workspace saves them, up to 4 MB for all tables together, or about 200,000 values. Show the table with :obj:`carta.catalog.Catalog.show_table`, or draw the rows on the image with :obj:`carta.catalog.Catalog.plot`. The columns do not need to have positions.

        Parameters
        ----------
        table : {0}
            The columns by name, for example ``{{"RA": [1.5, 2.5], "DEC": [3.1, 3.2], "ID": [7, 8]}}``, an astropy table, a pandas data frame or a numpy structured array. Each column has only numbers, only text or only booleans. ``None``, NaN and a masked value are missing values. Infinity becomes a missing value too.
        name : {1}
            The name of the catalog, which the user sees.
        units : {2}
            The unit of each column, such as ``{{"RA": "deg"}}``. They replace the units of an astropy table. CARTA uses them to find the columns of the positions, and to read them.
        system : {3}
            The coordinate system of the position columns. The default is ICRS.

        Returns
        -------
        :obj:`carta.catalog.Catalog`
            The catalog.

        Raises
        ------
        CartaValidationFailed
            For a table without rows, columns of different lengths, a column with values of different types or of another type, such as times, or an integer with more than 64 bits.
        CartaActionFailed
            If the image was closed.
        """
        settings: dict[str, Any] = {"name": name, "columns": table_columns(table, units)}
        if system is not None:
            settings["system"] = system
        raw = self.session.call_action(
            "scripting.addCatalogTable", self.image.image_id, settings, response_expected=True
        )
        return _description_reader(self.session)(raw)

    @overload
    def query(
        self,
        database: str,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        tables: str | Sequence[str] | None = None,
        max_objects: int | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> CatalogQuery: ...
    @overload
    def query(
        self,
        database: str,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        tables: str | Sequence[str] | None = None,
        max_objects: int | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...
    @overload
    def query(
        self,
        database: str,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        tables: str | Sequence[str] | None = None,
        max_objects: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> CatalogQuery | ScriptingJob: ...

    @validate(
        OneOf(*DATABASES),
        RADIUS,
        NoneOr(CENTER),
        NoneOr(String()),
        NoneOr(Union(String(), IterableOf(String(), min_size=1), description="a table name or a list of table names")),
        NoneOr(Number(min=1, step=1)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def query(
        self,
        database: str,
        *,
        radius: PhysicalValue,
        center: Any = None,
        object_name: str | None = None,
        tables: str | Sequence[str] | None = None,
        max_objects: int | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> CatalogQuery | ScriptingJob:
        """Query SIMBAD or VizieR for the sources in a circle, and load them onto this image as catalogs.

        This is the query of the Online Catalog Query dialog, but the dialog and the catalog widget are not opened or changed. The browser which runs CARTA sends the query to the mirror which is chosen in the Online Catalog Query preferences, so it must be able to reach it. Draw the catalogs with :obj:`carta.catalog.Catalog.plot`.

        Parameters
        ----------
        database : {0}
            The database.
        radius : {1}
            The radius of the circle, in degrees, or as a string with a unit such as ``"3arcmin"``, or an astropy quantity.
        center : {2}
            The center of the circle. VizieR reads it as J2000.
        object_name : {3}
            The name of an object whose position SIMBAD knows, such as ``"M17"``, as the center instead of *center*.
        tables : {4}
            The VizieR tables to read, such as ``["II/246/out"]``, or the name of one table, such as ``"II/246/out"``. :obj:`carta.session.Session.search_vizier_tables` finds them. VizieR only, and needed for it.
        max_objects : {5}
            The largest number of sources of each catalog. The default is 1000.
        wait : {6}
            Whether to wait for the catalogs. The default is ``True``.
        timeout : {7}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit.

        Returns
        -------
        :obj:`carta.catalog.CatalogQuery` or :obj:`carta.jobs.ScriptingJob`
            The center and the catalogs if *wait* is ``True``, otherwise the job. Cancelling the job stops waiting, and closes the catalogs which arrive later.

        Raises
        ------
        CartaValidationFailed
            If neither or both of *center* and *object_name* are given, if *object_name* is blank, if the declination of *center* is not from -90 to 90 degrees, if the radius is not a positive finite angle, if *tables* is missing for VizieR or given for SIMBAD, if a table name is blank, or if SIMBAD does not know the object (the exception's ``reason`` is ``"not_found"``).
        CartaActionFailed
            If the frontend cannot start the query, for example if the browser is offline, or if a workspace is loading.
        CartaJobFailed
            If the query fails. The exception's ``reason`` is ``"offline"`` if the browser is offline, and ``"request_failed"`` if the mirror cannot be reached; then choose another mirror in the preferences.
        CartaJobTimeout
            If the catalogs are not loaded after *timeout* seconds.
        """
        if (database == "vizier") != (tables is not None):
            raise CartaValidationFailed("Give the tables for VizieR, and no tables for SIMBAD.")
        settings: dict[str, Any] = {"database": database, **_area(center, object_name, radius)}
        if tables is not None:
            settings["tables"] = [tables] if isinstance(tables, str) else list(tables)
            if any(not table.strip() for table in settings["tables"]):
                raise CartaValidationFailed("The names of the tables must not be blank.")
        if max_objects is not None:
            settings["maxObjects"] = int(max_objects)
        state = self.session.call_action(
            "scripting.startQueryCatalog", self.image.image_id, settings, response_expected=True
        )
        read = _description_reader(self.session)

        def convert(result: Any) -> CatalogQuery:
            try:
                return CatalogQuery(center=_center(result), catalogs=[read(c) for c in result["catalogs"]])
            except (KeyError, TypeError) as e:
                raise CartaBadResponse(
                    f"The frontend returned a catalog query which cannot be read: {result!r}."
                ) from e

        job = ScriptingJob(
            self.session, _scripting_job_id(state), "catalog query", convert_result=convert, delete_when_done=True
        )
        return finish(job, wait, timeout)
