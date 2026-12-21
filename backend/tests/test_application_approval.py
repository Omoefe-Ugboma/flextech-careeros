"""
Candidate approval of application content (milestone 3, phase 3.3):
POST /api/v1/job-applications/{id}/approve, including acknowledgement
of job changes. The AI is faked: no network, no paid calls. All data
is synthetic.
"""

import copy
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, OperationalError

from app.models import JobApplication, JobApplicationApproval, JobDescription
from app.services.job_application import approval as approval_service
from app.services.job_application.snapshots import build_job_snapshot, canonical_hash

from test_application_editing import LETTER, edit, generated  # noqa: F401  (fixture)
from test_application_generation import (  # noqa: F401  (fixtures)
    MARKER,
    application,
    fake_ai,
    generate,
    state,
)
from test_job_applications import (  # noqa: F401  (fixtures)
    ENDPOINT,
    events_for,
    job_seeker,
    make_candidate,
    make_cv,
)


OTHER_HASH = "0" * 64


def approve(client, headers, application_id, version, content_hash, ack=None):
    body = {"content_version": version, "content_hash": content_hash}
    if ack is not None:
        body["acknowledged_job_hash"] = ack
    return client.post(f"{ENDPOINT}/{application_id}/approve", headers=headers, json=body)


def approve_body(client, headers, body, ack=None):
    """Approve exactly what ``body`` (an application response) shows."""

    return approve(
        client,
        headers,
        body["id"],
        body["content_version"],
        body["content_hash"],
        ack=ack if ack is not None else body.get("live_job_hash"),
    )


def approvals_for(db, application_id):
    return db.scalars(
        select(JobApplicationApproval)
        .where(JobApplicationApproval.application_id == application_id)
        .order_by(JobApplicationApproval.id)
    ).all()


def snapshot_of(db, application_id):
    """Everything an approval could change, for 'nothing changed' checks."""

    application = state(db, application_id)
    return (
        application.status,
        application.current_approval_id,
        application.content_version,
        copy.deepcopy(application.content),
        len(approvals_for(db, application_id)),
        len(events_for(db, application_id)),
    )


def assert_refused(response, db, application_id, before, status_code, code):
    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert snapshot_of(db, application_id) == before


def change_job(db, job_id, **fields):
    job = db.get(JobDescription, job_id)
    for name, value in fields.items():
        setattr(job, name, value)
    db.commit()


def read(client, headers, application_id):
    return client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()


# ---------------------------------------------------------------------
# Access and request validation
# ---------------------------------------------------------------------


def test_approve_requires_authentication(client):
    response = client.post(f"{ENDPOINT}/1/approve", json={"content_version": 1, "content_hash": OTHER_HASH})
    assert response.status_code == 401


@pytest.mark.parametrize("role", ["platform_admin", "employer"])
def test_approve_requires_job_seeker_role(client, test_db, generated, authenticated_client, role):
    application_id, _, body = generated
    before = snapshot_of(test_db, application_id)
    _, other_headers = authenticated_client(email=f"{role}@example.com", role=role)

    response = approve_body(client, other_headers, body)

    assert response.status_code == 403
    assert snapshot_of(test_db, application_id) == before


def test_approve_requires_verified_user(client, test_db, job_seeker, generated):
    user, *_ = job_seeker
    application_id, headers, body = generated
    user.is_verified = False
    test_db.commit()

    assert approve_body(client, headers, body).status_code == 403
    assert approvals_for(test_db, application_id) == []


