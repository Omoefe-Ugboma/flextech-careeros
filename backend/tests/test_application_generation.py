"""
Application content generation (milestone 2) through the API, with the
AI replaced by a fake: no network, no paid calls. All data is synthetic.
"""

import httpx2
import openai
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import JobApplication, JobApplicationApproval, JobDescription
from app.schemas.application_generation import (
    ApplicationGenerationOutput,
    EvidenceReference,
    GeneratedFitPoint,
)
from app.services.job_application import ai_generator, generation, service
from app.services.job_application.snapshots import canonical_hash

# Synthetic data and helpers shared with the milestone 1 tests.
from test_job_applications import (  # noqa: F401  (fixtures)
    APPROVED_CV_DATA,
    ENDPOINT,
    add_approval,
    create,
    events_for,
    job_seeker,
    make_candidate,
    make_cv,
    make_job,
)


MARKER = "SENSITIVE-MARKER Alex Sample Built REST APIs"


def good_output():
    return ApplicationGenerationOutput(
        cover_letter="Dear Example Company hiring team, I build APIs with Python.",
        fit_points=[
            GeneratedFitPoint(
                statement="Uses Python in daily work.",
                requirement_id="required_skills[0]",
                evidence=[EvidenceReference(source_id="skills[0]", quote="Python")],
            ),
            GeneratedFitPoint(
                statement="Has built REST APIs with FastAPI.",
                requirement_id="required_skills[1]",
                evidence=[
                    EvidenceReference(source_id="skills[1]", quote="FastAPI"),
                    EvidenceReference(
                        source_id="work_experience[0].responsibilities[0]",
                        quote="built rest APIs",
                    ),
                ],
            ),
            GeneratedFitPoint(
                statement="Led a team of ten engineers.",
                requirement_id="responsibilities[0]",
                evidence=[EvidenceReference(source_id="work_experience[0]", quote="Led a team")],
            ),
        ],
    )


class FakeAI:
    """Stands in for generate_application_content."""

    def __init__(self):
        self.calls = []
        self.output = good_output()
        self.error = None
        self.during_call = None

    def __call__(self, cv_input, job_input):
        self.calls.append((cv_input, job_input))
        if self.during_call:
            self.during_call()
        if self.error:
            raise self.error
        return self.output


