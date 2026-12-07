"""This module provides the alerts and notifications which the CARTA frontend shows, as Python data.

:obj:`carta.session.Session.alerts` returns them; they should not be instantiated directly.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any

from .util import CartaBadResponse


@dataclass(frozen=True)
class Alert:
    """An alert dialog or a notification (a "toast") of the frontend.

    Attributes
    ----------
    alert_id : integer
        The ID of the alert. Later alerts have larger IDs.
    time : :obj:`datetime.datetime`
        When the alert was shown or recorded, in UTC.
    kind : string
        ``"alert"`` for a dialog, or ``"toast"`` for a notification which disappears by itself.
    level : string
        ``"info"``, ``"success"``, ``"warning"`` or ``"error"``. An alert which only tells something, such as a file which cannot be opened, is an ``"error"``; an alert which asks a question is a ``"warning"``.
    text : string
        The text of the alert.
    shown : boolean
        Whether the alert was shown in the browser. Alerts are not shown while :obj:`carta.session.Session.set_alerts_shown` has turned them off.
    """

    alert_id: int
    time: datetime.datetime
    kind: str
    level: str
    text: str
    shown: bool

    @classmethod
    def _from_frontend(cls, notice: Any) -> Alert:
        try:
            return cls(
                alert_id=notice["id"],
                time=datetime.datetime.fromtimestamp(notice["time"] / 1000, tz=datetime.timezone.utc),
                kind=notice["kind"],
                level=notice["level"],
                text=notice["text"],
                shown=bool(notice["isShown"]),
            )
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as e:
            raise CartaBadResponse(f"The frontend returned an alert which cannot be read: {notice!r}.") from e
