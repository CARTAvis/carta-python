"""This module provides what changed in a session, by the user or by a script, and what scripts have added to it.

:obj:`carta.session.Session.changes`, :obj:`carta.session.Session.added` and :obj:`carta.session.Session.remove_added` return the objects in this module; they should not be instantiated directly.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .constants import RegionType
from .results import _read

SOURCES = ("user", "script", "unknown")
"""Who can have made a change. ``"unknown"`` is a change which came while a request or a job of a script was running, so that it can be of either."""

KINDS = {
    "widget": "widget",
    "region": "region",
    "contours": "contours",
    "vector overlay": "vectorOverlay",
    "catalog": "catalog",
    "color blending": "colorBlending",
    "image": "image",
}
"""What a script can add, with the name in the frontend."""


def _snake_case(name):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def _value(name, value):
    if name == "regionType":
        return RegionType(value)
    if isinstance(value, dict) and set(value) == {"x", "y"}:
        return (value["x"], value["y"])
    return value


@dataclass(frozen=True)
class Change:
    """A change of the session.

    Attributes
    ----------
    id : integer
        The number of the change. A later change has a larger one.
    time : :obj:`datetime.datetime`
        The time, in UTC.
    event : string
        What changed: ``"activeImageChanged"``, ``"animationStarted"``, ``"animationStopped"``, ``"biasContrastChanged"``, ``"catalogClosed"``, ``"catalogLoaded"``, ``"catalogSelectionChanged"``, ``"channelChanged"``, ``"colorMapChanged"``, ``"contourConfigApplied"``, ``"contoursCleared"``, ``"fileClosed"``, ``"fileLoaded"``, ``"layoutChanged"``, ``"rasterScalingMatchChanged"``, ``"regionChanged"`` (the place, size or rotation), ``"regionCreated"``, ``"regionRemoved"``, ``"regionSelected"``, ``"regionStyleChanged"`` (also the name and the text), ``"scalingChanged"``, ``"spatialMatchChanged"``, ``"spectralAxisChanged"``, ``"spectralMatchChanged"``, ``"stokesChanged"``, ``"themeChanged"``, ``"vectorOverlayApplied"``, ``"vectorOverlayCleared"`` or ``"workspaceLoaded"``. A later version of CARTA can have more.
    source : string
        Who made it: ``"user"``, ``"script"``, or ``"unknown"`` if it came while a request or a job of a script was running.
    image_id : integer or None
        The image, if the change belongs to one. The regions of images which are spatially matched belong to the spatial reference.
    region_id : integer or None
        The region, if the change belongs to one.
    catalog_id : integer or None
        The catalog, if the change belongs to one.
    details : dictionary
        The new state, such as ``{"channel": 5}`` or ``{"name": "source", "region_type": RegionType.ELLIPSE}``.
    """

    id: int
    time: datetime.datetime
    event: str
    source: str
    image_id: int | None
    region_id: int | None
    catalog_id: int | None
    details: dict[str, Any]


@dataclass(frozen=True)
class SessionChanges:
    """The changes of a session. It can be used like a list of :obj:`carta.changes.Change`.

    Attributes
    ----------
    changes : tuple of :obj:`carta.changes.Change`
        The changes, the oldest first. Only the last change of each kind is kept, such as the last place of a region which was moved several times.
    latest : integer
        The number of the latest change of the session, for the next call.
    incomplete : boolean
        Whether older changes after the given one were dropped, because there were too many. Then read the whole state again.
    """

    changes: tuple[Change, ...]
    latest: int
    incomplete: bool

    def __iter__(self) -> Iterator[Change]:
        """Iterate over the changes."""
        return iter(self.changes)

    def __len__(self) -> int:
        """The number of changes."""
        return len(self.changes)

    def __getitem__(self, index):
        """Return the change at an index."""
        return self.changes[index]

    @classmethod
    def _from_frontend(cls, raw: Any) -> SessionChanges:
        return _read(
            "list of changes",
            lambda raw: cls(
                changes=tuple(
                    Change(
                        id=change["id"],
                        time=datetime.datetime.fromtimestamp(change["time"], datetime.timezone.utc),
                        event=change["event"],
                        source=change["source"],
                        image_id=change.get("fileId"),
                        region_id=change.get("regionId"),
                        catalog_id=change.get("catalogId"),
                        details={_snake_case(name): _value(name, value) for name, value in change["details"].items()},
                    )
                    for change in raw["changes"]
                ),
                latest=raw["latest"],
                incomplete=raw["isIncomplete"],
            ),
            raw,
        )


@dataclass(frozen=True)
class AddedObject:
    """Something which a script has added to the session.

    Attributes
    ----------
    kind : string
        ``"widget"``, ``"region"`` (also an annotation), ``"contours"``, ``"vector overlay"``, ``"catalog"``, ``"color blending"`` or ``"image"``.
    id : integer or string
        The ID of the region, the catalog, the color blending, the widget or the image. For contours and a vector overlay, the ID of their image.
    name : string
        The name, such as the file name.
    image_id : integer or None
        The image which has the region.
    kept_because : string or None
        Why :obj:`carta.session.Session.remove_added` leaves it, or ``None`` if it can be removed.
    """

    kind: str
    id: int | str
    name: str
    image_id: int | None
    kept_because: str | None


def _added_objects(raw: Any) -> list[AddedObject]:
    kinds = {theirs: ours for ours, theirs in KINDS.items()}
    return _read(
        "list of added objects",
        lambda raw: [
            AddedObject(kinds[item["kind"]], item["id"], item["name"], item.get("fileId"), item["keptBecause"])
            for item in raw
        ],
        raw,
    )


@dataclass(frozen=True)
class RemovedObjects:
    """The result of :obj:`carta.session.Session.remove_added`.

    Attributes
    ----------
    removed : list of :obj:`carta.changes.AddedObject`
        What was removed.
    kept : list of :obj:`carta.changes.AddedObject`
        What is still there, with the reason in ``kept_because``.
    """

    removed: list[AddedObject]
    kept: list[AddedObject]