@pytest.fixture
def fake_ai(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(generation, "generate_application_content", fake)

    def no_real_client():
        raise AssertionError("The real AI client must never be used in tests.")

    monkeypatch.setattr(ai_generator, "get_openai_client", no_real_client)
    # A key is configured (never used: the AI is faked).
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    return fake


@pytest.fixture
def application(client, job_seeker, fake_ai):
    _, headers, _, _, job = job_seeker
    body = create(client, headers, job.id).json()
    return body["id"], headers


def generate(client, headers, application_id, version):
    return client.post(
        f"{ENDPOINT}/{application_id}/generate",
        headers=headers,
        json={"content_version": version},
    )


def state(db, application_id):
    db.expire_all()
    return db.get(JobApplication, application_id)


# ---------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------


def test_generate_requires_authentication(client):
    assert client.post(f"{ENDPOINT}/1/generate", json={"content_version": 0}).status_code == 401


def test_generate_requires_verified_job_seeker(client, test_db, job_seeker, application, fake_ai):
    user, *_ = job_seeker
    application_id, headers = application
    user.is_verified = False
    test_db.commit()

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 403
    assert fake_ai.calls == []


def test_other_users_application_is_not_found(client, test_db, application, authenticated_client, fake_ai):
    application_id, _ = application
    other_user, other_headers = authenticated_client(email="other@example.com")
    make_cv(test_db, make_candidate(test_db, other_user.id, email="other@example.com"))

    response = generate(client, other_headers, application_id, 0)

    assert response.status_code == 404
    assert fake_ai.calls == []
    assert state(test_db, application_id).generation_count == 0


@pytest.mark.parametrize("role", ["platform_admin", "employer"])
def test_generate_requires_job_seeker_role(client, test_db, application, authenticated_client, fake_ai, role):
    application_id, _ = application
    _, other_headers = authenticated_client(email=f"{role}@example.com", role=role)

    response = generate(client, other_headers, application_id, 0)

    assert response.status_code == 403
    assert fake_ai.calls == []
    assert state(test_db, application_id).generation_count == 0


def test_generate_validates_request(client, application):
    application_id, headers = application

    assert client.post(f"{ENDPOINT}/{application_id}/generate", headers=headers, json={}).status_code == 422
    assert generate(client, headers, application_id, -1).status_code == 422


# ---------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------


def test_generate_saves_only_verified_content(client, test_db, job_seeker, application, fake_ai):
    _, _, _, cv, job = job_seeker
    application_id, headers = application

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 200
    body = response.json()
    assert body["processing_status"] == "generated"
    assert body["status"] == "draft"
    assert body["content_version"] == 1
    assert body["generations_remaining"] == 4
    assert body["content_hash"] == canonical_hash(body["content"])

    content = body["content"]
    assert content["cover_letter"] == good_output().cover_letter
    # The invented "Led a team" point is dropped; requirement texts come
    # from the job snapshot.
    assert [p["text"] for p in content["fit_points"]] == [
        "Uses Python in daily work.",
        "Has built REST APIs with FastAPI.",
    ]
    assert [p["requirement"] for p in content["fit_points"]] == [
        {"id": "required_skills[0]", "text": "Python"},
        {"id": "required_skills[1]", "text": "FastAPI"},
    ]

    application = state(test_db, application_id)
    assert application.generated_content == application.content == content
    assert application.generated_at is not None
    assert application.processing_token is None
    assert application.generation_count == 1
    assert application.processing_attempts == 1

    # The request and its outcome (Phase 3.9): identifiers only.
    events = events_for(test_db, application_id)
    assert [e.event_type for e in events] == [
        "created",
        "generation_requested",
        "generation_completed",
    ]
    assert events[1].details == {"generation_number": 1, "content_version": 0}
    assert events[2].details == {"generation_number": 1, "content_version": 1}
    assert (events[2].previous_status, events[2].new_status) == ("draft", "draft")
    assert len(fake_ai.calls) == 1


def test_every_kept_reference_exists_in_the_stored_snapshots(client, test_db, application, fake_ai):
    from app.services.job_application.evidence import iter_cv_items, iter_job_requirements, normalize

    application_id, headers = application
    content = generate(client, headers, application_id, 0).json()["content"]

    application = state(test_db, application_id)
    cv_items = dict(iter_cv_items(application.cv_snapshot))
    requirements = dict(iter_job_requirements(application.job_snapshot))

    for fit_point in content["fit_points"]:
        assert requirements[fit_point["requirement"]["id"]] == fit_point["requirement"]["text"]
        for evidence in fit_point["evidence"]:
            fields = cv_items[evidence["source_id"]]
            assert any(normalize(evidence["quote"]) in normalize(v) for v in fields.values())


def test_ai_input_excludes_contact_details_locations_and_description(client, test_db, authenticated_client, fake_ai):
    user, headers = authenticated_client()
    approved = {
        **APPROVED_CV_DATA,
        "professional_summary": "Builds APIs. Reach me at alex.private@example.com or +230 5777 1234.",
    }
    make_cv(test_db, make_candidate(test_db, user.id), approved_data=approved)
    job = make_job(test_db)
    application_id = create(client, headers, job.id).json()["id"]
    snapshot_before = dict(state(test_db, application_id).cv_snapshot)

    generate(client, headers, application_id, 0)

    [(cv_input, job_input)] = fake_ai.calls
    sent = repr((cv_input, job_input))
    for private in (
        "alex.private@example.com",
        "+230 5777 1234",
        "alex.sample@example.com",
        "+230 5555 0000",
        "Port Louis",
        "Remote",
        "We need a Python developer",
        "'location'",
        "original_description",
    ):
        assert private not in sent
    assert "[email removed]" in sent and "[phone removed]" in sent
    assert set(job_input) == {"job_title", "company_name", "requirements"}

    # The stored snapshot is not masked or changed.
    assert state(test_db, application_id).cv_snapshot == snapshot_before
    assert "alex.private@example.com" in snapshot_before["professional_summary"]


# ---------------------------------------------------------------------
# Refusals that change nothing
# ---------------------------------------------------------------------


def assert_unchanged(db, application_id, events=1):
    application = state(db, application_id)
    assert application.generation_count == 0
    assert application.processing_status == "not_started"
    assert application.processing_token is None
    assert len(events_for(db, application_id)) == events


def test_missing_ai_key_is_503_and_does_not_count(client, test_db, application, fake_ai, monkeypatch):
    application_id, headers = application
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 503
    # A definite refusal the client can explain: nothing was started.
    assert response.json()["code"] == "ai_not_configured"
    assert "OPENAI_API_KEY" not in response.text
    assert fake_ai.calls == []
    assert_unchanged(test_db, application_id)


@pytest.mark.parametrize(
    "job_fields",
    [
        {"visibility_status": "archived"},
        {"visibility_status": "draft"},
        {"processing_status": "extraction_failed", "extracted_data": None},
    ],
)
def test_job_no_longer_eligible(client, test_db, job_seeker, application, fake_ai, job_fields):
    _, _, _, _, job = job_seeker
    application_id, headers = application
    for name, value in job_fields.items():
        setattr(test_db.get(JobDescription, job.id), name, value)
    test_db.commit()

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 409
    assert response.json()["code"] == "job_not_eligible"
    assert response.json()["detail"] == "This job is no longer open for applications."
    assert fake_ai.calls == []
    assert_unchanged(test_db, application_id)


def test_withdrawn_application_cannot_generate(client, test_db, application, fake_ai):
    application_id, headers = application
    client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 409
    assert response.json()["detail"] == "This application has been withdrawn."
    assert fake_ai.calls == []
    assert_unchanged(test_db, application_id, events=2)


def test_pending_generation_is_refused(client, test_db, application, fake_ai):
    application_id, headers = application
    test_db.get(JobApplication, application_id).processing_status = "pending"
    test_db.commit()

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 409
    assert response.json()["code"] == "generation_in_progress"
    assert fake_ai.calls == []
    assert state(test_db, application_id).generation_count == 0


def test_stale_content_version_is_refused(client, test_db, application, fake_ai):
    application_id, headers = application

    response = generate(client, headers, application_id, 3)

    assert response.status_code == 409
    assert response.json()["code"] == "content_version_conflict"
    assert fake_ai.calls == []
    assert_unchanged(test_db, application_id)


# ---------------------------------------------------------------------
# The limit of five candidate-started generations
# ---------------------------------------------------------------------


def test_at_most_five_generations_and_failures_count(client, test_db, application, fake_ai):
    application_id, headers = application
    version = 0

    for attempt in range(5):
        # Alternate failures and successes: both count.
        fake_ai.error = (
            openai.APIConnectionError(request=httpx2.Request("POST", "https://example.invalid"))
            if attempt % 2
            else None
        )
        body = generate(client, headers, application_id, version).json()
        assert body["generations_remaining"] == 4 - attempt
        version = body["content_version"]

    response = generate(client, headers, application_id, version)

    assert response.status_code == 409
    assert response.json()["code"] == "generation_limit_reached"
    assert len(fake_ai.calls) == 5
    assert state(test_db, application_id).generation_count == 5


# ---------------------------------------------------------------------
# Failure preserves content, version and approval history
# ---------------------------------------------------------------------


def test_first_generation_failure(client, test_db, application, fake_ai):
    application_id, headers = application
    fake_ai.error = openai.APIConnectionError(request=httpx2.Request("POST", "https://example.invalid"))

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 200
    body = response.json()
    assert body["processing_status"] == "generation_failed"
    assert body["status"] == "draft"
    assert body["content"] is None
    assert body["content_version"] == 0
    assert body["generations_remaining"] == 4
    assert state(test_db, application_id).processing_token is None


def test_failed_regeneration_keeps_content_version_and_approvals(client, test_db, job_seeker, application, fake_ai):
    user, *_ = job_seeker
    application_id, headers = application
    first = generate(client, headers, application_id, 0).json()
    assert first["content_version"] == 1

    application_row = state(test_db, application_id)
    approval = add_approval(test_db, application_row, user.id)
    # add_approval stores its own content at version 1; keep the
    # generated content so the comparison below is meaningful.
    application_row.content = first["content"]
    test_db.commit()
    approval_before = (approval.id, approval.approved_content, approval.content_hash, approval.approved_at)

    seen_while_pending = {}

    def look_while_pending():
        # The request has committed its claim; the AI call is running.
        with Session(bind=test_db.get_bind()) as s:
            pending = s.get(JobApplication, application_id)
            seen_while_pending.update(
                processing_status=pending.processing_status,
                status=pending.status,
                current_approval_id=pending.current_approval_id,
            )

    fake_ai.during_call = look_while_pending
    fake_ai.error = RuntimeError("synthetic failure")
    response = generate(client, headers, application_id, 1)

    # The approval stayed valid throughout the pending regeneration ...
    assert seen_while_pending == {
        "processing_status": "pending",
        "status": "approved",
        "current_approval_id": approval.id,
    }

    # ... and after it failed: nothing new was saved.
    body = response.json()
    assert body["processing_status"] == "generation_failed"
    assert body["status"] == "approved"
    assert body["content"] == first["content"]
    assert body["content_version"] == 1
    assert body["current_approval"]["id"] == approval.id
    assert body["generations_remaining"] == 3  # an ordinary failure still counts

    stored = test_db.get(JobApplicationApproval, approval.id)
    assert (stored.id, stored.approved_content, stored.content_hash, stored.approved_at) == approval_before

    events = events_for(test_db, application_id)
    assert [e.event_type for e in events] == [
        "created",
        "generation_requested",
        "generation_completed",
        "generation_requested",
        "generation_failed",
    ]
    requested, failed = events[3], events[4]
    assert (requested.previous_status, requested.new_status) == ("approved", "approved")
    assert failed.details == {"generation_number": 2, "reason": "unexpected_error"}
    assert (failed.previous_status, failed.new_status) == ("approved", "approved")

    history = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers).json()
    assert [a["id"] for a in history["approvals"]] == [approval.id]


