"""This module provides the widgets of the CARTA window, such as the spatial profiler or the animator.

:obj:`carta.session.Session.widgets` and :obj:`carta.session.Session.show_widget` return :obj:`carta.widgets.Widget` objects; they should not be instantiated directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .results import _read
from .util import CartaBadResponse
from .validation import IterableOf, NoneOr, Number, validate

if TYPE_CHECKING:
    from .session import Session

POINT = IterableOf(Number(min=0), min_size=2, max_size=2)
"""The validator of the position and the size of a widget."""


@dataclass(frozen=True)
class Widget:
    """An open widget.

    This describes the widget as it was when it was read. The user can move or close it at any time.

    Attributes
    ----------
    widget_id : string
        The ID of the widget.
    type : string
        The type, such as ``"spatial-profiler"``.
    title : string
        The title.
    place : string
        ``"docked"`` for a tab of the layout, ``"floating"`` for a widget above the layout, or ``"window"`` for one in its own browser window.
    session : :obj:`carta.session.Session`
        The session of the widget.
    """

    widget_id: str
    type: str
    title: str
    place: str
    session: Session = field(repr=False, compare=False)

    @classmethod
    def _from_frontend(cls, session: Session, raw: Any) -> Widget:
        try:
            return cls(raw["id"], raw["type"], raw["title"], raw["place"], session)
        except (KeyError, TypeError) as e:
            raise CartaBadResponse(f"The frontend returned a widget which cannot be read: {raw!r}.") from e

    @validate(NoneOr(POINT), NoneOr(POINT))
    def move(self, position: tuple[float, float] | None = None, size: tuple[float, float] | None = None) -> Widget:
        """Move or resize the widget above the layout. A docked widget is taken out of the layout first.

        The widget stays inside the CARTA window, and does not become smaller than its smallest size.

        Parameters
        ----------
        position : {0}
            The left and the top edge, in pixels from the top left corner of the CARTA window. By default the widget stays where it is.
        size : {1}
            The width and the height, in pixels. By default the size stays as it is.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget at its new place. Use it from then on, because its ID can have changed.

        Raises
        ------
        CartaActionFailed
            If the widget is not open any more, or cannot float, such as the image view.
        """
        bounds: dict[str, float] = {}
        if position is not None:
            bounds["x"], bounds["y"] = map(float, position)
        if size is not None:
            bounds["width"], bounds["height"] = map(float, size)
        raw = self.session.call_action("scripting.moveWidget", self.widget_id, bounds, response_expected=True)
        return self._from_frontend(self.session, raw)

    def dock(self) -> Widget:
        """Make a floating widget a tab of the largest panel which has no image.

        Returns
        -------
        :obj:`carta.widgets.Widget`
            The widget at its new place. Use it from then on, because its ID can have changed.

        Raises
        ------
        CartaActionFailed
            If the widget is not open any more, or is in a browser window of its own.
        """
        raw = self.session.call_action("scripting.dockWidget", self.widget_id, response_expected=True)
        return self._from_frontend(self.session, raw)

    def close(self) -> None:
        """Close the widget, as its close button does.

        Raises
        ------
        CartaActionFailed
            If the widget is not open any more, or if it cannot be closed, such as the image view.
        """
        self.session.call_action("scripting.closeWidget", self.widget_id)


@dataclass(frozen=True)
class Layout:
    """A layout of the widgets. :obj:`carta.session.Session.apply_layout` applies it.

    Attributes
    ----------
    name : string
        The name.
    preset : boolean
        Whether the layout is one of CARTA. Otherwise the user has saved it.
    current : boolean
        Whether this is the layout which was applied or saved last. The widgets can have been moved since.
    """

    name: str
    preset: bool
    current: bool

    @classmethod
    def _list_from_frontend(cls, raw: Any) -> list[Layout]:
        return _read(
            "layouts",
            lambda raw: [
                cls(name=item["name"], preset=item["isPreset"], current=item["name"] == raw["current"])
                for item in raw["layouts"]
            ],
            raw,
        )
