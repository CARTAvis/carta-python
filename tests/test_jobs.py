import pytest

from carta.constants import JobStatus
from carta.jobs import Job, finish
from carta.util import (
    CartaBadResponse,
    CartaConnectionError,
    CartaJobCancelled,
    CartaJobFailed,
    CartaRequestFailed,
    CartaTimeout,
    CartaValidationFailed,
)


class FakeFrontend:
    """Returns a sequence of job states, and records cancellations."""

    def __init__(self, *states):
        self.states = list(states)
        self.requests = 0
        self.cancelled = 0

    def fetch(self):
        self.requests += 1
        state = self.states[0] if len(self.states) == 1 else self.states.pop(0)
        return dict(state)

    def cancel(self):
        self.cancelled += 1


def running(progress=0.0):
    return {"status": "running", "progress": progress, "error": None}


def done(result="result"):
    return {"status": "done", "progress": 1, "error": None, "result": result}


@pytest.fixture
def sleeps(mocker):
    """Replace time.sleep and time.monotonic, so that waiting takes no time."""
    clock = {"now": 0.0}
    calls = []

    def sleep(seconds):
        calls.append(seconds)
        clock["now"] += seconds

    mocker.patch("carta.jobs.time.sleep", side_effect=sleep)
    mocker.patch("carta.jobs.time.monotonic", side_effect=lambda: clock["now"])
    return calls


def make_job(frontend, **kwargs):
    return Job(7, frontend.fetch, frontend.cancel, kind="test", **kwargs)


def test_properties():
    frontend = FakeFrontend(running(0.25))
    job = make_job(frontend)
    assert job.status is JobStatus.RUNNING
    assert job.progress == 0.25
    assert job.error is None
    assert not job.finished
    assert repr(job) == "Job(kind='test', job_id=7)"


def test_wait_returns_converted_result(sleeps):
    frontend = FakeFrontend(running(0.1), running(0.5), done([1, 2]))
    job = make_job(frontend, convert_result=lambda result: [x * 10 for x in result])
    assert job.wait() == [10, 20]
    assert frontend.requests == 3


def test_wait_backs_off_up_to_the_maximum(sleeps):
    frontend = FakeFrontend(*[running()] * 8, done())
    make_job(frontend).wait()
    assert sleeps == [0.2, 0.4, 0.8, 1.6, 2.0, 2.0, 2.0, 2.0]


def test_wait_with_fixed_poll_interval(sleeps):
    frontend = FakeFrontend(running(), running(), done())
    make_job(frontend).wait(poll_interval=0.5)
    assert sleeps == [0.5, 0.5]


def test_wait_reports_progress(sleeps):
    frontend = FakeFrontend(running(0.0), running(0.0), running(0.5), done())
    progress = []
    make_job(frontend).wait(on_progress=progress.append)
    assert progress == [0.0, 0.5, 1]


def test_wait_times_out_without_cancelling(sleeps):
    frontend = FakeFrontend(running())
    job = make_job(frontend)
    with pytest.raises(CartaTimeout, match="still running after 1 seconds. It was not cancelled") as e:
        job.wait(timeout=1)
    assert isinstance(e.value, TimeoutError)
    assert frontend.cancelled == 0
    assert sum(sleeps) == pytest.approx(1)


def test_wait_on_failed_job():
    frontend = FakeFrontend({"status": "failed", "progress": 0, "error": "Out of memory"})
    job = make_job(frontend)
    with pytest.raises(CartaJobFailed, match="The test job 7 failed: Out of memory.") as e:
        job.wait()
    assert e.value.job is job
    assert e.value.frontend_message == "Out of memory"
    assert not isinstance(e.value, CartaJobCancelled)


def test_wait_on_failed_job_gives_the_codes():
    frontend = FakeFrontend(
        {"status": "failed", "error": "No memory", "reason": "request_failed", "code": "ERROR_OUT_OF_MEMORY"}
    )
    with pytest.raises(CartaJobFailed) as e:
        make_job(frontend).wait()
    assert (e.value.reason, e.value.code) == ("request_failed", "ERROR_OUT_OF_MEMORY")


def test_notes_are_logged_once(caplog):
    job = make_job(FakeFrontend({**done(), "notes": ["The beam is not known."]}))
    with caplog.at_level("WARNING", logger="carta_scripting"):
        job.wait()
        job.wait()
    assert [r.getMessage() for r in caplog.records] == ["The test job 7: The beam is not known."]
    assert job.notes == ["The beam is not known."]
    assert make_job(FakeFrontend(running())).notes == []


def test_wait_on_failed_job_without_reason():
    frontend = FakeFrontend({"status": "failed", "progress": 0})
    with pytest.raises(CartaJobFailed, match="no reason was given"):
        make_job(frontend).wait()


def test_wait_on_cancelled_job():
    frontend = FakeFrontend({"status": "cancelled", "progress": 0, "error": None})
    with pytest.raises(CartaJobCancelled, match="was cancelled"):
        make_job(frontend).wait()