def test_successful_regeneration_after_approval(client, test_db, job_seeker, application, fake_ai):
    user, *_ = job_seeker
    application_id, headers = application
    generate(client, headers, application_id, 0)
    approval = add_approval(test_db, state(test_db, application_id), user.id)

    fake_ai.output = ApplicationGenerationOutput(cover_letter="A new letter.", fit_points=[])
    body = generate(client, headers, application_id, 1).json()

    assert body["processing_status"] == "generated"
    assert body["status"] == "draft"
    assert body["content"] == {"cover_letter": "A new letter.", "fit_points": []}
    assert body["content_version"] == 2
    assert body["current_approval"] is None
    assert test_db.get(JobApplicationApproval, approval.id) is not None

    # The approval is invalidated only together with the saved content.
    events = events_for(test_db, application_id)
    assert [e.event_type for e in events][-3:] == [
        "generation_requested",
        "approval_invalidated",
        "generation_completed",
    ]
    invalidated, completed = events[-2], events[-1]
    assert invalidated.details == {"approval_id": approval.id, "reason": "regenerated", "content_version": 1}
    assert (invalidated.previous_status, invalidated.new_status) == ("approved", "draft")
    assert completed.details == {"generation_number": 2, "content_version": 2}
    assert (completed.previous_status, completed.new_status) == ("approved", "draft")


