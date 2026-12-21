"""Failed extraction retry (Feature E): policy, history, failure reasons,
duplicate protection, AI failure handling, and approved data kept."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import openai
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models import CVDocument, JobDescription
from app.models.ai_usage_event import AIUsageEvent
from app.models.extraction_attempt import ExtractionAttempt
from app.services.cv import processing as cv_processing
from app.services.job_description import processing as job_processing
from app.services.processing import recovery
from app.services.processing import retry as extraction_retry
from app.services import ai_safety

from test_consent_and_insights import world  # noqa: F401  (fixture)

EXTRACTED = {"skills": ["SQL", "Python"], "full_name": "Cal Candidate"}
JOB_EXTRACTED = {"required_skills": ["Go"], "preferred_skills": [], "responsibilities": []}


def connection_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "https://ai.invalid/v1"))


@pytest.fixture
def ai(monkeypatch):
    """AI configured, no cooldown, and a controllable fake extraction."""
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(extraction_retry, "COOLDOWN", timedelta(0))
    calls = {"cv": 0, "job": 0, "fail": False}

    def cv_extract(text):
        calls["cv"] += 1
        if calls["fail"]:
            raise connection_error()
        return SimpleNamespace(model_dump=lambda mode="json": EXTRACTED)

    def job_extract(text):
        calls["job"] += 1
        if calls["fail"]:
            raise connection_error()
        return SimpleNamespace(model_dump=lambda mode="json": JOB_EXTRACTED)

    monkeypatch.setattr(cv_processing, "extract_candidate_information", cv_extract)
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: "Cal Candidate. SQL and Python.")
    monkeypatch.setattr(job_processing, "extract_job_requirements", job_extract)
    return calls


def make_cv(world, **values) -> int:
    db = world["test_db"]
    defaults = dict(
        candidate_id=world["cal_id"],
        original_filename="cv.pdf",
        stored_filename="cv.pdf",
        file_path="storage/cvs/cv.pdf",
        file_type="pdf",
        file_size=10,
        extracted_text="Cal Candidate. SQL and Python.",
        processing_status="extraction_failed",
        processing_failure_reason="provider_unreachable",
        processing_attempts=1,
    )
    cv = CVDocument(**{**defaults, **values})
    db.add(cv)
    db.commit()
    return cv.id


def make_job(world, **values) -> int:
    db = world["test_db"]
    defaults = dict(
        organization_id=world["a"],
        job_title="Platform Engineer",
        company_name="Acme",
        original_description="Run infrastructure with Go and Kubernetes. " * 3,
        processing_status="extraction_failed",
        processing_failure_reason="provider_timeout",
        processing_attempts=1,
        visibility_status="draft",
    )
    job = JobDescription(**{**defaults, **values})
    db.add(job)
    db.commit()
    return job.id


def retry_cv(client, world, cv_id, who="cal"):
    return client.post(f"/api/v1/candidates/me/cvs/{cv_id}/retry", headers=world[who])


def retry_job(client, world, job_id, who="ada", org="a"):
    return client.post(
        f"/api/v1/job-descriptions/{job_id}/retry-extraction",
        headers=world[who],
        params={"organization_id": world[org]},
    )


def history(world, **where):
    db = world["test_db"]
    db.expire_all()
    column = ExtractionAttempt.cv_document_id if "cv" in where else ExtractionAttempt.job_description_id
    return db.scalars(
        select(ExtractionAttempt).where(column == list(where.values())[0]).order_by(ExtractionAttempt.id)
    ).all()


def usage(world):
    return world["test_db"].scalar(select(func.count()).select_from(AIUsageEvent))


# ---------------------------------------------------------------- CVs


def test_ai_failure_retry_succeeds_and_keeps_approved_data(client, world, ai):
    earlier_approved = {"skills": ["Excel"]}
    cv_id = make_cv(world, approved_data=earlier_approved)
    r = retry_cv(client, world, cv_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["processing_status"] == "processed"
    assert body["processing_failure_reason"] is None
    # The extraction plus its review block (app/services/ai_safety.py).
    review = body["extracted_data"].pop("_review")
    assert body["extracted_data"] == EXTRACTED and review["policy_version"] == "ai-safety-v1"
    assert body["approved_data"] == earlier_approved  # never overwritten
    assert body["review_status"] == "pending_review"
    [row] = history(world, cv=cv_id)
    assert (row.trigger, row.outcome, row.failure_reason, row.attempt) == ("retry", "processed", None, 2)
    assert row.requested_by_user_id is not None
    assert usage(world) == 1 and ai["cv"] == 1


def test_retry_that_fails_again_records_the_reason(client, world, ai):
    ai["fail"] = True
    cv_id = make_cv(world)
    r = retry_cv(client, world, cv_id)
    assert r.status_code == 200
    assert r.json()["processing_status"] == "extraction_failed"
    assert r.json()["processing_failure_reason"] == "provider_unreachable"
    assert r.json()["extracted_data"] is None
    [row] = history(world, cv=cv_id)
    assert (row.outcome, row.failure_reason) == ("extraction_failed", "provider_unreachable")


def test_text_stage_failure_retries_from_the_file(client, world, ai):
    cv_id = make_cv(world, extracted_text=None)
    db = world["test_db"]
    cv = db.get(CVDocument, cv_id)
    cv.processing_status, cv.processing_failure_reason = "failed", "parse_timeout"
    db.commit()
    r = retry_cv(client, world, cv_id)
    assert r.json()["processing_status"] == "processed"
    db.expire_all()
    assert db.get(CVDocument, cv_id).extracted_text == "Cal Candidate. SQL and Python."


@pytest.mark.parametrize("reason", sorted(extraction_retry.PERMANENT_REASONS))
def test_permanent_failures_are_not_retried(client, world, ai, reason):
    cv_id = make_cv(world, processing_failure_reason=reason)
    r = retry_cv(client, world, cv_id)
    assert r.status_code == 409
    assert "Trying again will not help" in r.json()["detail"] or "Trying again will not help" in r.text
    assert ai["cv"] == 0 and usage(world) == 0 and history(world, cv=cv_id) == []


@pytest.mark.parametrize(
    "values",
    [
        {"processing_status": "processed", "processing_failure_reason": None},
        {"processing_status": "text_extracted", "processing_failure_reason": None},
        {"review_status": "approved"},
    ],
)
def test_only_failed_unapproved_cvs_can_be_retried(client, world, ai, values):
    cv_id = make_cv(world)
    db = world["test_db"]
    cv = db.get(CVDocument, cv_id)
    for key, value in values.items():
        setattr(cv, key, value)
    db.commit()
    assert retry_cv(client, world, cv_id).status_code == 409
    assert ai["cv"] == 0 and usage(world) == 0


def test_retry_limit(client, world, ai):
    ai["fail"] = True
    cv_id = make_cv(world)
    for _ in range(extraction_retry.MAX_RETRIES):
        assert retry_cv(client, world, cv_id).status_code == 200
    refused = retry_cv(client, world, cv_id)
    assert refused.status_code == 409 and "retried 3 times" in refused.text
    assert ai["cv"] == extraction_retry.MAX_RETRIES
    status = client.get(f"/api/v1/candidates/me/cvs/{cv_id}/extraction", headers=world["cal"]).json()
    assert status["can_retry"] is False and status["blocked_reason"] == "retry_limit_reached"
    assert status["retries_used"] == 3 and len(status["attempts"]) == 3


def test_cooldown_between_attempts(client, world, ai, monkeypatch):
    monkeypatch.setattr(extraction_retry, "COOLDOWN", timedelta(seconds=60))
    ai["fail"] = True
    cv_id = make_cv(world)
    assert retry_cv(client, world, cv_id).status_code == 200
    again = retry_cv(client, world, cv_id)
    assert again.status_code == 429
    assert 1 <= int(again.headers["retry-after"]) <= 60
    assert ai["cv"] == 1


def test_cooldown_comes_from_settings(client, world, ai, monkeypatch):
    monkeypatch.setattr(extraction_retry, "COOLDOWN", None)
    monkeypatch.setattr(settings, "EXTRACTION_RETRY_COOLDOWN_SECONDS", 0)
    ai["fail"] = True
    cv_id = make_cv(world)
    assert retry_cv(client, world, cv_id).status_code == 200
    assert retry_cv(client, world, cv_id).status_code == 200  # no wait configured
    monkeypatch.setattr(settings, "EXTRACTION_RETRY_COOLDOWN_SECONDS", 120)
    refused = retry_cv(client, world, cv_id)
    assert refused.status_code == 429 and 60 < int(refused.headers["retry-after"]) <= 120


def test_no_ai_configured_refuses_without_claiming(client, world, ai, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    cv_id = make_cv(world)
    r = retry_cv(client, world, cv_id)
    assert r.status_code == 503
    db = world["test_db"]
    db.expire_all()
    cv = db.get(CVDocument, cv_id)
    assert (cv.processing_status, cv.processing_attempts, cv.processing_token) == ("extraction_failed", 1, None)


def test_concurrent_retry_runs_once_and_refunds_the_loser(client, world, ai):
    cv_id = make_cv(world)
    db = world["test_db"]
    # Another request has just claimed it (same as winning the race).
    db.get(CVDocument, cv_id).processing_token = "someone-else"
    db.commit()
    r = retry_cv(client, world, cv_id)
    assert r.status_code == 409 and "already being processed" in r.text
    assert usage(world) == 0 and ai["cv"] == 0


def test_another_candidate_cannot_retry_or_read_history(client, world, ai):
    cv_id = make_cv(world)
    assert retry_cv(client, world, cv_id, who="dee").status_code == 404
    assert client.get(f"/api/v1/candidates/me/cvs/{cv_id}/extraction", headers=world["dee"]).status_code == 404
    assert ai["cv"] == 0


def test_automatic_failures_record_reason_and_history(world, ai):
    """The upload path (not a retry) also stores the reason and history."""
    ai["fail"] = True
    cv_id = make_cv(world, processing_status="text_extracted", processing_failure_reason=None)
    db = world["test_db"]
    db.get(CVDocument, cv_id).processing_token = "tok"
    db.commit()
    cv_processing.run_cv_ai_extraction(db, cv_id, "tok", "text", candidate_id=world["cal_id"])
    [row] = history(world, cv=cv_id)
    assert (row.trigger, row.outcome, row.failure_reason) == ("automatic", "extraction_failed", "provider_unreachable")


def test_recovery_final_failure_is_recorded(world, monkeypatch):
    db = world["test_db"]
    cv_id = make_cv(
        world,
        processing_status="text_extracted",
        processing_failure_reason=None,
        processing_token="abandoned",
        processing_started_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    cv = db.get(CVDocument, cv_id)
    cv.processing_attempts = settings.PROCESSING_MAX_ATTEMPTS
    db.commit()
    recovery.run_recovery_pass(session_factory=sessionmaker(bind=db.get_bind()))
    db.expire_all()
    cv = db.get(CVDocument, cv_id)
    assert (cv.processing_status, cv.processing_failure_reason) == ("extraction_failed", "processing_interrupted")
    [row] = history(world, cv=cv_id)
    assert row.failure_reason == "processing_interrupted"


# ---------------------------------------------------------------- jobs


def test_job_retry_succeeds_and_stays_draft(client, world, ai):
    job_id = make_job(world)
    r = retry_job(client, world, job_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["processing_status"], body["visibility_status"]) == ("processed", "draft")
    review = body["extracted_data"].pop("_review")
    assert body["extracted_data"] == JOB_EXTRACTED and body["processing_failure_reason"] is None
    assert review["policy_version"] == "ai-safety-v1"
    [row] = history(world, job=job_id)
    assert (row.trigger, row.outcome) == ("retry", "processed")


def test_recruiters_of_the_organisation_can_retry(client, world, ai):
    assert retry_job(client, world, make_job(world), who="rex").status_code == 200


def test_other_organisations_cannot_retry_or_see_history(client, world, ai):
    job_id = make_job(world)
    assert retry_job(client, world, job_id, who="bob", org="b").status_code == 404
    status = client.get(
        f"/api/v1/job-descriptions/{job_id}/extraction", headers=world["bob"], params={"organization_id": world["b"]}
    )
    assert status.status_code == 404
    assert ai["job"] == 0


def test_archived_or_processed_jobs_are_not_retried(client, world, ai):
    archived = make_job(world, visibility_status="archived")
    processed = make_job(world)
    db = world["test_db"]
    db.get(JobDescription, processed).processing_status = "processed"
    db.commit()
    assert retry_job(client, world, archived).status_code == 409
    assert retry_job(client, world, processed).status_code == 409
    assert ai["job"] == 0


def test_job_edit_clears_the_failure_reason(client, world, ai):
    job_id = make_job(world)
    r = client.patch(
        f"/api/v1/job-descriptions/{job_id}",
        headers=world["ada"],
        params={"organization_id": world["a"]},
        json={"original_description": "A new description that is long enough to be accepted by the API."},
    )
    assert r.status_code == 200
    assert r.json()["processing_failure_reason"] is None
