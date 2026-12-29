"""This module provides the preferences of CARTA, as the Preferences dialog shows them. The classes in this module should not be instantiated directly. When a session object is created, a preferences object is automatically created as a property."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .results import _read
from .validation import Any as AnyValue
from .validation import Boolean, IterableOf, String, validate

if TYPE_CHECKING:
    from .session import Session


@dataclass(frozen=True)
class Preference:
    """A preference at one moment.

    Attributes
    ----------
    name : string
        The name.
    value : object
        The value which CARTA uses now.
    session_only : boolean
        Whether the value is for this session only, set by a script or by a workspace, and hides the value which is stored for the user.
    allows_session_only : boolean
        Whether a script can set the preference for this session only.
    protected : boolean
        Whether only the user can change the preference, because it is a permission or a consent.
    """

    name: str
    value: Any
    session_only: bool
    allows_session_only: bool
    protected: bool


class Preferences:
    """The preferences of the user who runs CARTA.

    .. warning::

        :obj:`carta.preferences.Preferences.set` and :obj:`carta.preferences.Preferences.reset` change what is stored for the user. The change stays after the session, and applies to every later session of the user, also in their own browser if they are logged in to the same CARTA. Use ``session_only=True`` for a script which should not leave anything behind. Most preferences for new images, contours, regions and the overlay allow it. The theme, the layout and the performance preferences do not.

    A few preferences are a permission or a consent of the user, such as the one for code snippets. A script can read them but not set them. This prevents a mistake; it does not protect against a script which wants to do harm, because a script can already do what the user can do in the window.

    A preference mostly sets how CARTA starts, or what it does with the next image or region. Use the methods of the session, the image or the region to change what is open now.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def __repr__(self):
        """A representation with the session ID."""
        return f"Preferences(session_id={self.session.session_id})"

    def _read(self, *args) -> dict[str, Preference]:
        raw = self.session.call_action("scripting.getPreferences", *args, response_expected=True)
        return _read(
            "preferences",
            lambda raw: {
                name: Preference(
                    name=name,
                    value=item["value"],
                    session_only=item["isSessionOnly"],
                    allows_session_only=item["scope"] == "session",
                    protected=item["scope"] == "none",
                )
                for name, item in raw.items()
            },
            raw,
        )

    @validate()
    def all(self) -> dict[str, Preference]:
        """Return every preference which a script can read.

        Returns
        -------
        dictionary from string to :obj:`carta.preferences.Preference`
            The preferences by name. The names are those which CARTA stores, such as ``"regionLineWidth"``.
        """
        return self._read()

    @validate(String())
    def get(self, name: str) -> Any:
        """Return the value of a preference which CARTA uses now.

        Parameters
        ----------
        name : {0}
            The name, such as ``"regionLineWidth"``. :obj:`carta.preferences.Preferences.all` has every name.

        Returns
        -------
        object
            The value.

        Raises
        ------
        CartaValidationFailed
            If there is no such preference.
        """
        return self._read([name])[name].value

    @validate(String(), AnyValue(), Boolean())
    def set(self, name: str, value: Any, *, session_only: bool = False) -> None:
        """Set a preference: for the user, also after this session, or for this session only.

        Parameters
        ----------
        name : {0}
            The name, such as ``"regionLineWidth"``.
        value : {1}
            The value. The error for a wrong value says what is allowed.
        session_only : {2}
            Whether to use the value in this session only, and to leave what is stored for the user. It ends when the last image is closed or replaced, or when a workspace is opened, so set it after opening the image if it is not for that image. The default is ``False``.

        Raises
        ------
        CartaValidationFailed
            If there is no such preference, if it does not allow the value, or if it cannot be set for one session only.
        CartaActionFailed
            If the preference is a permission or a consent, such as the one for code snippets, which only the user can change, or if the value cannot be stored.
        """
        self.session.call_action("scripting.setPreference", name, value, {"isSessionOnly": bool(session_only)})

    @validate(IterableOf(String()), Boolean())
    def reset(self, names: list[str], *, session_only: bool = False) -> None:
        """Set preferences back to the defaults of CARTA, or back to what is stored for the user.

        Parameters
        ----------
        names : {0}
            The names.
        session_only : {1}
            Whether to remove only the values which were set for this session, so that CARTA uses those stored for the user again. By default the stored values are deleted, and CARTA uses its defaults.

        Raises
        ------
        CartaValidationFailed
            If there is no such preference.
        CartaActionFailed
            If only the user can change one of the preferences, or if the storage fails.
        """
        self.session.call_action("scripting.resetPreferences", list(names), {"isSessionOnly": bool(session_only)})