def test_other_users_application_is_not_found(client, test_db, generated, authenticated_client):
    application_id, _, body = generated
    before = snapshot_of(test_db, application_id)
    other_user, other_headers = authenticated_client(email="other@example.com")
    make_cv(test_db, make_candidate(test_db, other_user.id, email="other@example.com"))

    response = approve_body(client, other_headers, body)

    assert response.status_code == 404
    assert LETTER not in response.text
    assert snapshot_of(test_db, application_id) == before


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"content_hash": OTHER_HASH},
        {"content_version": 1},
        {"content_version": -1, "content_hash": OTHER_HASH},
        {"content_version": 1, "content_hash": "abc"},
        {"content_version": 1, "content_hash": "A" * 64},
        {"content_version": 1, "content_hash": "g" * 64},
        {"content_version": 1, "content_hash": OTHER_HASH, "acknowledged_job_hash": "short"},
        {"content_version": 1, "content_hash": OTHER_HASH, "acknowledged_job_hash": 7},
    ],
)
def test_malformed_requests_are_rejected(client, test_db, generated, payload):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    response = client.post(f"{ENDPOINT}/{application_id}/approve", headers=headers, json=payload)

    assert_refused(response, test_db, application_id, before, 422, "validation_error")


# ---------------------------------------------------------------------
# Successful approval
# ---------------------------------------------------------------------


def test_approval_records_the_exact_content(client, test_db, job_seeker, generated, fake_ai):
    user, *_ = job_seeker
    application_id, headers, body = generated

    response = approve_body(client, headers, body)

    assert response.status_code == 200
    approved = response.json()
    assert approved["status"] == "approved"
    assert approved["content"] == body["content"]
    assert approved["content_version"] == 1
    assert approved["content_hash"] == body["content_hash"]

    [record] = approvals_for(test_db, application_id)
    assert approved["current_approval"]["id"] == record.id
    assert approved["current_approval"]["content_version"] == 1
    assert record.application_id == record.application_id_snapshot == application_id
    assert record.actor_user_id == record.actor_user_id_snapshot == user.id
    assert record.content_version == 1
    assert record.approved_content == body["content"]
    assert record.content_hash == canonical_hash(record.approved_content) == body["content_hash"]
    assert record.approved_at is not None

    stored = state(test_db, application_id)
    assert (stored.status, stored.current_approval_id) == ("approved", record.id)
    assert stored.generation_count == 1
    assert len(fake_ai.calls) == 1  # approval makes no AI call

    event = events_for(test_db, application_id)[-1]
    assert event.event_type == "approved"
    assert (event.previous_status, event.new_status) == ("draft", "approved")
    assert event.details == {
        "approval_id": record.id,
        "content_version": 1,
        "content_hash": body["content_hash"],
        "job_changed": False,
    }

    history = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers).json()
    assert [a["id"] for a in history["approvals"]] == [record.id]
    assert history["approvals"][0]["approved_content"] == body["content"]


def test_approved_content_is_a_separate_copy(client, test_db, generated):
    application_id, headers, body = generated
    approve_body(client, headers, body)
    [record] = approvals_for(test_db, application_id)

    stored = state(test_db, application_id)
    changed = copy.deepcopy(stored.content)
    changed["cover_letter"] = "Changed in place."
    stored.content = changed
    test_db.commit()
    test_db.expire_all()

    assert test_db.get(JobApplicationApproval, record.id).approved_content == body["content"]


def test_approval_after_edits_records_the_edited_content(client, test_db, generated):
    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, cover_letter="An edited letter.", ids=["fp2"]).json()

    approved = approve_body(client, headers, edited).json()

    [record] = approvals_for(test_db, application_id)
    assert approved["status"] == "approved"
    assert record.content_version == 2
    assert record.approved_content == edited["content"]
    assert record.approved_content["cover_letter"] == "An edited letter."


def test_approval_with_no_fit_points(client, test_db, generated):
    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, ids=[]).json()

    assert approve_body(client, headers, edited).json()["status"] == "approved"


def test_approval_after_a_failed_regeneration(client, test_db, generated, fake_ai):
    application_id, headers, _ = generated
    fake_ai.error = RuntimeError("synthetic failure")
    failed = generate(client, headers, application_id, 1).json()
    assert failed["processing_status"] == "generation_failed"

    approved = approve_body(client, headers, failed).json()

    assert approved["status"] == "approved"
    assert approved["processing_status"] == "generation_failed"


# ---------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------


