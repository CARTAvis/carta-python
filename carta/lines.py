"""This module provides spectral line searches in Splatalogue, as the Spectral Line Query widget of CARTA makes them.

:obj:`carta.session.Session.search_lines` and :obj:`carta.image.Image.search_lines` return a :obj:`carta.lines.LineList`; it should not be instantiated directly. The frontend sends the query to Splatalogue, so the browser which runs CARTA must be able to reach it.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .jobs import ScriptingJob, _scripting_job_id, finish
from .results import _array, _read
from .util import CartaValidationFailed

if TYPE_CHECKING:
    from astropy.table import QTable

    from .session import Session

MAX_RANGE = 20e9
"""The widest frequency range of one search, in Hz, as in the Spectral Line Query widget."""


@dataclass(frozen=True)
class LineColumn:
    """One column of a line list.

    Attributes
    ----------
    key : string
        The key of the column in each row, such as ``"species"`` or ``"restFrequency"``.
    name : string
        The name which the Spectral Line Query widget shows.
    unit : string
        The unit of the values, such as ``"MHz"``, or ``""`` if they have none.
    numeric : boolean
        Whether the values are numbers. The other columns hold strings.
    """

    key: str
    name: str
    unit: str
    numeric: bool


@dataclass(frozen=True, eq=False)
class LineList:
    """The spectral lines which Splatalogue lists in a range of rest frequencies.

    It is a sequence of the lines: ``len(lines)``, ``lines[0]`` and ``for line in lines`` work, and each line is a dictionary with a value for each column key. A number which Splatalogue does not give is ``None``.

    Attributes
    ----------
    columns : list of :obj:`carta.lines.LineColumn`
        The columns: the species, the chemical name, the rest and measured frequencies in MHz with their errors, the quantum numbers, the intensities, the energies of the lower and upper levels, and the line list. Splatalogue gives some lines only a measured frequency, such as CO 2-1, so their rest frequency is ``None``.
    rows : list of dict
        One dictionary for each line, by column key.
    truncated : boolean
        Whether Splatalogue found more lines than the largest number of rows which was asked for.
    frequency_range : pair of floats
        The searched range of rest frequencies, in Hz.
    """

    columns: list[LineColumn]
    rows: list[dict[str, Any]]
    truncated: bool
    frequency_range: tuple[float, float]

    @classmethod
    def _from_frontend(cls, result: Any, frequency_range: tuple[float, float]) -> LineList:
        def read(result):
            columns = [
                LineColumn(key=c["key"], name=c["name"], unit=c["unit"], numeric=c["type"] == "number")
                for c in result["columns"]
            ]
            rows = [dict(row) for row in result["rows"]]
            return cls(columns=columns, rows=rows, truncated=bool(result["truncated"]), frequency_range=frequency_range)

        return _read("line list", read, result)

    def __len__(self) -> int:
        """The number of lines."""
        return len(self.rows)

    def __getitem__(self, index: int) -> dict[str, Any]:
        """The line with this index."""
        return self.rows[index]

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """Iterate over the lines."""
        return iter(self.rows)

    def column(self, key: str) -> Any:
        """Return the values of one column.

        Parameters
        ----------
        key : string
            The key of the column, such as ``"restFrequency"``.

        Returns
        -------
        array or list
            A numpy array of floats, with ``nan`` for a missing value, for a numeric column if numpy is installed; otherwise a list.

        Raises
        ------
        KeyError
            If there is no column with this key.
        """
        for column in self.columns:
            if column.key == key:
                values = [row.get(key) for row in self.rows]
                return _array(values) if column.numeric else values
        raise KeyError(f"There is no column {key!r}; the columns are {', '.join(c.key for c in self.columns)}.")

    def to_dict(self) -> dict[str, Any]:
        """Return the line list as a dictionary of plain values.

        Returns
        -------
        dict
            The columns as dictionaries, the rows, *truncated* and *frequency_range*.
        """
        return {
            "columns": [{"key": c.key, "name": c.name, "unit": c.unit, "numeric": c.numeric} for c in self.columns],
            "rows": [dict(row) for row in self.rows],
            "truncated": self.truncated,
            "frequency_range": list(self.frequency_range),
        }

    def to_astropy(self) -> QTable:
        """Return the line list as an astropy table.

        Returns
        -------
        :obj:`astropy.table.QTable`
            A table with a column for each column key. Frequencies and energies are quantities with their units. A column whose unit astropy does not know, such as a logarithmic intensity, holds plain numbers, and its unit is in the description of the column.

        Raises
        ------
        ImportError
            If astropy is not installed.
        """
        import astropy.units as u
        from astropy.table import Column, QTable

        table = QTable()
        for column in self.columns:
            values = self.column(column.key)
            unit = None
            if column.numeric and column.unit:
                try:
                    unit = u.Unit(column.unit.replace("^", ""))
                except ValueError:
                    unit = None
            if unit is not None:
                table[column.key] = values * unit
            else:
                table[column.key] = Column(values, description=column.unit or None)
        return table


def _search(
    session: Session,
    low: float,
    high: float,
    intensity_limit: float | None,
    max_rows: int | None,
    wait: bool,
    timeout: float | None,
) -> LineList | ScriptingJob:
    """Start a line search for rest frequencies from *low* to *high* in Hz."""
    if not (math.isfinite(low) and math.isfinite(high)) or low < 0 or not low < high:
        raise CartaValidationFailed(
            f"The frequency range must be two frequencies from 0 up, the lower first, not ({low:g}, {high:g}) Hz."
        )
    if high - low > MAX_RANGE:
        raise CartaValidationFailed(
            f"The frequency range is {(high - low) / 1e9:g} GHz wide; one search covers at most {MAX_RANGE / 1e9:g} GHz."
        )
    if intensity_limit is not None and not math.isfinite(intensity_limit):
        raise CartaValidationFailed(f"The intensity limit must be finite, not {intensity_limit}.")
    if isinstance(max_rows, bool):
        raise CartaValidationFailed(f"The largest number of rows must be a number, not {max_rows}.")
    settings: dict[str, Any] = {"frequencyMin": low / 1e6, "frequencyMax": high / 1e6}
    if intensity_limit is not None:
        settings["intensityLimit"] = float(intensity_limit)
    if max_rows is not None:
        settings["maxRows"] = int(max_rows)
    state = session.call_action("scripting.startLineSearch", settings, response_expected=True)
    job = ScriptingJob(
        session,
        _scripting_job_id(state),
        "line search",
        convert_result=lambda result: LineList._from_frontend(result, (low, high)),
        delete_when_done=True,
    )
    return finish(job, wait, timeout)