# ---------------------------------------------------------------------
# Token fencing: a stale worker never overwrites
# ---------------------------------------------------------------------


def test_result_of_a_replaced_claim_is_discarded(client, test_db, application, fake_ai):
    application_id, headers = application

    def taken_over():
        # Recovery (or anything else) claims the application while the
        # AI call is running.
        test_db.execute(
            update(JobApplication)
            .where(JobApplication.id == application_id)
            .values(processing_token="newer-owner-token")
        )
        test_db.commit()

    fake_ai.during_call = taken_over

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 200
    body = response.json()
    assert body["processing_status"] == "pending"
    assert body["content"] is None
    assert body["content_version"] == 0
    assert state(test_db, application_id).processing_token == "newer-owner-token"


# ---------------------------------------------------------------------
# Requirement 6: no sensitive text, exception text or tracebacks
# ---------------------------------------------------------------------


def assert_no_leak(log_capture, response):
    assert MARKER not in log_capture.text
    assert MARKER not in response.text
    for record in log_capture.records():
        assert "exception" not in record
        assert "Traceback" not in str(record)


@pytest.mark.parametrize(
    "error",
    [
        openai.APIConnectionError(message=MARKER, request=httpx2.Request("POST", "https://example.invalid")),
        RuntimeError(MARKER),
        ValueError(MARKER),
    ],
    ids=["provider_error", "unexpected_error", "value_error"],
)
def test_ai_failures_log_no_sensitive_text(client, test_db, application, fake_ai, log_capture, error):
    application_id, headers = application
    fake_ai.error = error

    response = generate(client, headers, application_id, 0)

    assert response.json()["processing_status"] == "generation_failed"
    [record] = log_capture.find("Application generation failed")
    assert record["application_id"] == application_id
    assert record["error_type"] == type(error).__name__
    assert_no_leak(log_capture, response)