def test_repeat_approval_returns_the_existing_approval(client, test_db, generated):
    application_id, headers, body = generated
    first = approve_body(client, headers, body).json()
    before = snapshot_of(test_db, application_id)

    again = approve_body(client, headers, body)

    assert again.status_code == 200
    assert again.json()["current_approval"] == first["current_approval"]
    assert snapshot_of(test_db, application_id) == before
    assert [e.event_type for e in events_for(test_db, application_id)].count("approved") == 1


def test_repeat_approval_with_a_wrong_hash_is_refused(client, test_db, generated):
    application_id, headers, body = generated
    approve_body(client, headers, body)
    before = snapshot_of(test_db, application_id)

    response = approve(client, headers, application_id, 1, OTHER_HASH)

    assert_refused(response, test_db, application_id, before, 409, "content_hash_mismatch")


def test_repeat_approval_after_the_job_changed_keeps_the_existing_approval(client, test_db, job_seeker, generated):
    """The approval already exists; repeating the request returns it
    and creates nothing, even if the job has changed since."""

    _, _, _, _, job = job_seeker
    application_id, headers, body = generated
    approve_body(client, headers, body)
    change_job(test_db, job.id, job_title="Senior Python Developer")
    before = snapshot_of(test_db, application_id)

    response = approve_body(client, headers, body, ack=OTHER_HASH)

    assert response.status_code == 200
    assert snapshot_of(test_db, application_id) == before


# ---------------------------------------------------------------------
# Refusals that change nothing
# ---------------------------------------------------------------------


def test_wrong_content_hash(client, test_db, generated):
    application_id, headers, body = generated
    before = snapshot_of(test_db, application_id)
    other_content = {**body["content"], "cover_letter": "A different letter."}

    for content_hash in (OTHER_HASH, canonical_hash(other_content)):
        response = approve(client, headers, application_id, 1, content_hash)
        assert_refused(response, test_db, application_id, before, 409, "content_hash_mismatch")


def test_stale_content_version(client, test_db, generated):
    application_id, headers, body = generated
    edited = edit(client, headers, application_id, 1, cover_letter="Edited.").json()
    before = snapshot_of(test_db, application_id)

    # The version and hash of the content shown before the edit.
    response = approve_body(client, headers, body)
    assert_refused(response, test_db, application_id, before, 409, "content_version_conflict")

    # The new version with the old hash.
    response = approve(client, headers, application_id, edited["content_version"], body["content_hash"])
    assert_refused(response, test_db, application_id, before, 409, "content_hash_mismatch")


def test_withdrawn_application(client, test_db, generated):
    application_id, headers, body = generated
    client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)
    before = snapshot_of(test_db, application_id)

    response = approve_body(client, headers, body)

    assert_refused(response, test_db, application_id, before, 409, "application_withdrawn")


def test_generation_pending(client, test_db, generated):
    application_id, headers, body = generated
    test_db.get(JobApplication, application_id).processing_status = "pending"
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = approve_body(client, headers, body)

    assert_refused(response, test_db, application_id, before, 409, "generation_in_progress")


def test_nothing_generated_yet(client, test_db, application):
    application_id, headers = application
    before = snapshot_of(test_db, application_id)

    response = approve(client, headers, application_id, 0, OTHER_HASH)

    assert_refused(response, test_db, application_id, before, 409, "no_content")


def tamper(db, application_id, change):
    """Change the stored content (as a fault or an out-of-band write
    might) and return its new hash, so the hash check passes."""

    application = state(db, application_id)
    content = copy.deepcopy(application.content)
    change(content)
    application.content = content
    db.commit()
    return canonical_hash(content)