@pytest.mark.parametrize("state", [{"status": "unknown"}, {"progress": 1}, {"status": None}])
def test_unknown_status(state):
    frontend = FakeFrontend(state)
    with pytest.raises(CartaBadResponse, match="unknown status"):
        make_job(frontend).status


def test_cancel():
    frontend = FakeFrontend(running())
    make_job(frontend).cancel()
    assert frontend.cancelled == 1


def test_result_is_wait(sleeps):
    frontend = FakeFrontend(running(), done("value"))
    assert make_job(frontend).result() == "value"


@pytest.mark.parametrize(
    "kwargs",
    [{"timeout": 0}, {"timeout": -1}, {"poll_interval": 0}, {"on_progress": "not callable"}],
)
def test_wait_validates_parameters(kwargs):
    frontend = FakeFrontend(running())
    with pytest.raises(CartaValidationFailed):
        make_job(frontend).wait(**kwargs)
    assert frontend.requests == 0


def test_finish_waits_by_default(sleeps):
    frontend = FakeFrontend(running(), done("value"))
    assert finish(make_job(frontend)) == "value"


def test_finish_returns_the_job_without_waiting():
    frontend = FakeFrontend(running())
    job = make_job(frontend)
    assert finish(job, wait=False) is job
    assert frontend.requests == 0


def test_finish_passes_the_timeout(sleeps):
    frontend = FakeFrontend(running())
    with pytest.raises(CartaTimeout):
        finish(make_job(frontend), timeout=2)


@pytest.mark.parametrize("state", [{"status": "running"}, {"status": "running", "progress": None}])
def test_progress_without_a_value_is_zero(state):
    assert make_job(FakeFrontend(state)).progress == 0


def test_ended_job_is_not_asked_again(sleeps):
    converted = []
    frontend = FakeFrontend(running(), done("value"))
    job = make_job(frontend, convert_result=lambda r: converted.append(r) or f"converted {r}")
    assert job.wait() == "converted value"
    requests = frontend.requests
    assert job.result() == "converted value"
    assert job.status is JobStatus.DONE
    assert job.progress == 1
    assert job.finished
    assert frontend.requests == requests
    assert converted == ["value"]


def test_failed_job_error_is_kept():
    frontend = FakeFrontend({"status": "failed", "error": "no memory"})
    job = make_job(frontend)
    assert job.error == "no memory"
    assert job.error == "no memory"
    assert frontend.requests == 1


def test_empty_error_is_none():
    assert make_job(FakeFrontend({"status": "failed", "error": ""})).error is None


def test_done_without_progress_is_complete():
    assert make_job(FakeFrontend({"status": "done", "result": 1})).progress == 1


def test_cancel_after_the_job_ended_does_nothing():
    frontend = FakeFrontend(done())
    job = make_job(frontend)
    assert job.finished
    job.cancel()
    assert frontend.cancelled == 0


def test_cancelled_job_keeps_the_frontend_message():
    frontend = FakeFrontend({"status": "cancelled", "error": "closed by the user"})
    with pytest.raises(CartaJobCancelled) as e:
        make_job(frontend).wait()
    assert e.value.frontend_message == "closed by the user"


def test_state_does_not_change_the_fetched_dictionary():
    raw = {"status": "running", "progress": 0.5}
    job = Job(1, lambda: raw, lambda: None)
    assert job.state()["status"] is JobStatus.RUNNING
    assert raw["status"] == "running"


def test_result_validates_timeout():
    frontend = FakeFrontend(running())
    with pytest.raises(CartaValidationFailed, match="result"):
        make_job(frontend).result(timeout=0)
    assert frontend.requests == 0


def test_wait_does_not_poll_after_the_timeout(sleeps):
    frontend = FakeFrontend(running())
    with pytest.raises(CartaTimeout):
        make_job(frontend).wait(timeout=1, poll_interval=1)
    assert sleeps == [1]
    assert frontend.requests == 2


def test_timeout_carries_the_job(sleeps):
    from carta.util import CartaJobTimeout

    frontend = FakeFrontend(running())
    job = make_job(frontend)
    with pytest.raises(CartaJobTimeout) as e:
        finish(job, timeout=1)
    assert e.value.job is job
    assert isinstance(e.value, CartaTimeout)


def test_a_request_timeout_is_not_a_job_timeout(sleeps):
    from carta.util import CartaJobTimeout

    def fetch():
        raise CartaTimeout("getJob did not finish within 10 seconds.")

    job = Job(7, fetch, lambda: None)
    with pytest.raises(CartaTimeout) as e:
        job.wait()
    assert not isinstance(e.value, CartaJobTimeout)
    assert e.value.job is job
    assert sum(sleeps) >= 20


@pytest.mark.parametrize(
    "error",
    [CartaConnectionError("No connection"), CartaTimeout("No answer"), CartaRequestFailed("Gone", status_code=404)],
)
def test_a_short_loss_of_the_connection_does_not_end_the_wait(sleeps, error):
    answers = [running(), error, error, running(0.5), error, done("value")]

    def fetch():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert Job(7, fetch, lambda: None).wait() == "value"


