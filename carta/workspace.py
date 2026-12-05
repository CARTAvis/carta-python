"""This module provides the information about workspaces which the CARTA frontend returns, as Python data.

The methods of :obj:`carta.session.Session` which save, list and open workspaces return these classes; they should not be instantiated directly.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any

from .util import CartaBadResponse


def _read(kind: str, read: Any, value: Any) -> Any:
    """Read a value of the frontend, and raise :obj:`carta.util.CartaBadResponse` if it does not have the expected form."""
    try:
        return read(value)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError) as e:
        raise CartaBadResponse(f"The frontend returned a {kind} which cannot be read: {value!r}.") from e


@dataclass(frozen=True)
class WorkspaceInfo:
    """A stored workspace.

    Attributes
    ----------
    name : string
        The name of the workspace.
    saved : :obj:`datetime.datetime`
        When the workspace was saved, in UTC.
    """

    name: str
    saved: datetime.datetime

    @classmethod
    def _from_frontend(cls, item: Any) -> WorkspaceInfo:
        return _read(
            "workspace",
            lambda item: cls(
                name=str(item["name"]),
                saved=datetime.datetime.fromtimestamp(item["date"], tz=datetime.timezone.utc),
            ),
            item,
        )


@dataclass(frozen=True)
class WorkspaceIssue:
    """An item which a workspace leaves out, or which was not restored as it was saved.

    Attributes
    ----------
    kind : string
        The kind of the item, such as ``"image"``, ``"catalog"`` or ``"layout"``.
    subject : string
        The item, such as a file name.
    message : string
        What happened to the item, as a sentence which names it.
    hint : string or None
        What to do before saving, so that the item is saved. Only a save gives it.
    outcome : string or None
        What opening the workspace did with the item: ``"skipped"`` or ``"failed"``. It is ``None`` for a save.
    reason : string or None
        Why, if the frontend knows it.
    """

    kind: str
    subject: str
    message: str
    hint: str | None
    outcome: str | None
    reason: str | None

    @classmethod
    def _from_frontend(cls, issue: Any) -> WorkspaceIssue:
        return _read(
            "workspace issue",
            lambda issue: cls(
                kind=issue["kind"],
                subject=issue["subject"],
                message=issue["message"],
                hint=issue.get("hint"),
                outcome=issue.get("outcome"),
                reason=issue.get("reason"),
            ),
            issue,
        )

    def __str__(self) -> str:
        """The message, which names the item."""
        return self.message


def _issues(issues: Any) -> list[WorkspaceIssue]:
    """Read a list of issues of the frontend."""
    if not isinstance(issues, list):
        raise CartaBadResponse(f"The frontend returned workspace issues which cannot be read: {issues!r}.")
    return [WorkspaceIssue._from_frontend(issue) for issue in issues]


@dataclass(frozen=True)
class WorkspaceLoadResult:
    """What opening a workspace reports.

    Attributes
    ----------
    name : string
        The name of the workspace.
    issues : list of :obj:`carta.workspace.WorkspaceIssue`
        The items which were not restored as they were saved, for example an image whose file is missing. They are skipped; the rest of the workspace is opened.
    newer_version : integer or None
        The version of the workspace, if a newer version of CARTA saved it. Items which this version does not know are left out.
    """

    name: str
    issues: list[WorkspaceIssue]
    newer_version: int | None

    @classmethod
    def _from_frontend(cls, result: Any) -> WorkspaceLoadResult:
        return _read(
            "workspace load result",
            lambda result: cls(
                name=result["name"], issues=_issues(result["issues"]), newer_version=result.get("newerVersion")
            ),
            result,
        )