@pytest.mark.parametrize(
    "change, problem",
    [
        (lambda c: c["fit_points"][0]["evidence"][0].update(quote="Rust"), "evidence"),
        (lambda c: c["fit_points"][0]["evidence"][0].update(source_id="skills[9]"), "evidence"),
        (lambda c: c["fit_points"][1].update(evidence=[]), "evidence"),
        (lambda c: c["fit_points"][0]["requirement"].update(text="Leadership"), "requirement"),
        (lambda c: c["fit_points"][0].update(text="Call me on +230 5777 1234."), "statement"),
        (lambda c: c.update(cover_letter="Regards, [Your Name]"), "cover_letter"),
        (lambda c: c.update(cover_letter="   "), "cover_letter"),
        (lambda c: c.update(cover_letter="x" * 5001), "cover_letter"),
        (lambda c: c["fit_points"].append(copy.deepcopy(c["fit_points"][0])), "malformed"),
        (lambda c: c.update(fit_points=7), "malformed"),
    ],
    ids=[
        "quote",
        "source",
        "no-evidence",
        "requirement",
        "statement-phone",
        "letter-placeholder",
        "letter-empty",
        "letter-long",
        "duplicate-id",
        "int-fit-points",
    ],
)
def test_content_that_fails_the_checks_is_refused(client, test_db, generated, log_capture, change, problem):
    application_id, headers, _ = generated
    content_hash = tamper(test_db, application_id, change)
    before = snapshot_of(test_db, application_id)

    response = approve(client, headers, application_id, 1, content_hash)

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")
    [record] = log_capture.find("Saved application content failed re-validation")
    assert record["problem"] == problem
    for text in ("Rust", "Leadership", "5777 1234", "[Your Name]", LETTER):
        assert text not in log_capture.text


def test_changed_cv_snapshot_fails_the_checks(client, test_db, generated):
    application_id, headers, body = generated
    application = state(test_db, application_id)
    snapshot = copy.deepcopy(application.cv_snapshot)
    snapshot["skills"][1] = "Django"
    application.cv_snapshot = snapshot
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = approve_body(client, headers, body)

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")


# ---------------------------------------------------------------------
# Job eligibility
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "job_fields",
    [
        {"visibility_status": "archived"},
        {"visibility_status": "draft"},
        {"processing_status": "extraction_failed"},
        {"extracted_data": None},
        {"extracted_data": {}},
    ],
    ids=["archived", "unpublished", "extraction-failed", "no-extraction", "empty-extraction"],
)
def test_ineligible_job_is_refused_whatever_was_acknowledged(client, test_db, job_seeker, generated, job_fields):
    _, _, _, _, job = job_seeker
    application_id, headers, body = generated
    change_job(test_db, job.id, **job_fields)
    live_hash = canonical_hash(build_job_snapshot(test_db.get(JobDescription, job.id)))
    before = snapshot_of(test_db, application_id)

    for ack in (None, live_hash):
        response = approve(client, headers, application_id, 1, body["content_hash"], ack=ack)
        assert_refused(response, test_db, application_id, before, 409, "job_not_eligible")
        assert response.json()["detail"] == "This job is no longer open for applications."


# ---------------------------------------------------------------------
# Job changes and acknowledgement
# ---------------------------------------------------------------------

JOB_CHANGES = [
    ({"job_title": "Senior Python Developer"}, ["job_title"]),
    ({"company_name": "Example Holdings"}, ["company_name"]),
    ({"location": "Port Louis Office"}, ["location"]),
    ({"original_description": "We need a senior Python developer."}, ["description"]),
    (
        {
            "extracted_data": {
                "required_skills": ["Python", "FastAPI", "Docker"],
                "preferred_skills": [],
                "qualifications": ["Bachelor's degree in Computer Science"],
                "responsibilities": ["Build APIs."],
                "experience_requirement": None,
                "employment_type": None,
            }
        },
        ["requirements"],
    ),
    (
        {
            "extracted_data": {
                "required_skills": ["Python", "FastAPI"],
                "preferred_skills": [],
                "qualifications": ["Bachelor's degree in Computer Science"],
                "responsibilities": ["Build APIs."],
                "experience_requirement": "5 years",
                "employment_type": "Full-time",
            }
        },
        ["requirements"],
    ),
    ({"job_title": "Lead Developer", "location": None}, ["job_title", "location"]),
]


