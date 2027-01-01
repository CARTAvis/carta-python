"""This module provides one model for work which runs in the frontend and can take a long time, such as making moment images, computing the statistics of a large cube or saving a file.

A method which starts such work returns a :obj:`carta.jobs.Job`, or waits for it and returns its result. The job is created by the method; it should not be instantiated directly in scripts.

CARTA keeps the result of a job until the page is closed or loaded again, but at most those of the latest 1000 jobs which nobody has read, and of the latest 100 which were read. After that, a request for the job raises :obj:`carta.util.CartaActionFailed` with the ``reason`` ``"job_expired"``. A job object which has seen the end of its job keeps the result itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import time

from ._refusals import python_parameter
from .constants import JobStatus
from .util import (
    CartaBadResponse,
    CartaConnectionError,
    CartaJobCancelled,
    CartaJobFailed,
    CartaJobTimeout,
    CartaRequestFailed,
    CartaScriptingException,
    CartaTimeout,
    CartaValidationFailed,
    logger,
)
from .validation import validate, Callable as CallableValue, Number, NoneOr

if TYPE_CHECKING:
    from .session import Session


_NOT_CONVERTED = object()


class Job:
    """Work which runs in the frontend, such as making moment images.

    A script can read the status and progress of the job, wait for it, or cancel it. Each request to the frontend is short, so waiting for a long job does not keep one HTTP request open.

    Jobs are created by the methods which start them. Each kind of work supplies how its state is read and how it is cancelled, so that every kind of job behaves in the same way.

    Parameters
    ----------
    job_id : integer
        The ID of the job in the frontend.
    fetch_state : callable
        A function without parameters which returns the current state of the job as a dictionary with the keys ``"status"`` (a :obj:`carta.constants.JobStatus` value), ``"progress"`` (a number from 0 to 1), ``"error"`` (a string or ``None``) and ``"result"`` (the raw result once the job is done).
    cancel : callable
        A function without parameters which asks the frontend to cancel the job. It is not called once the job is known to have ended, but the job can end between the last status request and the call, so it should accept a job which has just ended.
    convert_result : callable, optional
        A function which converts the raw result into the value returned by :obj:`carta.jobs.Job.wait`, for example into image objects. By default the raw result is returned.
    kind : string, optional
        A short description of the work, such as ``"moment images"``, used in messages.

    Attributes
    ----------
    job_id : integer
        The ID of the job in the frontend.
    kind : string
        A short description of the work.
    """

    POLL_START = 0.2
    """The first interval between two status requests while waiting, in seconds."""
    POLL_MAX = 2.0
    """The longest interval between two status requests while waiting, in seconds."""
    MAX_GAP = 20.0
    """How long a wait goes on without an answer, for example while the connection of the browser is lost, in seconds."""

    def __init__(
        self,
        job_id: int,
        fetch_state: Callable[[], dict[str, Any]],
        cancel: Callable[[], object],
        convert_result: Callable[[Any], Any] | None = None,
        kind: str = "job",
    ) -> None:
        self.job_id = job_id
        self.kind = kind
        self._fetch_state = fetch_state
        self._cancel = cancel
        self._convert_result = convert_result
        # The state is kept once the job has ended, because it cannot change any more.
        self._final_state = None
        self._gap_start: float | None = None
        self._converted = _NOT_CONVERTED
        self._completion_reported = False
        self._notes_logged = False
        self._name = f"job {job_id}" if kind == "job" else f"{kind} job {job_id}"

    def __repr__(self):
        """A representation which shows the kind and the ID of the job."""
        return f"Job(kind={self.kind!r}, job_id={self.job_id!r})"

    def state(self) -> dict[str, Any]:
        """The current state of the job, as reported by the frontend.

        Once the job has ended, its last state is kept, and the frontend is not asked again.

        Returns
        -------
        dict
            A new dictionary with the keys ``"status"``, ``"progress"``, ``"error"`` and ``"result"``. Keys which the frontend did not send are ``None``. The result in it is the raw result, which is shared with later calls, so it should not be changed.

        Raises
        ------
        CartaBadResponse
            If the state does not have a known status.
        """
        if self._final_state is not None:
            return dict(self._final_state)
        raw = self._fetch_state()
        try:
            state = dict(raw)
            state["status"] = JobStatus(state["status"])
        except (KeyError, TypeError, ValueError) as e:
            raise CartaBadResponse(f"The {self._name} has an unknown status: {raw!r}.") from e
        state["error"] = state.get("error") or None
        state.setdefault("progress", None)
        state.setdefault("result", None)
        if state["status"] != JobStatus.RUNNING:
            if state["status"] == JobStatus.DONE:
                state["progress"] = 1
            self._final_state = state
        return dict(state)

    def _state_or_gap(self) -> dict[str, Any]:
        """The state for a wait, which goes on for a short time without an answer, because the job does too.

        An error after that time, or of another kind, has the job as ``job``, so that the script can wait again.
        """
        try:
            state = self.state()
        except (CartaConnectionError, CartaTimeout, CartaRequestFailed) as e:
            # A session is unknown while its connection is lost.
            is_short = not isinstance(e, CartaRequestFailed) or e.status_code in (404, 502, 503, 504)
            now = time.monotonic()
            if self._gap_start is None:
                self._gap_start = now
            if is_short and now - self._gap_start < self.MAX_GAP:
                logger.debug(f"No answer about the {self._name}: {e}")
                return {"status": JobStatus.RUNNING, "progress": None}
            self._gap_start = None
            e.job = self  # type: ignore[union-attr]
            raise
        self._gap_start = None
        return state

    @property
    def status(self) -> JobStatus:
        """The status of the job.

        Returns
        -------
        :obj:`carta.constants.JobStatus`
            The status.
        """
        return self.state()["status"]

    @property
    def progress(self) -> float:
        """The progress of the job, from 0 to 1.

        This is 0 if the frontend has not reported any progress yet, and 1 once the job is done.

        Returns
        -------
        float
            The progress.
        """
        return self.state().get("progress") or 0

    @property
    def error(self) -> str | None:
        """The reason why the job failed.

        Returns
        -------
        string or None
            The reason given by the frontend, or ``None`` if the job did not fail or no reason was given.
        """
        return self.state()["error"]

    @property
    def notes(self) -> list[str]:
        """What the frontend and the backend say about the work although it could be done, such as a moment image that could not be made.

        :obj:`carta.jobs.Job.wait` also logs them as warnings.

        Returns
        -------
        list of strings
            The notes.
        """
        return list(self.state().get("notes") or ())

    @property
    def finished(self) -> bool:
        """Whether the job has ended, successfully or not.

        Returns
        -------
        boolean
            Whether the job is no longer running. This is also ``True`` for a job which failed or was cancelled; check :obj:`carta.jobs.Job.status`, or call :obj:`carta.jobs.Job.result`, which raises for those.
        """
        return self.status != JobStatus.RUNNING

    def cancel(self) -> None:
        """Ask the frontend to cancel the job.

        Nothing happens if the job is already known to have ended. :obj:`carta.jobs.Job.wait` raises :obj:`carta.util.CartaJobCancelled` for a cancelled job.
        """
        if self._final_state is None:
            self._cancel()

    @validate(NoneOr(Number.POSITIVE), NoneOr(Number.POSITIVE), NoneOr(CallableValue()))
    def wait(
        self,
        timeout: float | None = None,
        poll_interval: float | None = None,
        on_progress: Callable[[float], object] | None = None,
    ) -> Any:
        """Wait until the job ends, and return its result.

        The status is read with short requests: first every 0.2 seconds, then less often, up to every 2 seconds, unless *poll_interval* is given. The result is converted once; later calls return the same value. If the conversion raises, the error is raised and the next call tries again.

        If the wait is interrupted, for example with Ctrl-C, the job keeps running in the frontend.

        Parameters
        ----------
        timeout : {0}
            The longest time to wait, in seconds. By default there is no limit.
        poll_interval : {1}
            A fixed interval between two status requests, in seconds.
        on_progress : {2}
            A function which is called with the progress, a number from 0 to 1, whenever the frontend reports a new value during this call, for example ``print``. It is called with 1 once the job is done and its result is converted. After that has returned, a later call for the same job does not call it again.

        Returns
        -------
        object
            The result of the job. Its form depends on the kind of job.

        Raises
        ------
        CartaJobTimeout
            If the job is still running after *timeout* seconds. The exception has the job as ``job``. The job is not cancelled; call :obj:`carta.jobs.Job.wait` again, or :obj:`carta.jobs.Job.cancel`.
        CartaTimeout, CartaConnectionError or CartaRequestFailed
            If CARTA gives no answer about the job for 20 seconds, for example because the page was closed. A shorter loss of the connection does not end the wait. The exception has the job as ``job``, so that you can wait again. *timeout* is checked between requests, so a wait can take up to one request timeout longer than *timeout*.
        CartaJobCancelled
            If the job was cancelled.
        CartaJobFailed
            If the job failed. The exception has the frontend's reason as ``frontend_message``.
        CartaValidationFailed
            If the job failed because CARTA refused one of the parameters, such as an object name which SIMBAD does not know. The exception has the job as ``job``.
        CartaBadResponse
            If the frontend reports a state which cannot be read.
        """
        end = None if timeout is None else time.monotonic() + timeout
        interval = poll_interval or self.POLL_START
        last_progress = None
        state = self._state_or_gap()
        while state["status"] == JobStatus.RUNNING:
            progress = state.get("progress")
            if on_progress is not None and progress is not None and progress != last_progress:
                on_progress(progress)
                last_progress = progress
            delay = interval
            if end is not None:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise CartaJobTimeout(
                        f"The {self._name} is still running after {timeout} seconds. "
                        "It was not cancelled: call wait() again on the job, which is the job attribute of this exception, "
                        "to keep waiting, or cancel() to stop it.",
                        job=self,
                    )
                delay = min(interval, remaining)
            time.sleep(delay)
            if poll_interval is None:
                interval = min(interval * 2, self.POLL_MAX)
            state = self._state_or_gap()
        if state["status"] == JobStatus.CANCELLED:
            raise CartaJobCancelled(
                f"The {self._name} was cancelled.",
                job=self,
                frontend_message=state["error"],
                code=state.get("code"),
                reason=state.get("reason"),
            )
        if state["status"] == JobStatus.FAILED:
            reason = state["error"]
            if state.get("parameter"):
                name = python_parameter(state["parameter"])
                raise CartaValidationFailed(
                    f"The {self._name} failed, because CARTA refused the parameter {name}: {reason or 'no reason was given'}.",
                    parameter=name,
                    reason=state.get("reason"),
                    frontend_message=reason,
                    job=self,
                )
            raise CartaJobFailed(
                f"The {self._name} failed: {reason or 'no reason was given'}.",
                job=self,
                frontend_message=reason,
                code=state.get("code"),
                reason=state.get("reason"),
            )
        if not self._notes_logged:
            for note in state.get("notes") or ():
                logger.warning(f"The {self._name}: {note}")
            self._notes_logged = True
        if self._converted is _NOT_CONVERTED:
            # A conversion which raises is not kept, so the next call tries again.
            result = state.get("result")
            self._converted = result if self._convert_result is None else self._convert_result(result)
        if on_progress is not None and not self._completion_reported:
            if last_progress != 1:
                on_progress(1)
            # Set after the call, so that a later call reports completion again if on_progress raised.
            self._completion_reported = True
        return self._converted

    @validate(NoneOr(Number.POSITIVE))
    def result(self, timeout: float | None = None) -> Any:
        """Wait until the job ends, and return its result.

        This is the same as :obj:`carta.jobs.Job.wait` with only a timeout.

        Parameters
        ----------
        timeout : {0}
            The longest time to wait, in seconds. By default there is no limit.

        Returns
        -------
        object
            The result of the job.
        """
        return self.wait(timeout=timeout)


class ScriptingJob(Job):
    """A job in the scripting store of the frontend, such as making moment images or computing statistics.

    This class should not be instantiated directly. The methods which start such work return it when they are called with ``wait=False``. It is a :obj:`carta.jobs.Job`, whose state is read with ``scripting.getJob`` and which is cancelled with ``scripting.cancelJob``.

    Parameters
    ----------
    session : :obj:`carta.session.Session`
        The session of the job.
    job_id : integer
        The ID of the job in the frontend.
    kind : string
        A short description of the work, used in messages.
    convert_result : callable, optional
        A function which converts the raw result into the value returned by :obj:`carta.jobs.Job.wait`.
    delete_when_done : boolean, optional
        Whether to remove the job from the frontend once it has ended: after its result is read and converted, or when it is seen to have failed or been cancelled. A failed removal is only logged. The state of the job is kept in Python, so :obj:`carta.jobs.Job.status`, :obj:`carta.jobs.Job.error` and :obj:`carta.jobs.Job.wait` still work. The default is ``False``.

    Attributes
    ----------
    session : :obj:`carta.session.Session`
        The session of the job.
    """

    def __init__(
        self,
        session: Session,
        job_id: int,
        kind: str,
        convert_result: Callable[[Any], Any] | None = None,
        delete_when_done: bool = False,
    ) -> None:
        self.session = session
        self._delete_when_done = delete_when_done
        self._removed = False
        super().__init__(
            job_id, self._fetch_state, self._cancel_job, convert_result=self._converter(convert_result), kind=kind
        )

    def _fetch_state(self) -> dict[str, Any]:
        return self.session.call_action("scripting.getJob", self.job_id, response_expected=True)

    def _cancel_job(self) -> None:
        self.session.call_action("scripting.cancelJob", self.job_id)

    def state(self) -> dict[str, Any]:
        """The current state of the job, as reported by the frontend.

        This is :obj:`carta.jobs.Job.state`. If the job was started with *delete_when_done* and is seen to have failed or been cancelled, it is also removed from the frontend.

        Returns
        -------
        dict
            A new dictionary with the keys ``"status"``, ``"progress"``, ``"error"`` and ``"result"``. Keys which the frontend did not send are ``None``. The result in it is the raw result, which is shared with later calls, so it should not be changed.

        Raises
        ------
        CartaBadResponse
            If the state does not have a known status.
        """
        state = super().state()
        # A failed or cancelled job is removed when its state is first seen, not in cancel(), because the frontend
        # refuses to delete a job which is still running, and a cancelled job can run for a moment.
        if state["status"] in (JobStatus.FAILED, JobStatus.CANCELLED):
            self._remove()
        return state

    def _remove(self) -> None:
        """Remove the job from the frontend once, if it should be removed when it has ended."""
        if not self._delete_when_done or self._removed:
            return
        self._removed = True
        try:
            self.session.call_action("scripting.deleteJob", self.job_id)
        except CartaScriptingException as e:
            # The state is kept in Python, so a failed cleanup does not change the outcome of the job.
            logger.warning(f"Could not remove {self._name} from the frontend: {e}")

    def _converter(self, convert_result: Callable[[Any], Any] | None) -> Callable[[Any], Any]:
        def convert(result: Any) -> Any:
            value = result if convert_result is None else convert_result(result)
            # The job is removed only after a successful conversion, because a conversion which raises is tried again.
            self._remove()
            return value

        return convert


def _scripting_job_id(state: Any) -> int:
    """Return the ID of a new job, from the state which the frontend returns when it starts the job."""
    try:
        return state["id"]
    except (KeyError, TypeError) as e:
        raise CartaBadResponse(f"The frontend did not return the ID of the new job: {state!r}.") from e


def finish(job: Job, wait: bool = True, timeout: float | None = None) -> Any:
    """Return a job, or wait for it and return its result.

    Methods which start a job use this, so that they all wait by default and accept the same ``wait`` and ``timeout`` parameters.

    Parameters
    ----------
    job : :obj:`carta.jobs.Job`
        The job.
    wait : boolean
        Whether to wait for the job. The default is ``True``.
    timeout : number, optional
        The longest time to wait, in seconds, if *wait* is ``True``.

    Returns
    -------
    object
        The result of the job if *wait* is ``True``, and otherwise the job.
    """
    if not wait:
        return job
    return job.wait(timeout=timeout)
