"""
An application generation whose AI call passes its deadline while the
provider request is still running (Phase 3.9 correction).

The real generate_application_content and call_with_deadline run; only
the OpenAI client is replaced by a scripted fake, so the deadline's
helper thread really outlives the caller. No network, no paid calls,
in-memory SQLite, synthetic data.

Expected behaviour:
* the generation stays pending with its claim (no second generation)
  until the abandoned call has actually returned;
* then an ordinary generation_failed is recorded (no refund) by a
  background waiter with its own session, fenced by the claim token;
  the late result is never saved;
* crash recovery may still finalise the claim first; the waiter then
  changes nothing. If the call outlives the recovery timeout, a new
  generation can start while it is still running (documented limit).
"""

import threading
import time
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.integrations import openai_client
from app.integrations.openai_client import AIDeadlineExceededError
from app.models import JobApplication
from app.services.job_application import ai_generator, generation

from test_application_generation import (
    MARKER,
    failing_database_write,
    generate,
    good_output,
    state,
)
from test_job_applications import (  # noqa: F401  (fixtures)
    add_approval,
    create,
    events_for,
    job_seeker,
)
from test_recovery import expired, run_pass, set_columns


DEADLINE = 0.3
WAIT = 5.0
HELPER = "openai-call"
WAITER = generation.DEADLINE_WAITER_THREAD_NAME


class ScriptedProvider:
    """
    Stands in for the OpenAI client's responses.parse. Each call takes
    the next mode from ``script`` ("ok" when empty):

    * "ok": returns valid content at once;
    * "error": raises (an ordinary failure);
    * "block": stays active until its gate is released, then returns
      valid content (a late result that must never be saved).
    """

    def __init__(self):
        self.script: list[str] = []
        self.gates: list[threading.Event] = []
        self.lock = threading.Lock()
        self.started = 0
        self.finished = 0
        self.active = 0
        self.max_active = 0
        self.responses = SimpleNamespace(parse=self.parse)

    def parse(self, **kwargs):
        mode = self.script.pop(0) if self.script else "ok"
        gate = threading.Event()

        with self.lock:
            self.started += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            if mode == "block":
                self.gates.append(gate)

        try:
            if mode == "block":
                assert gate.wait(WAIT), "a blocked provider call was never released"
            if mode == "error":
                raise RuntimeError(MARKER)
            return SimpleNamespace(output_parsed=good_output())
        finally:
            with self.lock:
                self.active -= 1
                self.finished += 1


def threads(name):
    return [t for t in threading.enumerate() if t.name == name and t.is_alive()]


def join(thread_list):
    for t in thread_list:
        t.join(WAIT)
        assert not t.is_alive()


@pytest.fixture
def provider(monkeypatch):
    fake = ScriptedProvider()
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: fake)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "OPENAI_DEADLINE_SECONDS", DEADLINE)
    yield fake
    for gate in fake.gates:
        gate.set()
    join(threads(WAITER))
    join(threads(HELPER))


@pytest.fixture
def approved(client, test_db, job_seeker, provider):
    """Generated once (version 1, one generation used) and approved:
    (application_id, headers, approval_id, content)."""

    user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    first = generate(client, headers, application_id, 0).json()
    assert first["content_version"] == 1

    row = state(test_db, application_id)
    approval = add_approval(test_db, row, user.id)
    row.content = first["content"]  # keep the generated content
    test_db.commit()
    return application_id, headers, approval.id, first["content"]


def assert_approval_kept(test_db, application_id, approval_id, content):
    row = state(test_db, application_id)
    assert row.status == "approved"
    assert row.current_approval_id == approval_id
    assert row.content == content
    assert row.content_version == 1


def event_types(test_db, application_id):
    return [e.event_type for e in events_for(test_db, application_id)]


def start_abandoned_generation(client, test_db, provider, application_id, headers):
    """A regeneration whose provider call outlives the deadline."""

    provider.script.append("block")
    started = time.perf_counter()
    response = generate(client, headers, application_id, 1)
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    assert elapsed < DEADLINE + 2.0  # the request did not wait for the provider
    assert provider.active == 1  # still running
    assert len(threads(HELPER)) == 1
    [waiter] = threads(WAITER)
    return response.json(), waiter


# ---------------------------------------------------------------------
# Past the deadline: the claim is kept until the provider call ends
# ---------------------------------------------------------------------