def test_unchanged_job_reports_no_changes(client, generated):
    application_id, headers, _ = generated

    body = read(client, headers, application_id)

    assert body["job_changed_since_preparation"] is False
    assert body["job_changes"] == []
    assert body["live_job_hash"] is None


@pytest.mark.parametrize("fields, groups", JOB_CHANGES)
def test_changed_job_is_reported_by_group(client, test_db, job_seeker, generated, fields, groups):
    _, _, _, _, job = job_seeker
    application_id, headers, _ = generated
    change_job(test_db, job.id, **fields)

    body = read(client, headers, application_id)

    assert body["job_changed_since_preparation"] is True
    assert body["job_changes"] == groups
    assert body["live_job_hash"] == canonical_hash(build_job_snapshot(test_db.get(JobDescription, job.id)))
    # Group names only: the new job text is not in the change fields.
    for value in fields.values():
        if isinstance(value, str):
            assert value not in json.dumps({k: body[k] for k in ("job_changes", "live_job_hash")})


@pytest.mark.parametrize("fields, groups", JOB_CHANGES)
def test_changed_job_must_be_acknowledged(client, test_db, job_seeker, generated, fields, groups):
    _, _, _, _, job = job_seeker
    application_id, headers, body = generated
    change_job(test_db, job.id, **fields)
    current = read(client, headers, application_id)
    before = snapshot_of(test_db, application_id)

    for ack in (None, OTHER_HASH, body["content_hash"]):
        response = approve(client, headers, application_id, 1, body["content_hash"], ack=ack)
        assert_refused(response, test_db, application_id, before, 409, "job_change_not_acknowledged")

    response = approve_body(client, headers, current)

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    [record] = approvals_for(test_db, application_id)
    event = events_for(test_db, application_id)[-1]
    assert event.details == {
        "approval_id": record.id,
        "content_version": 1,
        "content_hash": body["content_hash"],
        "job_changed": True,
        "job_changes": groups,
        "job_change_acknowledged": True,
        "acknowledged_job_hash": current["live_job_hash"],
    }


def test_stale_acknowledgement_is_refused(client, test_db, job_seeker, generated):
    _, _, _, _, job = job_seeker
    application_id, headers, body = generated
    change_job(test_db, job.id, job_title="Senior Python Developer")
    seen = read(client, headers, application_id)

    # The job changes again after the candidate reviewed the first change.
    change_job(test_db, job.id, location="Port Louis Office")
    before = snapshot_of(test_db, application_id)

    response = approve_body(client, headers, seen)
    assert_refused(response, test_db, application_id, before, 409, "job_change_not_acknowledged")

    current = read(client, headers, application_id)
    assert current["job_changes"] == ["job_title", "location"]
    assert approve_body(client, headers, current).status_code == 200


def test_job_changed_back_needs_no_acknowledgement(client, test_db, job_seeker, generated):
    _, _, _, _, job = job_seeker
    application_id, headers, body = generated
    original_title = job.job_title
    change_job(test_db, job.id, job_title="Senior Python Developer")
    change_job(test_db, job.id, job_title=original_title)

    assert read(client, headers, application_id)["job_changes"] == []
    assert approve_body(client, headers, body).status_code == 200


def test_acknowledgement_is_ignored_when_the_job_has_not_changed(client, test_db, generated):
    application_id, headers, body = generated

    response = approve_body(client, headers, body, ack=OTHER_HASH)

    assert response.status_code == 200
    event = events_for(test_db, application_id)[-1]
    assert event.details["job_changed"] is False
    assert "acknowledged_job_hash" not in event.details


# ---------------------------------------------------------------------
# After approval: edits, regeneration, withdrawal
# ---------------------------------------------------------------------


