"""Per-user rolling 24-hour limits on billable AI requests.

Synthetic data only; every AI call is faked. Real concurrency is in
test_ai_usage_postgres.py.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from decimal import Decimal
import pytest
from sqlalchemy import func, select

import app.api.candidates as candidates_api
import app.services.cv.processing as cv_processing
from app.core.config import settings
from app.models import CVDocument, InterviewPreparation
from app.models.ai_usage_event import AIUsageEvent
from app.services import ai_usage
from app.services.career import interview as interview_service

from test_application_generation import (  # noqa: F401  (fixtures)
    application,
    assert_unchanged,
    fake_ai,
    generate,
    state,
)
from test_career_workspace import fake_output, seeker  # noqa: F401  (fixture)
from test_job_applications import job_seeker  # noqa: F401  (fixture)

INTERVIEWS = "/api/v1/interview-preparations"


@pytest.fixture
def ai_configured(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")


def usage_count(db, user_id, operation=None):
    query = select(func.count()).select_from(AIUsageEvent).where(AIUsageEvent.user_id == user_id)
    if operation:
        query = query.where(AIUsageEvent.operation == operation)
    return db.scalar(query)


# ------------------------------------------------------------ service


def test_reserve_counts_up_to_the_limit_then_refuses(test_db, authenticated_client, ai_configured, monkeypatch):
    user, _ = authenticated_client(email="limit@example.com")
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_INTERVIEW_PREPARATION", 2)

    for _ in range(2):
        ai_usage.reserve(test_db, user.id, "interview_preparation")
        test_db.commit()

    with pytest.raises(ai_usage.AIUsageLimitReached) as refused:
        ai_usage.reserve(test_db, user.id, "interview_preparation")

    assert refused.value.status_code == 429
    assert refused.value.code == "ai_daily_limit_reached"
    retry_after = int(refused.value.headers["Retry-After"])
    assert 23 * 3600 < retry_after <= 24 * 3600 + 1
    assert "limit of 2 interview preparations" in refused.value.message
    # A refusal records nothing; other operations are counted separately.
    assert usage_count(test_db, user.id) == 2
    ai_usage.reserve(test_db, user.id, "cv_extraction")
    test_db.commit()
    assert usage_count(test_db, user.id, "cv_extraction") == 1


def test_uses_older_than_24_hours_no_longer_count(test_db, authenticated_client, ai_configured, monkeypatch):
    user, _ = authenticated_client(email="window@example.com")
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_CV_EXTRACTION", 1)
    now = datetime.now(timezone.utc)
    test_db.add(
        AIUsageEvent(user_id=user.id, operation="cv_extraction", created_at=now - timedelta(hours=24, minutes=1))
    )
    test_db.commit()

    ai_usage.reserve(test_db, user.id, "cv_extraction")  # the old use is outside the window
    test_db.commit()

    with pytest.raises(ai_usage.AIUsageLimitReached) as refused:
        ai_usage.reserve(test_db, user.id, "cv_extraction")
    # The unit taken just now frees up in about 24 hours.
    assert int(refused.value.headers["Retry-After"]) > 23 * 3600


def test_limits_are_per_user(test_db, authenticated_client, ai_configured, monkeypatch):
    first, _ = authenticated_client(email="first@example.com")
    second, _ = authenticated_client(email="second@example.com")
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_APPLICATION_GENERATION", 1)

    ai_usage.reserve(test_db, first.id, "application_generation")
    test_db.commit()
    ai_usage.reserve(test_db, second.id, "application_generation")
    test_db.commit()
    with pytest.raises(ai_usage.AIUsageLimitReached):
        ai_usage.reserve(test_db, first.id, "application_generation")


def test_limit_zero_turns_the_operation_off(test_db, authenticated_client, ai_configured, monkeypatch):
    user, _ = authenticated_client(email="off@example.com")
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_JOB_DESCRIPTION_EXTRACTION", 0)
    with pytest.raises(ai_usage.AIUsageLimitReached):
        ai_usage.reserve(test_db, user.id, "job_description_extraction")
    assert usage_count(test_db, user.id) == 0


def test_nothing_is_counted_while_ai_is_not_configured(test_db, authenticated_client, monkeypatch):
    user, _ = authenticated_client(email="nokey@example.com")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_CV_EXTRACTION", 1)
    for _ in range(3):
        ai_usage.reserve(test_db, user.id, "cv_extraction")
    assert usage_count(test_db, user.id) == 0


def test_unknown_operation_is_a_programming_error(test_db, authenticated_client, ai_configured):
    user, _ = authenticated_client(email="unknown@example.com")
    with pytest.raises(ValueError):
        ai_usage.reserve(test_db, user.id, "cv_processing")


def test_every_billable_operation_has_a_configured_limit():
    from app.models.ai_usage_event import AI_USAGE_OPERATIONS

    for operation in AI_USAGE_OPERATIONS:
        assert ai_usage.limit_for(operation) > 0


# ------------------------------------------------- interview preparation


def test_interview_preparation_limit(client, test_db, seeker, ai_configured, monkeypatch):
    user, headers, _, _, job = seeker
    calls = []

    def fake_generate(cv_input, job_input):
        calls.append(1)
        return fake_output([])

    monkeypatch.setattr(interview_service, "generate_questions", fake_generate)
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_INTERVIEW_PREPARATION", 2)

    for _ in range(2):
        assert client.post(INTERVIEWS, json={"job_description_id": job.id}, headers=headers).status_code == 201

    refused = client.post(INTERVIEWS, json={"job_description_id": job.id}, headers=headers)
    assert refused.status_code == 429
    assert refused.json()["code"] == "ai_daily_limit_reached"
    assert "Retry-After" in refused.headers
    assert len(calls) == 2  # the refused request made no AI call
    # Deleting a preparation does not give the unit back.
    first_id = client.get(INTERVIEWS, headers=headers).json()[0]["id"]
    assert client.delete(f"{INTERVIEWS}/{first_id}", headers=headers).status_code == 204
    assert client.post(INTERVIEWS, json={"job_description_id": job.id}, headers=headers).status_code == 429


def test_failed_ai_call_still_counts_but_refused_checks_do_not(client, test_db, seeker, ai_configured, monkeypatch):
    user, headers, _, _, job = seeker

    def failing_generate(cv_input, job_input):
        raise TimeoutError("provider timed out")

    monkeypatch.setattr(interview_service, "generate_questions", failing_generate)

    # Refused by the request's own checks (no such job): not counted.
    assert client.post(INTERVIEWS, json={"job_description_id": 999999}, headers=headers).status_code == 404
    assert usage_count(test_db, user.id) == 0

    # The AI call was attempted (and may be billed): counted.
    failed = client.post(INTERVIEWS, json={"job_description_id": job.id}, headers=headers)
    assert failed.status_code >= 500
    assert usage_count(test_db, user.id, "interview_preparation") == 1
    assert test_db.scalar(select(func.count()).select_from(InterviewPreparation)) == 0


# ------------------------------------------------- application generation


def test_generation_limit_applies_across_applications(client, test_db, application, fake_ai, monkeypatch):
    application_id, headers = application
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_APPLICATION_GENERATION", 0)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 429
    assert response.json()["code"] == "ai_daily_limit_reached"
    assert fake_ai.calls == []
    # Refused before the claim: no generation used, no event, no claim.
    assert_unchanged(test_db, application_id)


def test_generation_reservation_commits_with_the_claim(client, test_db, job_seeker, application, fake_ai, monkeypatch):
    user = job_seeker[0]
    application_id, headers = application
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_APPLICATION_GENERATION", 1)

    assert generate(client, headers, application_id, 0).status_code == 200
    assert usage_count(test_db, user.id, "application_generation") == 1
    version = state(test_db, application_id).content_version

    refused = generate(client, headers, application_id, version)
    assert refused.status_code == 429
    assert state(test_db, application_id).generation_count == 1
    assert len(fake_ai.calls) == 1


def test_a_refused_generation_check_is_not_counted(client, test_db, job_seeker, application, fake_ai):
    user = job_seeker[0]
    application_id, headers = application
    stale = generate(client, headers, application_id, 7)  # wrong content version
    assert stale.status_code == 409
    assert usage_count(test_db, user.id) == 0


# ------------------------------------------------------------- CV upload


def test_cv_upload_limit_removes_the_saved_file(
    client, test_db, authenticated_client, ai_configured, monkeypatch, tmp_path
):
    user, headers = authenticated_client(email="uploader@example.com")
    candidate_id = client.post(
        "/api/v1/candidates", json={"full_name": "Upload Limit", "email": "uploader@example.com"}, headers=headers
    ).json()["id"]
    saved = []

    def fake_save(file):
        path = tmp_path / f"cv-{len(saved)}.pdf"
        path.write_bytes(b"synthetic")
        saved.append(path)
        return {
            "original_filename": "cv.pdf",
            "stored_filename": path.name,
            "file_path": str(path),
            "file_type": "pdf",
            "file_size": 9,
        }

    monkeypatch.setattr(candidates_api, "save_cv_file", fake_save)
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: "Synthetic CV text")
    monkeypatch.setattr(
        cv_processing, "extract_candidate_information", lambda text: SimpleNamespace(model_dump=lambda mode: {})
    )
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_CV_EXTRACTION", 1)

    upload = lambda: client.post(  # noqa: E731
        f"/api/v1/candidates/{candidate_id}/cv",
        data={"data_acknowledgement": "synthetic_data"},
        files={"file": ("cv.pdf", b"synthetic", "application/pdf")},
        headers=headers,
    )
    assert upload().status_code == 201
    refused = upload()

    assert refused.status_code == 429
    assert refused.json()["code"] == "ai_daily_limit_reached"
    assert test_db.scalar(select(func.count()).select_from(CVDocument)) == 1
    assert saved[0].exists() and not saved[1].exists()
    assert usage_count(test_db, user.id, "cv_extraction") == 1

    # The application-wide spending limit leaves nothing behind either.
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_CV_EXTRACTION", 9)
    monkeypatch.setattr(settings, "AI_DAILY_BUDGET_USD", Decimal(0))
    refused = upload()
    assert (refused.status_code, refused.json()["code"]) == (503, "ai_budget_reached")
    assert test_db.scalar(select(func.count()).select_from(CVDocument)) == 1
    assert len(saved) == 3 and not saved[2].exists()
    assert usage_count(test_db, user.id, "cv_extraction") == 1