def test_failure_in_checks_logs_no_sensitive_text(client, test_db, application, fake_ai, log_capture, monkeypatch):
    application_id, headers = application

    def broken_check(*args):
        raise KeyError(MARKER)

    monkeypatch.setattr(generation, "validate_generation", broken_check)

    response = generate(client, headers, application_id, 0)

    assert response.json()["processing_status"] == "generation_failed"
    [record] = log_capture.find("Application generation failed")
    assert record["failure_reason"] == "unexpected_error"
    assert_no_leak(log_capture, response)


def failing_database_write(*args, **kwargs):
    raise DBAPIError("UPDATE job_applications ...", {"content": MARKER}, Exception(MARKER))


def test_database_failure_saving_content_finalises_as_interrupted(
    client, test_db, job_seeker, application, fake_ai, log_capture, monkeypatch
):
    user, *_ = job_seeker
    application_id, headers = application
    monkeypatch.setattr(generation, "_save_success", failing_database_write)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not generate application content."
    [record] = log_capture.find("Could not save generated application content")
    assert record["error_type"] == "DBAPIError"
    assert_no_leak(log_capture, response)
    assert len(fake_ai.calls) == 1

    # The AI answered but nothing was saved: given back, claim released.
    application_row = state(test_db, application_id)
    assert application_row.processing_status == "generation_interrupted"
    assert application_row.processing_token is None
    assert application_row.generation_count == 0
    assert application_row.content is None
    assert application_row.content_version == 0
    interrupted = events_for(test_db, application_id)[-1]
    assert interrupted.event_type == "generation_interrupted"
    assert interrupted.details == {"generation_number": 1, "reason": "save_failed", "refunded": True}
    assert interrupted.actor_user_id == user.id


def test_failed_finalisation_after_save_failure_leaves_the_claim(
    client, test_db, application, fake_ai, log_capture, monkeypatch
):
    application_id, headers = application
    monkeypatch.setattr(generation, "_save_success", failing_database_write)
    monkeypatch.setattr(generation, "finalize_interrupted", failing_database_write)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 500
    [record] = log_capture.find("Could not finalise interrupted generation")
    assert record["error_type"] == "DBAPIError"
    assert_no_leak(log_capture, response)
    # Still claimed and counted: crash recovery finalises it later.
    application_row = state(test_db, application_id)
    assert application_row.processing_status == "pending"
    assert application_row.generation_count == 1


def test_database_failure_recording_an_ai_failure_does_not_refund(
    client, test_db, application, fake_ai, log_capture, monkeypatch
):
    """An ordinary AI failure is never given back by the request path,
    even when recording it fails (the claim is left for recovery)."""

    application_id, headers = application
    fake_ai.error = RuntimeError("synthetic failure")
    monkeypatch.setattr(generation, "_save_failure", failing_database_write)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 500
    assert_no_leak(log_capture, response)
    application_row = state(test_db, application_id)
    assert application_row.processing_status == "pending"
    assert application_row.generation_count == 1
    assert "generation_interrupted" not in [e.event_type for e in events_for(test_db, application_id)]


def test_rollback_on_save_failure_keeps_an_approval(client, test_db, job_seeker, application, fake_ai, monkeypatch):
    user, *_ = job_seeker
    application_id, headers = application
    generate(client, headers, application_id, 0)
    approval = add_approval(test_db, state(test_db, application_id), user.id)
    monkeypatch.setattr(generation, "_save_success", failing_database_write)

    assert generate(client, headers, application_id, 1).status_code == 500

    application_row = state(test_db, application_id)
    assert application_row.processing_status == "generation_interrupted"
    assert application_row.status == "approved"
    assert application_row.current_approval_id == approval.id
    assert application_row.content_version == 1
    assert "approval_invalidated" not in [e.event_type for e in events_for(test_db, application_id)]


def test_failure_while_claiming_changes_nothing(client, test_db, application, fake_ai, log_capture, monkeypatch):
    application_id, headers = application

    def failing_event(*args, **kwargs):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(service, "_record_event", failing_event)

    response = generate(client, headers, application_id, 0)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not generate application content."
    assert fake_ai.calls == []
    assert_unchanged(test_db, application_id)
    [record] = log_capture.find("Application generation request failed")
    assert record["error_type"] == "RuntimeError"
    assert_no_leak(log_capture, response)


