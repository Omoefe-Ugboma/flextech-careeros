"""
Crash recovery of application content generation (milestone 2), with
the AI replaced by a fake: no network, no paid calls. Synthetic data.
"""

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.cancellation import ProcessingCancelledError
from app.core.config import settings
from app.models import JobApplication, JobApplicationApproval
from app.services.job_application import ai_generator, generation
from app.services.processing.claims import new_token, write_if_owner
from app.services.processing.recovery import STAGES, run_recovery_pass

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


def abandon(db, application_id, attempts=1, started_at="expired", **values):
    """Leave the application as a crashed generation would."""

    set_columns(
        db,
        JobApplication,
        application_id,
        processing_status="pending",
        processing_token=new_token(),
        processing_started_at=expired() if started_at == "expired" else started_at,
        processing_attempts=attempts,
        **values,
    )


def row(db, application_id):
    return db_row(db, JobApplication, application_id)


def test_stage_definition():
    stage = APPLICATION_PENDING
    assert (stage.final_status, stage.operation) == ("generation_failed", "application_generation")
    assert [c.key for c in stage.inputs] == ["cv_snapshot", "job_snapshot", "candidate_id"]


def test_abandoned_generation_is_recovered_without_counting(test_db, generated, fake_ai):
    application_id, *_ = generated
    before = row(test_db, application_id)
    abandon(test_db, application_id)

    result = run_pass(test_db)

    assert result.recovered == 1
    assert len(fake_ai.calls) == 1
    stored = row(test_db, application_id)
    assert stored.processing_status == "generated"
    assert stored.processing_token is None
    assert stored.processing_attempts == 2
    assert stored.content_version == before.content_version + 1
    assert stored.generation_count == before.generation_count == 1
    # Recovery sends the same filtered input as a request does.
    cv_input, job_input = fake_ai.calls[0]
    assert set(job_input) == {"job_title", "company_name", "requirements"}
    assert "alex.sample@example.com" not in repr(cv_input)


def test_recovery_is_not_blocked_by_the_candidate_limit(test_db, generated, fake_ai):
    application_id, *_ = generated
    abandon(test_db, application_id, generation_count=5)

    run_pass(test_db)

    stored = row(test_db, application_id)
    assert stored.processing_status == "generated"
    assert stored.generation_count == 5


def test_fresh_claims_and_finished_applications_are_not_touched(test_db, generated, fake_ai):
    application_id, *_ = generated
    abandon(test_db, application_id, started_at=ago(30))

    with other_session(test_db) as s:
        from app.services.processing.recovery import find_abandoned
        assert find_abandoned(s, APPLICATION_PENDING, ago(TIMEOUT), 10) == []

    for status in ("not_started", "generated", "generation_failed"):
        set_columns(test_db, JobApplication, application_id, processing_status=status,
                    processing_token=None, processing_started_at=ago(TIMEOUT + 60))
        assert run_pass(test_db).scanned == 0

    assert fake_ai.calls == []


def test_given_up_after_max_attempts_keeps_content_and_approvals(test_db, generated, fake_ai, log_capture):
    application_id, _, user = generated
    approval = add_approval(test_db, test_db.get(JobApplication, application_id), user.id)
    before = row(test_db, application_id)
    abandon(test_db, application_id, attempts=settings.PROCESSING_MAX_ATTEMPTS,
            status="draft", current_approval_id=None)

    result = run_pass(test_db)

    assert result.finalized == 1
    assert fake_ai.calls == []
    stored = row(test_db, application_id)
    assert stored.processing_status == "generation_failed"
    assert stored.processing_token is None
    assert stored.content == before.content
    assert stored.generated_content == before.generated_content
    assert stored.content_version == before.content_version
    assert stored.generation_count == before.generation_count
    assert db_row(test_db, JobApplicationApproval, approval.id).approved_content == approval.approved_content
    [log] = log_capture.find("Processing abandoned after max attempts")
    assert log["final_status"] == "generation_failed"


def test_attempts_two_and_three_then_give_up(test_db, generated, fake_ai):
    application_id, *_ = generated
    abandon(test_db, application_id)

    def crash():
        raise ProcessingCancelledError("simulated crash")

    fake_ai.during_call = crash

    for _ in range(2):
        run_pass(test_db)
        set_columns(test_db, JobApplication, application_id, processing_started_at=expired())

    assert len(fake_ai.calls) == 2
    run_pass(test_db)

    stored = row(test_db, application_id)
    assert len(fake_ai.calls) == 2
    assert stored.processing_status == "generation_failed"
    assert stored.processing_attempts == 3
    assert stored.content_version == 1
    assert stored.generation_count == 1


def test_failed_recovered_generation_keeps_content(test_db, generated, fake_ai, log_capture):
    application_id, *_ = generated
    before = row(test_db, application_id)
    abandon(test_db, application_id)
    fake_ai.error = RuntimeError(MARKER)

    run_pass(test_db)

    stored = row(test_db, application_id)
    assert stored.processing_status == "generation_failed"
    assert stored.content == before.content
    assert stored.content_version == before.content_version
    [log] = log_capture.find("Application generation failed")
    assert log["failure_reason"] == "unexpected_error"
    assert MARKER not in log_capture.text
    assert all("exception" not in record for record in log_capture.records())


def test_old_owner_result_after_recovery_is_discarded(test_db, generated, fake_ai, log_capture):
    application_id, *_ = generated
    old_token = new_token()
    abandon(test_db, application_id)
    set_columns(test_db, JobApplication, application_id, processing_token=old_token)

    run_pass(test_db)  # recovery reclaims with a new token and finishes
    recovered = row(test_db, application_id)
    assert recovered.content_version == 2

    # The slow original worker finishes late with the old token.
    from app.schemas.application_generation import ApplicationGenerationOutput
    fake_ai.output = ApplicationGenerationOutput(cover_letter="Stale letter.", fit_points=[])
    with other_session(test_db) as s:
        generation.run_application_generation(
            s, application_id, old_token, recovered.cv_snapshot, recovered.job_snapshot,
        )

    stored = row(test_db, application_id)
    assert stored.content == recovered.content
    assert stored.content_version == 2
    assert log_capture.find("Stale processing result discarded")


def test_database_failure_during_recovery_logs_no_content(test_db, generated, fake_ai, log_capture, monkeypatch):
    application_id, *_ = generated
    abandon(test_db, application_id)

    def failing_write(*args, **kwargs):
        raise DBAPIError("UPDATE job_applications ...", {"content": MARKER}, Exception(MARKER))

    monkeypatch.setattr(generation, "write_if_owner", failing_write)

    result = run_pass(test_db)

    assert result.errors == 1
    [error] = log_capture.find("Processing recovery failed")
    assert error["error_type"] == "ApplicationGenerationError"
    assert MARKER not in log_capture.text
    assert all("exception" not in record for record in log_capture.records())
    # Still claimed: retried once the claim expires again.
    assert row(test_db, application_id).processing_status == "pending"
