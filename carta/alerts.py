"""This module provides the alerts and notifications which the CARTA frontend shows, as Python data.

:obj:`carta.session.Session.alerts` returns them; they should not be instantiated directly.
"""

from __future__ import annotations

import datetime
import threading
import uuid
import weakref
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .util import CartaBadResponse, CartaScriptingException, CartaStoppedByUser

if TYPE_CHECKING:
    from .session import Session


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


class _AlertHiding:
    """Hides the alert dialogs of a session while this program runs.

    The frontend hides them for a minute, and this asks for another one every :obj:`RENEWAL` seconds. So they come back when the program is gone.
    """

    RENEWAL = 20

    def __init__(self, session: Session) -> None:
        # Without a reference, so that the thread does not keep the session alive.
        self._session = weakref.ref(session)
        self._name = uuid.uuid4().hex
        self._ended: threading.Event | None = None

    def set_shown(self, shown: bool) -> None:
        """Show the dialogs again, or hide them from now on."""
        session = self._session()
        if session is None:
            return
        if shown:
            self._stop_renewal()
        session.call_action("scripting.setAlertsShown", shown, self._name)
        if not shown:
            self._stop_renewal()
            self._ended = threading.Event()
            thread = threading.Thread(target=self._renew, args=(self._ended,), name="carta-alerts", daemon=True)
            thread.start()

    def end(self) -> None:
        """Show the dialogs again if this hides them. An error is ignored, because CARTA shows them soon anyway."""
        if self._ended is not None and not self._ended.is_set():
            try:
                self.set_shown(True)
            except CartaScriptingException:
                pass

    def _stop_renewal(self) -> None:
        if self._ended is not None:
            self._ended.set()

    def _renew(self, ended: threading.Event) -> None:
        while not ended.wait(self.RENEWAL):
            session = self._session()
            if session is None:
                return
            try:
                session.call_action("scripting.keepAlertsHidden", self._name)
            except CartaStoppedByUser:
                # The stop has shown the dialogs again.
                return
            except CartaScriptingException:
                # Such as a short loss of the connection
                pass
            del session