def test_a_refused_request_ends_the_wait_at_once(sleeps):
    def fetch():
        raise CartaRequestFailed("No access", status_code=403)

    with pytest.raises(CartaRequestFailed):
        Job(7, fetch, lambda: None).wait()
    assert sleeps == []


def test_on_progress_reports_completion_after_the_conversion(sleeps):
    calls = []

    def convert(result):
        calls.append(("convert", result))
        return result

    frontend = FakeFrontend(running(0.5), done("value"))
    job = make_job(frontend, convert_result=convert)
    job.wait(on_progress=lambda p: calls.append(("progress", p)))
    assert calls == [("progress", 0.5), ("convert", "value"), ("progress", 1)]
    job.wait(on_progress=lambda p: calls.append(("progress", p)))
    assert calls[-1] == ("progress", 1) and len(calls) == 3


def test_a_failed_conversion_is_retried_and_does_not_report_completion(sleeps):
    attempts = []
    progress = []

    def convert(result):
        attempts.append(result)
        if len(attempts) == 1:
            raise CartaBadResponse("cannot convert")
        return "converted"

    job = make_job(FakeFrontend(done("raw")), convert_result=convert)
    with pytest.raises(CartaBadResponse):
        job.wait(on_progress=progress.append)
    assert progress == []
    assert job.wait(on_progress=progress.append) == "converted"
    assert progress == [1] and attempts == ["raw", "raw"]


def test_state_has_every_key_and_is_a_copy_once_ended():
    job = make_job(FakeFrontend({"status": "done", "result": [1]}))
    first = job.state()
    assert set(first) == {"status", "progress", "error", "result"}
    first["status"] = "changed"
    assert job.state()["status"] is JobStatus.DONE


def test_result_passes_its_timeout(sleeps):
    from carta.util import CartaJobTimeout

    frontend = FakeFrontend(running())
    with pytest.raises(CartaJobTimeout, match="after 3 seconds"):
        make_job(frontend).result(timeout=3)


def test_finish_passes_its_timeout(sleeps):
    frontend = FakeFrontend(running())
    with pytest.raises(CartaTimeout, match="after 2 seconds"):
        finish(make_job(frontend), timeout=2)


def test_messages_name_the_job_without_repeating_job():
    with pytest.raises(CartaBadResponse, match=r"^The job 7 has an unknown status"):
        Job(7, lambda: {"status": "x"}, lambda: None).status


def test_state_has_every_key_while_running():
    job = Job(1, lambda: {"status": "running"}, lambda: None)
    assert job.state() == {"status": JobStatus.RUNNING, "progress": None, "error": None, "result": None}


def test_completion_is_reported_again_if_on_progress_raised(sleeps):
    job = make_job(FakeFrontend(running(), done("value")))
    calls = []

    def failing(progress):
        calls.append(progress)
        raise RuntimeError("callback")

    with pytest.raises(RuntimeError):
        job.wait(on_progress=failing)
    reported = []
    assert job.wait(on_progress=reported.append) == "value"
    assert reported == [1]
    later = []
    assert job.wait(on_progress=later.append) == "value"
    assert later == []


# SCRIPTING JOBS


def scripting_job(mocker, states, delete_when_done=True):
    from carta.jobs import ScriptingJob

    session = mocker.Mock()
    responses = iter(states)

    def call_action(name, *args, **kwargs):
        if name == "scripting.getJob":
            return next(responses)
        return None

    session.call_action.side_effect = call_action
    return ScriptingJob(session, 4, "statistics", delete_when_done=delete_when_done), session


def deletes(session):
    return [c for c in session.call_action.call_args_list if c.args[0] == "scripting.deleteJob"]


def test_failed_scripting_job_is_removed_once(mocker):
    job, session = scripting_job(mocker, [{"status": "failed", "error": "no data"}])
    with pytest.raises(CartaJobFailed):
        job.wait()
    with pytest.raises(CartaJobFailed):
        job.wait()
    assert [c.args for c in deletes(session)] == [("scripting.deleteJob", 4)]
    assert job.status == JobStatus.FAILED and job.error == "no data"


def test_cancelled_scripting_job_is_removed_when_its_state_is_read(mocker):
    job, session = scripting_job(mocker, [running(), {"status": "cancelled"}])
    job.cancel()
    assert deletes(session) == []
    with pytest.raises(CartaJobCancelled):
        job.wait()
    assert [c.args for c in deletes(session)] == [("scripting.deleteJob", 4)]


def test_failed_removal_is_only_logged(mocker, caplog):
    job, session = scripting_job(mocker, [{"status": "failed", "error": "no data"}])
    original = session.call_action.side_effect

    def call_action(name, *args, **kwargs):
        if name == "scripting.deleteJob":
            raise CartaBadResponse("job_running")
        return original(name, *args, **kwargs)

    session.call_action.side_effect = call_action
    with pytest.raises(CartaJobFailed):
        job.wait()
    assert "Could not remove" in caplog.text


def test_scripting_job_is_not_removed_without_delete_when_done(mocker):
    job, session = scripting_job(mocker, [{"status": "failed"}], delete_when_done=False)
    with pytest.raises(CartaJobFailed):
        job.wait()
    assert deletes(session) == []
