"""
Crash recovery of application content generation, with the AI replaced
by a fake that counts calls: no network, no paid calls. Synthetic data.

Since Phase 3.9 recovery never calls the AI for an application: an
abandoned generation is finalised as generation_interrupted, the
generation is given back exactly once, and an event is recorded.
"""

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import JobApplication, JobApplicationApproval, JobApplicationEvent
from app.services.job_application import ai_generator, generation
from app.services.processing.claims import new_token
from app.services.processing.recovery import (
    STAGES,
    find_abandoned,
    recover_record,
    run_recovery_pass,
)

from test_application_generation import MARKER, FakeAI, generate
from test_job_applications import (  # noqa: F401  (fixtures)
    add_approval,
    create,
    job_seeker,
)
from test_recovery import TIMEOUT, ago, db_row, expired, other_session, run_pass, set_columns


APPLICATION_PENDING = {(s.model, s.status): s for s in STAGES}[(JobApplication, "pending")]


@pytest.fixture
def fake_ai(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(generation, "generate_application_content", fake)

    def no_real_client():
        raise AssertionError("The real AI client must never be used in tests.")

    monkeypatch.setattr(ai_generator, "get_openai_client", no_real_client)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    return fake


@pytest.fixture
def generated(client, test_db, job_seeker, fake_ai):
    """An application generated once (content_version 1, one generation
    used), as (application_id, headers, user)."""

    user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    assert generate(client, headers, application_id, 0).json()["content_version"] == 1
    fake_ai.calls.clear()
    return application_id, headers, user


def abandon(db, application_id, attempts=1, started_at="expired", count=2, **values):
    """Leave the application as a crashed generation request would: the
    claim taken and generation ``count`` counted, nothing saved."""

    set_columns(
        db,
        JobApplication,
        application_id,
        processing_status="pending",
        processing_token=new_token(),
        processing_started_at=expired() if started_at == "expired" else started_at,
        processing_attempts=attempts,
        generation_count=count,
        **values,
    )


def row(db, application_id):
    return db_row(db, JobApplication, application_id)


def events(db, application_id, event_type):
    db.expire_all()
    found = (
        db.execute(
            select(JobApplicationEvent)
            .where(
                JobApplicationEvent.application_id == application_id,
                JobApplicationEvent.event_type == event_type,
            )
            .order_by(JobApplicationEvent.id)
        )
        .scalars()
        .all()
    )
    db.commit()
    return found


def test_stage_definition():
    stage = APPLICATION_PENDING
    assert (stage.final_status, stage.operation) == ("generation_interrupted", "application_generation")
    # Nothing to resume: the stage is finalised, never re-run.
    assert stage.resume is None
    assert stage.inputs == ()
    assert stage.finalize_abandoned is not None


def test_abandoned_generation_is_finalised_without_an_ai_call(test_db, generated, fake_ai, log_capture):
    application_id, _, user = generated
    before = row(test_db, application_id)
    abandon(test_db, application_id, count=2)

    result = run_pass(test_db)

    assert result.finalized == 1
    assert result.recovered == 0
    assert fake_ai.calls == []
    stored = row(test_db, application_id)
    assert stored.processing_status == "generation_interrupted"
    assert stored.processing_token is None
    assert stored.processing_started_at is None
    # The interrupted generation is given back.
    assert stored.generation_count == 1
    # Content, version and status untouched.
    assert stored.content == before.content
    assert stored.generated_content == before.generated_content
    assert stored.content_version == before.content_version
    assert stored.status == before.status

    [event] = events(test_db, application_id, "generation_interrupted")
    # The attempt number is the one that was interrupted (before the refund).
    assert event.details == {"generation_number": 2, "reason": "abandoned", "refunded": True}
    assert event.actor_user_id == user.id  # the user who requested it
    assert event.previous_status == event.new_status == before.status
    [log] = log_capture.find("Processing abandoned, finalised without retry")
    assert log["final_status"] == "generation_interrupted"


def test_interruption_keeps_an_existing_approval(test_db, generated, fake_ai):
    application_id, _, user = generated
    approval = add_approval(test_db, test_db.get(JobApplication, application_id), user.id)
    abandon(test_db, application_id, status="approved", current_approval_id=approval.id)

    run_pass(test_db)

    stored = row(test_db, application_id)
    assert stored.processing_status == "generation_interrupted"
    assert stored.status == "approved"
    assert stored.current_approval_id == approval.id
    assert db_row(test_db, JobApplicationApproval, approval.id).approved_content == approval.approved_content
    assert events(test_db, application_id, "approval_invalidated") == []


def test_attempt_limit_does_not_apply(test_db, generated, fake_ai):
    """Even an application on its last allowed attempt is finalised the
    same way: never re-run, given back once."""

    application_id, *_ = generated
    abandon(test_db, application_id, attempts=settings.PROCESSING_MAX_ATTEMPTS, count=5)

    run_pass(test_db)

    stored = row(test_db, application_id)
    assert fake_ai.calls == []
    assert stored.processing_status == "generation_interrupted"
    assert stored.generation_count == 4


def test_a_second_pass_changes_nothing(test_db, generated, fake_ai):
    application_id, *_ = generated
    abandon(test_db, application_id, count=2)

    run_pass(test_db)
    second = run_pass(test_db)

    assert second.scanned == 0
    assert row(test_db, application_id).generation_count == 1
    assert len(events(test_db, application_id, "generation_interrupted")) == 1


def test_two_recoverers_holding_the_same_read_refund_once(test_db, generated, fake_ai):
    """Both found the record before either wrote: only one finalises."""

    application_id, *_ = generated
    abandon(test_db, application_id, count=2)
    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        [first] = find_abandoned(s, APPLICATION_PENDING, cutoff, 10)
    with other_session(test_db) as s:
        [second] = find_abandoned(s, APPLICATION_PENDING, cutoff, 10)

    max_attempts = settings.PROCESSING_MAX_ATTEMPTS
    with other_session(test_db) as s:
        assert recover_record(s, first, cutoff, max_attempts) == "finalized"
    with other_session(test_db) as s:
        assert recover_record(s, second, cutoff, max_attempts) == "skipped"

    assert row(test_db, application_id).generation_count == 1
    assert len(events(test_db, application_id, "generation_interrupted")) == 1


def test_request_path_and_recovery_refund_once(test_db, generated, fake_ai):
    """A save-failure finalisation by the request and a recovery pass
    over the same claim: whichever is first wins, the other does nothing."""

    application_id, _, user = generated
    abandon(test_db, application_id, count=2)
    token = row(test_db, application_id).processing_token

    with other_session(test_db) as s:
        assert generation.finalize_interrupted(
            s,
            application_id,
            reason="save_failed",
            guard=[JobApplication.processing_token == token],
            actor_user_id=user.id,
        )
    with other_session(test_db) as s:
        assert not generation.finalize_interrupted(
            s,
            application_id,
            reason="save_failed",
            guard=[JobApplication.processing_token == token],
            actor_user_id=user.id,
        )
    assert run_pass(test_db).scanned == 0

    assert row(test_db, application_id).generation_count == 1
    [event] = events(test_db, application_id, "generation_interrupted")
    assert event.details["reason"] == "save_failed"


def test_a_changed_count_is_not_finalised(test_db, generated, fake_ai):
    """The refund requires the generation_count read in the same
    transaction; a guard that no longer matches writes nothing."""

    application_id, _, user = generated
    abandon(test_db, application_id, count=2)

    with other_session(test_db) as s:
        assert not generation.finalize_interrupted(
            s,
            application_id,
            reason="abandoned",
            guard=[JobApplication.processing_token == "not-the-owner"],
            actor_user_id=user.id,
        )

    stored = row(test_db, application_id)
    assert stored.processing_status == "pending"
    assert stored.generation_count == 2
    assert events(test_db, application_id, "generation_interrupted") == []


def test_fresh_claims_and_finished_applications_are_not_touched(test_db, generated, fake_ai):
    application_id, *_ = generated
    abandon(test_db, application_id, started_at=ago(30))

    with other_session(test_db) as s:
        assert find_abandoned(s, APPLICATION_PENDING, ago(TIMEOUT), 10) == []

    for status in ("not_started", "generated", "generation_failed", "generation_interrupted"):
        set_columns(
            test_db,
            JobApplication,
            application_id,
            processing_status=status,
            processing_token=None,
            processing_started_at=ago(TIMEOUT + 60),
        )
        assert run_pass(test_db).scanned == 0

    assert fake_ai.calls == []


def test_old_owner_result_after_interruption_is_discarded(test_db, generated, fake_ai, log_capture):
    application_id, _, user = generated
    old_token = new_token()
    abandon(test_db, application_id, count=2)
    set_columns(test_db, JobApplication, application_id, processing_token=old_token)

    run_pass(test_db)
    interrupted = row(test_db, application_id)
    assert interrupted.processing_status == "generation_interrupted"

    # The slow original request finishes late with the old token.
    from app.schemas.application_generation import ApplicationGenerationOutput

    fake_ai.output = ApplicationGenerationOutput(cover_letter="Stale letter.", fit_points=[])
    with other_session(test_db) as s:
        generation.run_application_generation(
            s,
            application_id,
            old_token,
            interrupted.cv_snapshot,
            interrupted.job_snapshot,
            actor_user_id=user.id,
            generation_number=2,
        )

    stored = row(test_db, application_id)
    assert stored.processing_status == "generation_interrupted"
    assert stored.content == interrupted.content
    assert stored.content_version == interrupted.content_version
    assert stored.generation_count == 1
    # Only the fixture's own generation completed; the stale one wrote nothing.
    assert len(events(test_db, application_id, "generation_completed")) == 1
    assert log_capture.find("Stale processing result discarded")
    assert MARKER not in log_capture.text


def test_interrupted_application_can_be_generated_again(client, test_db, generated, fake_ai):
    application_id, headers, _ = generated
    abandon(test_db, application_id, count=2)
    run_pass(test_db)

    body = generate(client, headers, application_id, 1).json()

    assert len(fake_ai.calls) == 1  # only because the candidate asked
    assert body["processing_status"] == "generated"
    assert body["content_version"] == 2
    # 1 counted before + this request = 2: the interrupted one was given back.
    assert row(test_db, application_id).generation_count == 2
    assert body["generations_remaining"] == 3


def test_database_failure_during_finalisation_keeps_the_claim(test_db, generated, fake_ai, log_capture, monkeypatch):
    application_id, *_ = generated
    abandon(test_db, application_id, count=2)

    def failing(*args, **kwargs):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(generation, "_add_event", failing)

    result = run_recovery_pass(session_factory=lambda: other_session(test_db))

    assert result.errors == 1
    [error] = log_capture.find("Processing recovery failed")
    assert error["error_type"] == "RuntimeError"
    assert MARKER not in log_capture.text
    assert all("exception" not in record for record in log_capture.records())
    # Nothing committed: still claimed, still counted; finalised later.
    stored = row(test_db, application_id)
    assert stored.processing_status == "pending"
    assert stored.generation_count == 2
    assert fake_ai.calls == []
