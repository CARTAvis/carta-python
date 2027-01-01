"""Reads tables from Python for :obj:`carta.catalog.ImageCatalogs.add`, and gives rows back."""

from __future__ import annotations

import math
import sys
from collections.abc import Iterable, Mapping
from typing import Any

from .util import CartaValidationFailed

# The largest integer which every JSON reader keeps
_MAX_JSON_INTEGER = 2**53 - 1


def _columns_of(table: Any) -> list[tuple[str, Any]]:
    """The names and the columns of a mapping, an astropy table, a pandas data frame or a numpy structured array."""
    names: Iterable[Any]
    if isinstance(table, Mapping):
        names = table.keys()
    elif hasattr(table, "colnames"):  # astropy
        names = table.colnames
    elif hasattr(table, "columns") and hasattr(table, "iloc"):  # pandas
        names = table.columns
    elif getattr(getattr(table, "dtype", None), "names", None):  # numpy
        names = table.dtype.names
    else:
        raise CartaValidationFailed(
            f"The table must be a dictionary of columns, an astropy table, a pandas data frame or a numpy structured array, not {type(table).__name__}."
        )
    return [(str(name), table[name]) for name in names]


def _items_of(name: str, column: Any) -> list[Any]:
    """The values of a column as Python values, with ``None`` for a missing one."""
    mask = getattr(column, "mask", None)
    if hasattr(column, "unmasked"):  # an astropy quantity with a mask
        column = column.unmasked
    if hasattr(column, "unit") and hasattr(column, "value"):  # an astropy quantity or column
        column = column.value
    if isinstance(column, str | bytes) or not isinstance(column, Iterable):
        raise CartaValidationFailed(f"The column {name!r} is not a list of values.")
    items = column.tolist() if hasattr(column, "tolist") else list(column)
    if not isinstance(items, list):
        raise CartaValidationFailed(f"The column {name!r} is not a list of values.")
    items = [item.item() if getattr(item, "shape", None) == () else item for item in items]
    if hasattr(mask, "tolist") and len(masked := mask.tolist() if mask.shape else []) == len(items):
        items = [None if is_masked else item for item, is_masked in zip(items, masked, strict=True)]
    # The missing values of pandas
    return [None if type(item).__name__ in ("NAType", "NaTType") else item for item in items]


def _values_of(name: str, items: list[Any]) -> tuple[str, list[Any]]:
    """The type of a column and its values in the form of the frontend."""
    # NaN is a missing value. It must not make the integers beside it floats, which would round them.
    items = [None if isinstance(item, float) and not math.isfinite(item) else item for item in items]
    present = [item for item in items if item is not None]
    if present and all(isinstance(item, bool) for item in present):
        return "boolean", items
    if present and all(isinstance(item, str | bytes) for item in present):
        return "string", [item.decode(errors="replace") if isinstance(item, bytes) else item for item in items]
    if any(isinstance(item, bool) or not isinstance(item, int | float) for item in present):
        types = ", ".join(sorted({type(item).__name__ for item in present}))
        raise CartaValidationFailed(
            f"The column {name!r} must have only numbers, only text or only booleans, but it has {types}."
        )
    if present and all(isinstance(item, int) for item in present):
        return "integer", [str(item) if item is not None and abs(item) > _MAX_JSON_INTEGER else item for item in items]
    for item in present:
        if isinstance(item, int) and (abs(item) > sys.float_info.max or int(float(item)) != item):
            raise CartaValidationFailed(
                f"The column {name!r} has the integer {item} beside numbers with decimals, which would round it. Give the integers in a column of their own, or as text."
            )
    return "number", [None if item is None else float(item) for item in items]


def table_columns(table: Any, units: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The columns of *table* in the form of the frontend."""
    columns = []
    units = dict(units or {})
    for name, column in _columns_of(table):
        unit = units.pop(name, None)
        if unit is None:
            unit = getattr(column, "unit", None)
        description = getattr(column, "description", None)
        if description is None:
            description = getattr(getattr(column, "info", None), "description", None)
        kind, values = _values_of(name, _items_of(name, column))
        result: dict[str, Any] = {"name": name, "type": kind, "values": values}
        if unit is not None and str(unit):
            result["unit"] = str(unit)
        if isinstance(description, str) and description:
            result["description"] = description
        columns.append(result)
    if units:
        raise CartaValidationFailed(f"The table has no columns {sorted(units)} for these units.")
    lengths = {column["name"]: len(column["values"]) for column in columns}
    if not columns or not any(lengths.values()):
        raise CartaValidationFailed("The table has no rows.")
    if len(set(lengths.values())) > 1:
        raise CartaValidationFailed(f"The columns must have the same length, but they have {lengths}.")
    return columns


def read_values(column: Any) -> list[Any]:
    """The values of a column which the frontend gives. A large integer comes as text."""
    values = column["values"]
    if column["type"].startswith(("Int", "Uint")):
        return [None if value is None else int(value) for value in values]
    return list(values)


# The type of a column in numpy, by its type in the frontend
_DTYPES = {
    "Double": "f8",
    "Float": "f4",
    "Bool": "?",
    **{f"Int{bits}": f"i{bits // 8}" for bits in (8, 16, 32, 64)},
    **{f"Uint{bits}": f"u{bits // 8}" for bits in (8, 16, 32, 64)},
}


def to_astropy(name: str, headers: list[dict[str, Any]], columns: dict[str, list[Any]]) -> Any:
    """An astropy table of the columns of a catalog, with the units and descriptions in *headers*."""
    import numpy as np
    from astropy.table import Column, MaskedColumn, Table

    from .results import _astropy_unit

    table = Table(meta={"name": name})
    for header in headers:
        values = columns.get(header["name"])
        if values is None:
            continue
        dtype = _DTYPES.get(header["type"])
        missing = [value is None for value in values]
        unit = _astropy_unit(header["unit"]) if header["unit"] else None
        description = header["description"]
        if header["unit"] and unit is None:
            description = f"{description} [{header['unit']}]".strip()
        filled = [("" if dtype is None else 0) if value is None else value for value in values]
        options = {"unit": unit, "description": description or None}
        data = np.array(filled, dtype=dtype or str)
        if any(missing):
            table[header["name"]] = MaskedColumn(data, mask=missing, **options)
        else:
            table[header["name"]] = Column(data, **options)
    return table