def test_successful_generation_logs_counts_not_content(client, application, fake_ai, log_capture):
    application_id, headers = application

    response = generate(client, headers, application_id, 0)

    [record] = log_capture.find("Application content generated")
    assert record["fit_points_kept"] == 2
    assert record["fit_points_dropped"] == 1
    for text in ("Dear Example Company", "Uses Python in daily work", "Led a team"):
        assert text not in log_capture.text
    assert response.status_code == 200


def provider_status_error(cls, status_code, message):
    response = httpx2.Response(
        status_code,
        request=httpx2.Request("POST", "https://example.invalid"),
        headers={"x-request-id": "req_synthetic_123"},
    )
    return cls(message, response=response, body=None)


@pytest.mark.parametrize(
    "cls, status_code, reason, level",
    [
        (openai.RateLimitError, 429, "provider_rate_limited", "WARNING"),
        (openai.InternalServerError, 500, "provider_error", "WARNING"),
    ],
)
def test_provider_status_errors_log_status_and_request_id_only(
    client, application, fake_ai, log_capture, cls, status_code, reason, level
):
    application_id, headers = application
    fake_ai.error = provider_status_error(cls, status_code, MARKER)

    response = generate(client, headers, application_id, 0)

    assert response.json()["processing_status"] == "generation_failed"
    [record] = log_capture.find("Application generation failed")
    assert record["failure_reason"] == reason
    assert record["provider_status_code"] == status_code
    assert record["provider_request_id"] == "req_synthetic_123"
    assert record["level"] == level
    assert_no_leak(log_capture, response)


def test_invalid_structured_output_logs_error_count_only(client, application, fake_ai, log_capture):
    from pydantic import ValidationError

    application_id, headers = application
    try:
        ApplicationGenerationOutput.model_validate({"cover_letter": MARKER, "fit_points": MARKER})
    except ValidationError as exc:
        fake_ai.error = exc

    response = generate(client, headers, application_id, 0)

    assert response.json()["processing_status"] == "generation_failed"
    [record] = log_capture.find("Application generation failed")
    assert record["failure_reason"] == "invalid_ai_response"
    assert record["validation_error_count"] >= 1
    assert_no_leak(log_capture, response)


@pytest.mark.parametrize(
    "letter, category",
    [
        ("Dear team, contact me at [email removed].", "mask_placeholder"),
        ("Dear team. Regards, [Your Name]", "bracket_placeholder"),
        ("Dear {{hiring_manager}},", "brace_placeholder"),
        ("Dear team, email me at invented.person@example.com.", "email_address"),
        ("Dear team, call me on +230 5777 1234.", "phone_number"),
    ],
)
def test_cover_letter_with_unsavable_text_fails_and_keeps_previous_content(
    client, test_db, application, fake_ai, log_capture, letter, category
):
    application_id, headers = application
    first = generate(client, headers, application_id, 0).json()

    fake_ai.output = ApplicationGenerationOutput(cover_letter=letter, fit_points=[])
    response = generate(client, headers, application_id, 1)

    body = response.json()
    assert body["processing_status"] == "generation_failed"
    assert body["content"] == first["content"]
    assert body["content_version"] == 1
    assert body["generations_remaining"] == 3  # a failed generation counts
    [record] = log_capture.find("Application generation failed")
    assert record["failure_reason"] == "invalid_ai_response"
    assert record["rejection_category"] == category
    assert letter not in log_capture.text
    assert letter not in response.text


def test_fit_point_with_invented_contact_details_is_not_saved(client, application, fake_ai, log_capture):
    application_id, headers = application
    fake_ai.output = ApplicationGenerationOutput(
        cover_letter="Dear Example Company hiring team.",
        fit_points=[
            GeneratedFitPoint(
                statement="Uses Python; reach me at invented.person@example.com.",
                requirement_id="required_skills[0]",
                evidence=[EvidenceReference(source_id="skills[0]", quote="Python")],
            ),
        ],
    )

    body = generate(client, headers, application_id, 0).json()

    assert body["processing_status"] == "generated"
    assert body["content"]["fit_points"] == []
    assert "invented.person@example.com" not in str(body)
    [record] = log_capture.find("Application content generated")
    assert record["statements_rejected"] == 1
    assert "invented.person@example.com" not in log_capture.text