def test_call_past_deadline_stays_pending_and_refuses_a_second_generation(
    client, test_db, approved, provider, log_capture
):
    application_id, headers, approval_id, content = approved

    body, _ = start_abandoned_generation(client, test_db, provider, application_id, headers)

    # Pending, with the approval and content untouched.
    assert body["processing_status"] == "pending"
    assert body["status"] == "approved"
    assert body["current_approval"]["id"] == approval_id
    assert body["content_version"] == 1
    assert body["generations_remaining"] == 3

    row = state(test_db, application_id)
    token_before = row.processing_token
    assert token_before is not None
    assert row.generation_count == 2
    assert_approval_kept(test_db, application_id, approval_id, content)

    # A second generation is refused: no new provider call.
    second = generate(client, headers, application_id, 1)
    assert second.status_code == 409
    assert second.json()["code"] == "generation_in_progress"
    assert provider.started == 2  # the first generation and the blocked one
    assert provider.max_active == 1

    # Nothing recorded yet besides the request.
    assert event_types(test_db, application_id)[-1] == "generation_requested"
    assert state(test_db, application_id).processing_token == token_before

    [record] = log_capture.find(
        "AI call passed its deadline and is still running; generation stays pending until it ends"
    )
    assert record["failure_reason"] == "deadline_exceeded"
    assert MARKER not in log_capture.text


def test_when_the_call_ends_an_ordinary_failure_is_recorded_and_generation_reopens(
    client, test_db, approved, provider, log_capture
):
    application_id, headers, approval_id, content = approved
    _, waiter = start_abandoned_generation(client, test_db, provider, application_id, headers)

    provider.gates[0].set()  # the provider finally answers (valid content)
    join([waiter])

    row = state(test_db, application_id)
    assert row.processing_status == "generation_failed"
    assert row.processing_token is None
    assert row.processing_started_at is None
    assert row.generation_count == 2  # an ordinary failure: not given back
    # The late (valid) result was never saved.
    assert_approval_kept(test_db, application_id, approval_id, content)

    events = events_for(test_db, application_id)
    assert [e.event_type for e in events].count("generation_failed") == 1
    assert events[-1].event_type == "generation_failed"
    assert events[-1].details == {"generation_number": 2, "reason": "deadline_exceeded"}
    assert "generation_completed" not in [e.event_type for e in events[-2:]]
    assert log_capture.find("Abandoned AI call ended; generation failure recorded")

    # Another generation is possible again, and now succeeds.
    third = generate(client, headers, application_id, 1)
    assert third.status_code == 200
    assert third.json()["processing_status"] == "generated"
    assert third.json()["content_version"] == 2
    assert third.json()["current_approval"] is None  # cleared by saved content
    assert MARKER not in log_capture.text


def test_waiter_database_failure_keeps_the_claim_and_logs_safely(
    client, test_db, approved, provider, log_capture, monkeypatch
):
    application_id, headers, approval_id, content = approved
    _, waiter = start_abandoned_generation(client, test_db, provider, application_id, headers)
    token = state(test_db, application_id).processing_token
    monkeypatch.setattr(generation, "_save_failure", failing_database_write)

    provider.gates[0].set()
    join([waiter])

    # Nothing written: the claim stays for crash recovery.
    row = state(test_db, application_id)
    assert row.processing_status == "pending"
    assert row.processing_token == token
    assert_approval_kept(test_db, application_id, approval_id, content)

    [record] = log_capture.find("Could not record a generation that passed its deadline")
    assert record["error_type"] == "DBAPIError"
    assert MARKER not in log_capture.text
    for logged in log_capture.records():
        assert "exception" not in logged
        assert "Traceback" not in str(logged)


# ---------------------------------------------------------------------
# Crash recovery and a late provider call
# ---------------------------------------------------------------------


def test_recovery_first_then_the_late_call_changes_nothing(client, test_db, approved, provider):
    application_id, headers, approval_id, content = approved
    _, waiter = start_abandoned_generation(client, test_db, provider, application_id, headers)

    set_columns(test_db, JobApplication, application_id, processing_started_at=expired())
    result = run_pass(test_db)
    assert result.finalized == 1
    assert provider.started == 2  # recovery made no AI call

    def snapshot():
        row = state(test_db, application_id)
        return (
            row.processing_status,
            row.processing_token,
            row.generation_count,
            row.status,
            row.current_approval_id,
            row.content_version,
        )

    after_recovery = snapshot()
    assert after_recovery == ("generation_interrupted", None, 1, "approved", approval_id, 1)
    events_after_recovery = event_types(test_db, application_id)

    provider.gates[0].set()
    join([waiter])

    # The late helper and its waiter changed nothing: no second refund,
    # no generation_failed, no duplicate event, approval intact.
    assert snapshot() == after_recovery
    assert event_types(test_db, application_id) == events_after_recovery
    assert events_after_recovery.count("generation_interrupted") == 1
    assert "generation_failed" not in events_after_recovery[-2:]
    assert_approval_kept(test_db, application_id, approval_id, content)