def test_edit_after_approval_requires_a_new_approval(client, test_db, generated):
    application_id, headers, body = generated
    first = approve_body(client, headers, body).json()

    edited = edit(client, headers, application_id, 1, cover_letter="An edited letter.").json()

    assert edited["status"] == "draft"
    assert edited["current_approval"] is None
    [first_record] = approvals_for(test_db, application_id)
    assert first_record.approved_content == body["content"]  # unchanged

    second = approve_body(client, headers, edited).json()

    records = approvals_for(test_db, application_id)
    assert [r.content_version for r in records] == [1, 2]
    assert records[0].approved_content["cover_letter"] == LETTER
    assert records[1].approved_content["cover_letter"] == "An edited letter."
    assert second["current_approval"]["id"] == records[1].id != first["current_approval"]["id"]
    assert [e.event_type for e in events_for(test_db, application_id)][-4:] == [
        "approved",
        "approval_invalidated",
        "content_edited",
        "approved",
    ]


def test_regeneration_after_approval(client, test_db, generated, fake_ai):
    application_id, headers, body = generated
    approve_body(client, headers, body)

    regenerated = generate(client, headers, application_id, 1).json()

    assert regenerated["status"] == "draft"
    assert regenerated["current_approval"] is None
    assert regenerated["content_version"] == 2
    invalidated = [e for e in events_for(test_db, application_id) if e.event_type == "approval_invalidated"]
    assert invalidated[-1].details["reason"] == "regenerated"

    # The old version can no longer be approved; the new one can.
    stale = approve_body(client, headers, body)
    assert stale.status_code == 409
    assert stale.json()["code"] == "content_version_conflict"
    assert approve_body(client, headers, regenerated).json()["status"] == "approved"
    assert [r.content_version for r in approvals_for(test_db, application_id)] == [1, 2]


def test_withdrawal_after_approval_keeps_the_record(client, test_db, generated):
    application_id, headers, body = generated
    approve_body(client, headers, body)

    withdrawn = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers).json()

    assert withdrawn["status"] == "withdrawn"
    assert withdrawn["current_approval"] is None
    [record] = approvals_for(test_db, application_id)
    assert record.approved_content == body["content"]


# ---------------------------------------------------------------------
# Privacy: no content or job text in logs, events or errors
# ---------------------------------------------------------------------


def test_approval_logs_and_events_hold_no_content_or_job_text(client, test_db, job_seeker, generated, log_capture):
    _, _, _, _, job = job_seeker
    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.").json()
    change_job(test_db, job.id, job_title="SECRET-JOB-TITLE", original_description="SECRET-JOB-DESCRIPTION")
    current = read(client, headers, application_id)

    assert approve_body(client, headers, current).status_code == 200

    [record] = log_capture.find("Application approved")
    assert record["application_id"] == application_id
    assert record["job_changed"] is True
    for text in (MARKER, "SECRET-JOB-TITLE", "SECRET-JOB-DESCRIPTION", "Uses Python daily"):
        assert text not in log_capture.text
    for event in events_for(test_db, application_id):
        details = json.dumps(event.details)
        for text in (MARKER, "SECRET-JOB-TITLE", "SECRET-JOB-DESCRIPTION", "Uses Python daily"):
            assert text not in details
    assert edited["content"]["cover_letter"].endswith(f"{MARKER}.")


def test_refusals_never_echo_content(client, test_db, generated):
    application_id, headers, body = generated
    edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.")

    for response in (
        approve_body(client, headers, body),
        approve(client, headers, application_id, 2, OTHER_HASH),
    ):
        assert response.status_code == 409
        assert MARKER not in response.text
        assert LETTER not in response.text


def test_database_failure_is_safe_and_changes_nothing(client, test_db, generated, log_capture, monkeypatch):
    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.").json()
    before = snapshot_of(test_db, application_id)

    def failing_event(*args, **kwargs):
        raise DBAPIError("INSERT INTO job_application_approvals ...", {"approved_content": MARKER}, Exception(MARKER))

    monkeypatch.setattr(approval_service.service, "_record_event", failing_event)

    response = approve_body(client, headers, edited)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not approve application."
    assert snapshot_of(test_db, application_id) == before
    assert test_db.scalar(select(func.count()).select_from(JobApplicationApproval)) == 0
    [record] = log_capture.find("Could not approve application")
    assert record["error_type"] == "DBAPIError"
    assert MARKER not in log_capture.text
    assert MARKER not in response.text
    for logged in log_capture.records():
        assert "exception" not in logged


