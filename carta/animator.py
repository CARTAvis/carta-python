"""This module provides the animator, which plays the channels, the polarizations or another axis of an image, or the open images. The class in this module should not be instantiated directly. When a session object is created, an animator object is automatically created as a property."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, overload

from .constants import Polarization
from .jobs import ScriptingJob, _scripting_job_id, finish
from .results import _polarization, _read
from .validation import Boolean, IterableOf, NoneOr, Number, OneOf, String, validate

if TYPE_CHECKING:
    from .session import Session

MODES = {"channel": "channel", "polarization": "stokes", "image": "image", "time series": "timeSeries"}
"""What an animation can change besides the axes with a slider, with the name in the frontend."""

PLAY_MODES = ("forward", "backward", "bouncing", "blink")
"""The orders in which an animation can show its range. ``"bouncing"`` goes forward and back, and ``"blink"`` shows only the first and the last position."""

FRAME_RATE_RANGE = (1, 15)
"""The range of the frame rate, in frames per second. CARTA checks it; ``scripts/check_frontend_values.py`` compares this copy."""

STEP_RANGE = (1, 50)
"""The range of the step. CARTA checks it; ``scripts/check_frontend_values.py`` compares this copy."""


@dataclass(frozen=True)
class AnimatorState:
    """The animator at one moment.

    Attributes
    ----------
    playing : boolean
        Whether an animation is playing.
    mode : string or None
        What an animation changes: ``"channel"``, ``"polarization"``, ``"image"``, ``"time series"`` or the name of an axis with a slider, such as ``"energy"``. ``"time series"`` changes the image of a time series, or the time of an active image with a time axis which is not in the series. It is ``None`` if the open images have nothing to animate.
    play_mode : string
        The order: ``"forward"``, ``"backward"``, ``"bouncing"`` or ``"blink"``.
    step : integer
        The step.
    frame_rate : integer
        The frames per second.
    image_id : integer or None
        The ID of the active image.
    channels : tuple of two integers or None
        The first and the last channel which the mode ``"channel"`` plays.
    channel : integer or None
        The channel which is shown now.
    polarization : :obj:`carta.constants.Polarization` or None
        The polarization which is shown now, or ``None`` if the image has none.
    axis_indices : dict
        The index which is shown now on each axis with a slider, such as ``{"energy": 3}``, by the name of the axis.
    """

    playing: bool
    mode: str | None
    play_mode: str
    step: int
    frame_rate: int
    image_id: int | None
    channels: tuple[int, int] | None
    channel: int | None
    polarization: Polarization | None
    axis_indices: dict[str, int] = field(default_factory=dict, hash=False)

    @classmethod
    def _from_frontend(cls, state: Any) -> AnimatorState:
        modes = {theirs: ours for ours, theirs in MODES.items()}
        return _read(
            "animator state",
            lambda state: cls(
                playing=state["isPlaying"],
                mode=state["axis"] if state["mode"] == "axis" else modes[state["mode"]] if state["mode"] else None,
                play_mode=state["playMode"],
                step=state["step"],
                frame_rate=state["frameRate"],
                image_id=state["fileId"],
                channels=None if state["channels"] is None else tuple(state["channels"]),
                channel=state["channel"],
                polarization=_polarization(state["stokes"]),
                axis_indices=dict(state.get("axisIndices") or {}),
            ),
            state,
        )


class Animator:
    """The animator of a session, as the Animator widget shows it.

    An animation of the mode ``"channel"`` or ``"polarization"`` moves the active image and the images which are spectrally matched to it. One of another axis moves only the active image.

    While an animation plays:

    - Statistics, profiles, histograms, fits, regions, the colormap, the zoom, PV previews and saving an image file work. Without a channel, an analysis uses the channel which is shown at that moment.
    - Contours, vector overlays, moment and PV images are refused with the reason ``"animation_running"``, and saving a workspace with ``"save_blocked"``.
    - :obj:`carta.session.Session.export_png` and :obj:`carta.session.Session.screenshot` wait for a view which never stops changing, for :obj:`carta.session.Session.DRAW_TIMEOUT` seconds, and then warn that the image may be incomplete.
    - Setting the channel or the polarization of the image has no lasting effect, and opening an image stops the animation.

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
        return f"Animator(session_id={self.session.session_id})"

    @property
    def state(self) -> AnimatorState:
        """Whether an animation is playing, what is shown now, and the settings.

        Returns
        -------
        :obj:`carta.animator.AnimatorState`
            The state.
        """
        return AnimatorState._from_frontend(self.session.call_action("scripting.getAnimation", response_expected=True))

    @property
    def playing(self) -> bool:
        """Whether an animation is playing.

        Returns
        -------
        boolean
            Whether an animation is playing, also one which the user started.
        """
        return self.state.playing

    @overload
    def play(
        self,
        mode: str | None = None,
        *,
        channels: Sequence[int] | None = None,
        step: int | None = None,
        frame_rate: int | None = None,
        play_mode: str | None = None,
        wait: Literal[True] = True,
        timeout: float | None = None,
    ) -> AnimatorState: ...

    @overload
    def play(
        self,
        mode: str | None = None,
        *,
        channels: Sequence[int] | None = None,
        step: int | None = None,
        frame_rate: int | None = None,
        play_mode: str | None = None,
        wait: Literal[False],
        timeout: float | None = None,
    ) -> ScriptingJob: ...

    @overload
    def play(
        self,
        mode: str | None = None,
        *,
        channels: Sequence[int] | None = None,
        step: int | None = None,
        frame_rate: int | None = None,
        play_mode: str | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> AnimatorState | ScriptingJob: ...

    @validate(
        NoneOr(String()),
        NoneOr(IterableOf(Number(0, step=1, enforced=False), min_size=2, max_size=2)),
        NoneOr(Number(*STEP_RANGE, step=1, enforced=False)),
        NoneOr(Number(*FRAME_RATE_RANGE, step=1, enforced=False)),
        NoneOr(OneOf(*PLAY_MODES)),
        Boolean(),
        NoneOr(Number.POSITIVE),
    )
    def play(
        self,
        mode: str | None = None,
        *,
        channels: Sequence[int] | None = None,
        step: int | None = None,
        frame_rate: int | None = None,
        play_mode: str | None = None,
        wait: bool = True,
        timeout: float | None = None,
    ) -> AnimatorState | ScriptingJob:
        """Play the range once, from its start, and stop at its end.

        A setting which is not given keeps the value of the Animator widget, and the widget shows the settings which are given. Afterwards the image stays at the last channel, so that an export shows it. With the play mode ``"bouncing"``, the end is the first position again.

        Parameters
        ----------
        mode : {0}
            What changes: ``"channel"`` or ``"polarization"`` of the active image, another axis of it by its name, such as ``"energy"`` or ``"time"``, the active ``"image"`` itself, or ``"time series"``. The polarizations include the computed ones, as in the GUI. Another axis must be one with a slider: see :obj:`carta.image.Image.set_axis_index`. The names are those of :obj:`carta.image.Image.axes`. For an image which belongs to a time series, use ``"time series"`` rather than ``"time"``, because all images of the series are played.
        channels : {1}
            The first and the last channel. For the mode ``"channel"`` only.
        step : {2}
            The step.
        frame_rate : {3}
            The frames per second. A large image can play more slowly.
        play_mode : {4}
            The order.
        wait : {5}
            Whether to wait until the end. The default is ``True``.
        timeout : {6}
            The longest time to wait, in seconds, if *wait* is ``True``. By default there is no limit. The animation goes on afterwards.

        Returns
        -------
        :obj:`carta.animator.AnimatorState` or :obj:`carta.jobs.ScriptingJob`
            The animator at the end if *wait* is ``True``, otherwise the job. Cancelling the job stops the animation.

        Raises
        ------
        CartaValidationFailed
            If a setting is not valid, or if the image has nothing to play in this mode, such as the channels of a 2D image.
        CartaActionFailed
            If no image is open, if an animation is already playing, or if the channel map is shown.
        CartaJobCancelled
            If the animation was stopped before its end: by the user, by another script, or by CARTA, which stops every animation after the minutes of the preference ``stopAnimationPlaybackMinutes`` (5 by default).
        CartaJobTimeout
            If the animation still plays after *timeout* seconds.
        """
        return finish(self._start(False, mode, channels, step, frame_rate, play_mode), wait, timeout)

    @validate(
        NoneOr(String()),
        NoneOr(IterableOf(Number(0, step=1, enforced=False), min_size=2, max_size=2)),
        NoneOr(Number(*STEP_RANGE, step=1, enforced=False)),
        NoneOr(Number(*FRAME_RATE_RANGE, step=1, enforced=False)),
        NoneOr(OneOf(*PLAY_MODES)),
    )
    def start(
        self,
        mode: str | None = None,
        *,
        channels: Sequence[int] | None = None,
        step: int | None = None,
        frame_rate: int | None = None,
        play_mode: str | None = None,
    ) -> ScriptingJob:
        """Start an animation which plays again and again, for example for an audience, and return at once.

        It goes on until :obj:`carta.animator.Animator.stop` or the user stops it, or until the minutes of the preference ``stopAnimationPlaybackMinutes`` are over (5 by default). It also goes on after the script has ended.

        Parameters
        ----------
        mode : {0}
            What changes, as for :obj:`carta.animator.Animator.play`.
        channels : {1}
            The first and the last channel. For the mode ``"channel"`` only.
        step : {2}
            The step.
        frame_rate : {3}
            The frames per second.
        play_mode : {4}
            The order.

        Returns
        -------
        :obj:`carta.jobs.ScriptingJob`
            The job, whose :obj:`carta.jobs.Job.wait` returns when something has stopped the animation.

        Raises
        ------
        CartaValidationFailed
            As for :obj:`carta.animator.Animator.play`.
        CartaActionFailed
            As for :obj:`carta.animator.Animator.play`.
        """
        return self._start(True, mode, channels, step, frame_rate, play_mode)

    def _start(self, loop, mode, channels, step, frame_rate, play_mode):
        settings: dict[str, Any] = {"loop": loop}
        if mode is not None:
            settings.update({"mode": MODES[mode]} if mode in MODES else {"mode": "axis", "axis": mode})
        if channels is not None:
            settings["channels"] = [int(channel) for channel in channels]
        if step is not None:
            settings["step"] = int(step)
        if frame_rate is not None:
            settings["frameRate"] = int(frame_rate)
        if play_mode is not None:
            settings["playMode"] = play_mode
        state = self.session.call_action("scripting.startAnimation", settings, response_expected=True)
        return ScriptingJob(
            self.session,
            _scripting_job_id(state),
            "animation",
            convert_result=AnimatorState._from_frontend,
            delete_when_done=True,
        )

    def stop(self) -> AnimatorState:
        """Stop the animation, also one which the user started. Nothing happens if none is playing.

        The image stays at the channel or the polarization which is shown, so an export afterwards shows it.

        Returns
        -------
        :obj:`carta.animator.AnimatorState`
            The animator after the stop.
        """
        return AnimatorState._from_frontend(self.session.call_action("scripting.stopAnimation", response_expected=True))