def test_call_outliving_the_recovery_timeout_allows_an_overlapping_generation(client, test_db, approved, provider):
    """
    Documented limit: once recovery has finalised the claim (here the
    provider call outlives PROCESSING_RECOVERY_TIMEOUT_SECONDS), the
    candidate can start a new generation while the old provider
    request is still running. The old waiter must not touch the newer
    generation.
    """

    application_id, headers, approval_id, content = approved
    _, old_waiter = start_abandoned_generation(client, test_db, provider, application_id, headers)

    set_columns(test_db, JobApplication, application_id, processing_started_at=expired())
    assert run_pass(test_db).finalized == 1

    # A new generation starts while the old provider call is active.
    _, new_waiter = start_abandoned_generation_while_old_runs(client, provider, application_id, headers, old_waiter)
    assert provider.max_active == 2
    new_token = state(test_db, application_id).processing_token
    assert new_token is not None

    # The old call ends first: the newer generation is untouched.
    provider.gates[0].set()
    join([old_waiter])
    row = state(test_db, application_id)
    assert row.processing_status == "pending"
    assert row.processing_token == new_token
    assert row.generation_count == 2
    assert_approval_kept(test_db, application_id, approval_id, content)

    # The newer call ends: its own ordinary failure is recorded.
    provider.gates[1].set()
    join([new_waiter])
    row = state(test_db, application_id)
    assert row.processing_status == "generation_failed"
    assert row.generation_count == 2
    types = event_types(test_db, application_id)
    assert types.count("generation_interrupted") == 1
    assert types.count("generation_failed") == 1
    assert_approval_kept(test_db, application_id, approval_id, content)


def start_abandoned_generation_while_old_runs(client, provider, application_id, headers, old_waiter):
    provider.script.append("block")
    response = generate(client, headers, application_id, 1)
    assert response.status_code == 200
    assert response.json()["processing_status"] == "pending"
    assert provider.active == 2
    [new_waiter] = [t for t in threads(WAITER) if t is not old_waiter]
    return response.json(), new_waiter


# ---------------------------------------------------------------------
# Ordinary paths through the real client code are unchanged
# ---------------------------------------------------------------------


def test_ordinary_failure_is_recorded_at_once_without_a_waiter(client, test_db, approved, provider, log_capture):
    application_id, headers, approval_id, content = approved
    provider.script.append("error")

    response = generate(client, headers, application_id, 1)

    body = response.json()
    assert body["processing_status"] == "generation_failed"
    assert body["generations_remaining"] == 3
    assert threads(WAITER) == []
    assert events_for(test_db, application_id)[-1].details == {
        "generation_number": 2,
        "reason": "unexpected_error",
    }
    assert_approval_kept(test_db, application_id, approval_id, content)
    assert MARKER not in log_capture.text


def test_ordinary_success_through_the_real_client_code(client, test_db, approved, provider):
    application_id, headers, _, _ = approved

    response = generate(client, headers, application_id, 1)

    body = response.json()
    assert body["processing_status"] == "generated"
    assert body["content_version"] == 2
    assert threads(WAITER) == []
    assert provider.max_active == 1


# ---------------------------------------------------------------------
# call_with_deadline: abandoned, not cancelled
# ---------------------------------------------------------------------


def test_deadline_error_reports_the_attempt_still_running_until_it_returns(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_DEADLINE_SECONDS", DEADLINE)
    gate = threading.Event()
    calls = []

    def attempt(timeout):
        calls.append(timeout)
        gate.wait(WAIT)
        return "late result"

    started = time.perf_counter()
    with pytest.raises(AIDeadlineExceededError) as caught:
        # Extraction's default retry policy: the deadline is not retried.
        openai_client.call_with_deadline(attempt, operation="cv_extraction")
    assert time.perf_counter() - started < DEADLINE + 1.0

    error = caught.value
    assert len(calls) == 1
    assert error.still_running  # abandoned, not cancelled
    gate.set()
    assert error.attempt_finished.wait(WAIT)
    assert not error.still_running


def test_a_deadline_error_without_an_attempt_is_not_running():
    assert not AIDeadlineExceededError().still_running


def test_retry_settings_are_unchanged():
    defaults = type(settings).model_fields
    assert defaults["OPENAI_MAX_RETRIES"].default == 1
    assert defaults["OPENAI_GENERATION_MAX_RETRIES"].default == 0
