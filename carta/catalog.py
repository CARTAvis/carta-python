"""This module provides catalog overlays: tables of sources which are drawn as markers on an image.

The catalogs of an image are reached through :obj:`carta.image.Image.catalogs`, which is an :obj:`carta.catalog.ImageCatalogs` object. :obj:`carta.catalog.ImageCatalogs.load` loads a catalog file, and :obj:`carta.catalog.ImageCatalogs.query` queries SIMBAD or VizieR; both give :obj:`carta.catalog.Catalog` objects, and :obj:`carta.catalog.Catalog.plot` draws their rows. No catalog widget is opened or changed. These classes should not be instantiated directly.
"""

from __future__ import annotations

import math
import numbers
import posixpath
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, overload

from .jobs import ScriptingJob, _scripting_job_id, finish
from .units import ANGLE
from .util import CartaBadResponse, CartaValidationFailed
from .validation import (
    Any as AnyParameter,
    Boolean,
    Color,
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

if TYPE_CHECKING:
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


def _finite(value: numbers.Real) -> bool:
    """Whether a real number is finite. An integer too large for a float is not."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _plain_radius(radius: Any) -> Any:
    """The radius, with a numpy number as a float, which the angle parser accepts."""
    if isinstance(radius, numbers.Real) and not isinstance(radius, bool | int | float):
        return float(radius)
    return radius


class _Radius(PhysicalQuantity):
    """An angle, which can also be a numpy number in degrees."""

    def validate(self, value, parent):
        """Check that the value is an angle."""
        try:
            super().validate(_plain_radius(value), parent)
        except OverflowError:
            raise ValueError(f"{value} is not a finite angle.") from None


class _Real(Number):
    """A finite real number, such as a numpy scalar, but not a boolean."""

    def validate(self, value, parent):
        """Check that the value is a finite real number which is not a boolean, and that it is within any bounds."""
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise TypeError(f"{value!r} has type {type(value)} but a number was expected.")
        if not _finite(value):
            raise ValueError(f"{value} is not a finite number.")
        super().validate(float(value), parent)

    @property
    def description(self):
        """A human-readable description of this parameter descriptor."""
        return "a finite" + super().description[1:]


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


DATABASES = ("simbad", "vizier")
"""The online catalog databases."""

CENTER = Union(
    IterableOf(_Real(), min_size=2, max_size=2),
    SkyCoordParameter(),
    description="a pair of numbers (ICRS right ascension and declination in degrees) or an astropy SkyCoord",
)
"""The validator of the center of an online query."""

RADIUS = _Radius(ANGLE)
"""The validator of the radius of an online query."""


def _area(center: Any, object_name: str | None, radius: PhysicalValue) -> dict[str, Any]:
    """The area of an online query, as the scripting store of the frontend reads it."""
    if object_name is not None and not object_name.strip():
        raise CartaValidationFailed("The object name must not be blank.")
    if (center is None) == (object_name is None):
        raise CartaValidationFailed("Give either the center or the object name.")
    area: dict[str, Any] = {"radius": float(ANGLE.value_in_unit(_plain_radius(radius))), "radiusUnit": "deg"}
    if not (math.isfinite(area["radius"]) and area["radius"] > 0):
        raise CartaValidationFailed(f"The radius must be a positive finite angle, not {radius}.")
    if object_name is not None:
        area["objectName"] = object_name.strip()
    elif hasattr(center, "icrs"):
        icrs = center.icrs
        area["center"] = {"ra": float(icrs.ra.deg), "dec": float(icrs.dec.deg)}
    else:
        ra, dec = (float(v) for v in center)
        if abs(dec) > 90:
            raise CartaValidationFailed(f"The declination must be from -90 to 90 degrees, not {dec}.")
        area["center"] = {"ra": ra, "dec": dec}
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
            return Catalog(session, int(result["catalogFileId"]))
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
        return isinstance(other, Catalog) and other.session is self.session and other.catalog_id == self.catalog_id

    def __hash__(self) -> int:
        """A hash of the session and the catalog ID."""
        return hash((id(self.session), self.catalog_id))

    def describe(self) -> dict[str, Any]:
        """The state of the catalog, as the frontend describes it.

        Returns
        -------
        dict
            The keys are ``catalogFileId``, ``imageFileId``, ``type`` (``"file"``, ``"simbad"`` or ``"vizier"``), ``name``, ``directory``, ``numRows``, ``columns``, ``coordinateSystem``, ``maxRows``, ``filters``, ``numMatchingRows``, ``overlay`` (the drawn columns, system, row limit and ``numDrawn``, or ``None`` before :obj:`carta.catalog.Catalog.plot`), ``style`` and ``isLoading``.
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
        x_column: str,
        y_column: str,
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
        x_column: str,
        y_column: str,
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
        x_column: str,
        y_column: str,
        *,
        system: str | None = None,
        max_rows: int | None = None,
        filters: Mapping[str, str] | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> Catalog | ScriptingJob: ...

    @validate(
        String(),
        String(),
        NoneOr(OneOf(*SYSTEMS)),
        NoneOr(_Real(min=1, step=1)),
        NoneOr(MapOf(String(), String())),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def plot(
        self,
        x_column: str,
        y_column: str,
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
            The column of the x coordinate, such as the right ascension.
        y_column : {1}
            The column of the y coordinate, such as the declination.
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
            This catalog if *wait* is ``True``, otherwise the job. The job cannot be cancelled; cancelling it only stops waiting.

        Raises
        ------
        CartaActionFailed
            If the frontend cannot start: ``[invalid_settings]`` for an unknown column, a column which cannot hold coordinates or a filter which is not valid, ``[catalog_busy]`` if the catalog is reading rows, or ``[unknown_catalog]`` if it was removed.
        CartaJobFailed
            If the rows cannot be drawn, for example because the image or the catalog was closed. The exception's ``code`` says why.
        CartaJobTimeout
            If the rows are not drawn after *timeout* seconds.
        """
        settings: dict[str, Any] = {"xColumn": x_column, "yColumn": y_column}
        if system is not None:
            settings["system"] = system
        if max_rows is not None:
            settings["maxRows"] = int(max_rows)
        if filters is not None:
            settings["filters"] = dict(filters)
        state = self.session.call_action(
            "scripting.startPlotCatalog", self.catalog_id, settings, response_expected=True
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
        NoneOr(_Real(min=0, interval=Number.EXCLUDE)),
        NoneOr(OneOf(*SIZE_UNITS)),
        NoneOr(_Real(min=1, max=10)),
        NoneOr(String()),
        NoneOr(OneOf(*SIZE_COLUMN_UNITS)),
        NoneOr(String()),
        NoneOr(String()),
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
        colormap: str | None = None,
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
            The colormap of *color_column*, by the name which the catalog widget shows, such as ``"viridis"``.
        raw : {10}
            More settings, in the format of :obj:`carta.catalog.Catalog.style`, which a workspace saves, for example the clip and scaling of the size column under ``"sizeAxis"``. They are merged with the other parameters, which take precedence.

        Raises
        ------
        CartaValidationFailed
            If both *size_unit* and *size_column_unit* are given, or if *size_column_unit* is given without a size column.
        CartaActionFailed
            If the frontend refuses the style, for example for an unknown or non-numeric column, or if the catalog is reading rows.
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
            _axis(style, "colorAxis")["colorMap"] = colormap
        if not style:
            raise CartaValidationFailed("Give at least one setting of the style.")
        self.session.call_action("scripting.setCatalogStyle", self.catalog_id, style, response_expected=True)

    def remove(self) -> None:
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
        return [read(item) for item in result]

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
        if posixpath.basename(path.strip()) in ("", ".", ".."):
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
        NoneOr(_Real(min=1, step=1)),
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
            If neither or both of *center* and *object_name* are given, if *object_name* is blank, if the declination of *center* is not from -90 to 90 degrees, if the radius is not a positive finite angle, if *tables* is missing for VizieR or given for SIMBAD, or if a table name is blank.
        CartaActionFailed
            If the frontend cannot start the query: ``[offline]`` if the browser is offline, ``[invalid_settings]`` if it refuses the settings, ``[image_not_open]`` if the image was closed, or ``[workspace_loading]`` if a workspace is loading.
        CartaJobFailed
            If the query fails. The exception's ``code`` is ``"not_found"`` if SIMBAD does not know the object, ``"offline"`` if the browser is offline, and ``"request_failed"`` if the mirror cannot be reached; then choose another mirror in the preferences.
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