# ---------------------------------------------------------------------
# Database errors before the commit (deadlock, lock timeout, lost
# connection): rolled back, a fixed 500, logged without text
# ---------------------------------------------------------------------


class FakeDriverError(Exception):
    """Stands in for a driver error: carries a SQLSTATE and a message
    that, like a real database message, can quote data."""

    sqlstate = "40P01"  # deadlock_detected


def database_error(cls=OperationalError):
    return cls(
        "SELECT ... FOR UPDATE",
        {"approved_content": MARKER},
        FakeDriverError(f"deadlock detected DETAIL: {MARKER}"),
    )


FAILURE_POINTS = {
    # Locking the application row (the first statement).
    "application-lock": ("app.services.job_application.service.get_owned_application", None),
    # Locking the job row.
    "job-lock": ("app.services.job_application.approval._lock_live_job", None),
    # Reading the job for the eligibility check.
    "eligibility": ("app.services.job_application.service.ensure_job_open_for_applications", None),
    # Inserting the approval (DBAPIError at flush).
    "insert": ("app.services.job_application.service._record_event", DBAPIError),
}


@pytest.mark.parametrize("point", list(FAILURE_POINTS))
def test_database_error_before_commit_logs_no_content(client, test_db, generated, log_capture, monkeypatch, point):
    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.").json()
    before = snapshot_of(test_db, application_id)
    target, cls = FAILURE_POINTS[point]

    def fail(*args, **kwargs):
        raise database_error(cls or OperationalError)

    monkeypatch.setattr(target, fail)

    response = approve_body(client, headers, edited)

    # A fixed, safe response.
    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert response.json()["detail"] == "Could not approve application."
    assert MARKER not in response.text

    # The whole transaction rolled back: nothing approved or recorded.
    assert snapshot_of(test_db, application_id) == before
    assert approvals_for(test_db, application_id) == []

    # Safe diagnostics only: type, SQLSTATE and identifiers.
    [record] = log_capture.find("Could not approve application")
    assert record["level"] == "ERROR"
    assert record["error_type"] == (cls or OperationalError).__name__
    assert record["sqlstate"] == "40P01"
    assert record["application_id"] == application_id
    # Never the exception text, its parameters, a traceback, or the
    # generic handler (which would log a traceback).
    assert MARKER not in log_capture.text
    assert "deadlock detected" not in log_capture.text
    assert not log_capture.find("Unhandled exception while processing request")
    for logged in log_capture.records():
        assert "exception" not in logged


def test_database_error_reloading_after_commit_logs_no_content(client, test_db, generated, log_capture, monkeypatch):
    """The approval is committed; only reloading it fails. The client
    gets a fixed 500 and a retry returns the committed approval."""

    from sqlalchemy.orm import Session

    application_id, headers, _ = generated
    edited = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.").json()
    real_refresh = Session.refresh

    def failing_refresh(self, instance, *args, **kwargs):
        if isinstance(instance, JobApplication):
            raise database_error()
        return real_refresh(self, instance, *args, **kwargs)

    monkeypatch.setattr(Session, "refresh", failing_refresh)
    response = approve_body(client, headers, edited)
    monkeypatch.setattr(Session, "refresh", real_refresh)

    assert response.status_code == 500
    assert response.json()["detail"] == "The application was approved but could not be loaded. Reload it."
    [record] = log_capture.find("Could not reload approved application")
    assert record["sqlstate"] == "40P01"
    assert MARKER not in log_capture.text
    assert not log_capture.find("Unhandled exception while processing request")

    # Committed exactly once; repeating the request returns it.
    assert len(approvals_for(test_db, application_id)) == 1
    retry = approve_body(client, headers, edited)
    assert retry.status_code == 200
    assert len(approvals_for(test_db, application_id)) == 1
