"""
Candidate editing of application content (milestone 3, phase 3.2):
PUT /api/v1/job-applications/{id}/content. The AI is faked: no
network, no paid calls. All data is synthetic.
"""

import copy
import json

import pytest
from sqlalchemy.exc import DBAPIError

from app.models import JobApplication, JobApplicationApproval
from app.schemas.application_generation import (
    ApplicationGenerationOutput,
    EvidenceReference,
    GeneratedFitPoint,
)
from app.services.job_application import editing
from app.services.job_application.snapshots import canonical_hash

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


LETTER = "Dear Example Company hiring team, I build APIs with Python."


def four_points():
    """Four fit points, each backed by the synthetic CV and job."""

    def point(statement, requirement_id, source_id, quote):
        return GeneratedFitPoint(
            statement=statement,
            requirement_id=requirement_id,
            evidence=[EvidenceReference(source_id=source_id, quote=quote)],
        )

    return ApplicationGenerationOutput(
        cover_letter=LETTER,
        fit_points=[
            point("Uses Python daily.", "required_skills[0]", "skills[0]", "Python"),
            point("Builds services with FastAPI.", "required_skills[1]", "skills[1]", "FastAPI"),
            point("Studied computer science.", "qualifications[0]", "education[0]", "Computer Science"),
            point(
                "Has built APIs.", "responsibilities[0]", "work_experience[0].responsibilities[0]", "Built REST APIs"
            ),
        ],
    )


@pytest.fixture
def generated(client, application, fake_ai):
    """An application generated once with four fit points (fp1-fp4),
    at content_version 1. Returns (application_id, headers, body)."""

    application_id, headers = application
    fake_ai.output = four_points()
    body = generate(client, headers, application_id, 0).json()
    assert [p["id"] for p in body["content"]["fit_points"]] == ["fp1", "fp2", "fp3", "fp4"]
    return application_id, headers, body


def edit(client, headers, application_id, version, cover_letter=LETTER, ids=("fp1", "fp2", "fp3", "fp4"), **extra):
    return client.put(
        f"{ENDPOINT}/{application_id}/content",
        headers=headers,
        json={"content_version": version, "cover_letter": cover_letter, "fit_point_ids": list(ids), **extra},
    )


def approve_current(db, application_id, user_id):
    """Approve the current content (approval itself is phase 3.3)."""

    application = state(db, application_id)
    approval = JobApplicationApproval(
        application_id=application.id,
        actor_user_id=user_id,
        application_id_snapshot=application.id,
        actor_user_id_snapshot=user_id,
        content_version=application.content_version,
        approved_content=copy.deepcopy(application.content),
        content_hash=canonical_hash(application.content),
    )
    db.add(approval)
    db.flush()
    application.status = "approved"
    application.current_approval_id = approval.id
    db.commit()
    return approval


def snapshot_of(db, application_id):
    """Everything an edit could change, for 'nothing changed' checks."""

    application = state(db, application_id)
    return (
        copy.deepcopy(application.content),
        application.content_version,
        application.status,
        application.current_approval_id,
        application.edited_at,
        len(events_for(db, application_id)),
    )


# ---------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------


def test_edit_requires_authentication(client):
    response = client.put(
        f"{ENDPOINT}/1/content", json={"content_version": 1, "cover_letter": "x", "fit_point_ids": []}
    )
    assert response.status_code == 401


@pytest.mark.parametrize("role", ["platform_admin", "employer"])
def test_edit_requires_job_seeker_role(client, test_db, generated, authenticated_client, role):
    application_id, *_ = generated
    before = snapshot_of(test_db, application_id)
    _, other_headers = authenticated_client(email=f"{role}@example.com", role=role)

    assert edit(client, other_headers, application_id, 1).status_code == 403
    assert snapshot_of(test_db, application_id) == before


def test_edit_requires_verified_user(client, test_db, job_seeker, generated):
    user, *_ = job_seeker
    application_id, headers, _ = generated
    user.is_verified = False
    test_db.commit()

    assert edit(client, headers, application_id, 1, cover_letter="Changed.").status_code == 403


def test_other_users_application_is_not_found(client, test_db, generated, authenticated_client):
    application_id, *_ = generated
    before = snapshot_of(test_db, application_id)
    other_user, other_headers = authenticated_client(email="other@example.com")
    make_cv(test_db, make_candidate(test_db, other_user.id, email="other@example.com"))

    response = edit(client, other_headers, application_id, 1, cover_letter="Changed.")

    assert response.status_code == 404
    assert LETTER not in response.text
    assert snapshot_of(test_db, application_id) == before


# ---------------------------------------------------------------------
# Request validation (schema)
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"cover_letter": LETTER, "fit_point_ids": []},
        {"content_version": 1, "fit_point_ids": []},
        {"content_version": 1, "cover_letter": LETTER},
        {"content_version": -1, "cover_letter": LETTER, "fit_point_ids": []},
        {"content_version": 1, "cover_letter": 42, "fit_point_ids": []},
        {"content_version": 1, "cover_letter": "x" * 20_001, "fit_point_ids": []},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": "fp1"},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": [1]},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": [""]},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": ["x" * 21]},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": [None]},
        {"content_version": 1, "cover_letter": LETTER, "fit_point_ids": ["fp1", "fp2", "fp3", "fp4", "fp5", "fp6"]},
    ],
)
def test_malformed_requests_are_rejected(client, test_db, generated, body):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    response = client.put(f"{ENDPOINT}/{application_id}/content", headers=headers, json=body)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert snapshot_of(test_db, application_id) == before


# ---------------------------------------------------------------------
# Successful edits
# ---------------------------------------------------------------------


def test_cover_letter_edit(client, test_db, generated, fake_ai):
    application_id, headers, first = generated

    response = edit(client, headers, application_id, 1, cover_letter="  Dear team, a new letter.  ")

    assert response.status_code == 200
    body = response.json()
    assert body["content"] == {"cover_letter": "Dear team, a new letter.", "fit_points": first["content"]["fit_points"]}
    assert body["content_version"] == 2
    assert body["content_hash"] == canonical_hash(body["content"])
    assert body["status"] == "draft"
    assert body["edited_at"] is not None
    assert body["processing_status"] == "generated"
    assert body["generations_remaining"] == first["generations_remaining"]
    assert body["evidence_sources"] == first["evidence_sources"]

    stored = state(test_db, application_id)
    assert stored.generated_content == first["content"]  # the AI output is kept
    assert stored.generation_count == 1
    assert len(fake_ai.calls) == 1  # no AI call for an edit

    [event] = [e for e in events_for(test_db, application_id) if e.event_type == "content_edited"]
    assert (event.previous_status, event.new_status) == ("draft", "draft")
    assert event.details == {
        "previous_content_version": 1,
        "content_version": 2,
        "fit_points_retained": 4,
        "fit_points_removed": 0,
        "cover_letter_changed": True,
        "approval_invalidated": False,
    }


def test_removing_fit_points_keeps_stored_order_and_exact_content(client, test_db, generated):
    application_id, headers, first = generated
    original = {p["id"]: p for p in first["content"]["fit_points"]}

    # Requested out of order: the stored order is kept.
    body = edit(client, headers, application_id, 1, ids=["fp4", "fp1"]).json()

    assert [p["id"] for p in body["content"]["fit_points"]] == ["fp1", "fp4"]
    assert body["content"]["fit_points"] == [original["fp1"], original["fp4"]]
    assert body["content"]["cover_letter"] == LETTER
    assert set(body["evidence_sources"]) == {"skills[0]", "work_experience[0].responsibilities[0]"}

    [event] = [e for e in events_for(test_db, application_id) if e.event_type == "content_edited"]
    assert event.details["fit_points_retained"] == 2
    assert event.details["fit_points_removed"] == 2
    assert event.details["cover_letter_changed"] is False


def test_removing_one_then_another(client, test_db, generated):
    application_id, headers, _ = generated

    second = edit(client, headers, application_id, 1, ids=["fp1", "fp2", "fp4"]).json()
    third = edit(client, headers, application_id, 2, ids=["fp2", "fp4"]).json()

    assert [p["id"] for p in second["content"]["fit_points"]] == ["fp1", "fp2", "fp4"]
    assert [p["id"] for p in third["content"]["fit_points"]] == ["fp2", "fp4"]
    assert third["content_version"] == 3
    # A removed point cannot be restored by naming it again.
    response = edit(client, headers, application_id, 3, ids=["fp1", "fp2", "fp4"])
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_fit_point_ids"


def test_removing_every_fit_point(client, generated):
    application_id, headers, _ = generated

    body = edit(client, headers, application_id, 1, ids=[]).json()

    assert body["content"]["fit_points"] == []
    assert body["evidence_sources"] == {}


def test_client_supplied_fit_point_content_is_ignored(client, generated):
    application_id, headers, first = generated
    invented = [
        {
            "id": "fp1",
            "text": "Led a team of 50.",
            "requirement": {"id": "required_skills[0]", "text": "Leadership"},
            "evidence": [{"source_id": "skills[0]", "quote": "Rust"}],
        }
    ]

    body = edit(
        client,
        headers,
        application_id,
        1,
        cover_letter="New letter.",
        ids=["fp1"],
        fit_points=invented,
        content={"fit_points": invented},
    ).json()

    assert body["content"]["fit_points"] == [first["content"]["fit_points"][0]]
    assert "Led a team of 50" not in json.dumps(body)


def test_cover_letter_of_exactly_the_maximum_length_is_saved(client, generated):
    application_id, headers, _ = generated
    letter = "Dear team. " + "a" * (5000 - len("Dear team. "))

    response = edit(client, headers, application_id, 1, cover_letter=letter)

    assert response.status_code == 200
    assert len(response.json()["content"]["cover_letter"]) == 5000


def test_edit_after_a_failed_regeneration(client, test_db, generated, fake_ai):
    application_id, headers, first = generated
    fake_ai.error = RuntimeError("synthetic failure")
    failed = generate(client, headers, application_id, 1).json()
    assert failed["processing_status"] == "generation_failed"

    body = edit(client, headers, application_id, 1, cover_letter="Edited after failure.").json()

    assert body["content_version"] == 2
    assert body["processing_status"] == "generation_failed"  # unchanged by editing


def test_generation_after_an_edit_uses_the_new_version(client, test_db, generated, fake_ai):
    application_id, headers, _ = generated
    edit(client, headers, application_id, 1, cover_letter="Edited.")

    stale = generate(client, headers, application_id, 1)
    fresh = generate(client, headers, application_id, 2)

    assert stale.status_code == 409
    assert stale.json()["code"] == "content_version_conflict"
    assert fresh.json()["content_version"] == 3
    assert fresh.json()["content"]["cover_letter"] == LETTER  # replaced by the new output
    assert state(test_db, application_id).edited_at is not None


# ---------------------------------------------------------------------
# Unchanged save
# ---------------------------------------------------------------------


def test_unchanged_save_changes_nothing_and_keeps_the_approval(client, test_db, job_seeker, generated):
    user, *_ = job_seeker
    application_id, headers, first = generated
    approval = approve_current(test_db, application_id, user.id)
    before = snapshot_of(test_db, application_id)

    # Surrounding whitespace is ignored, and the order of the IDs too.
    response = edit(
        client, headers, application_id, 1, cover_letter=f"\n {LETTER} \n", ids=["fp4", "fp3", "fp2", "fp1"]
    )

    assert response.status_code == 200
    body = response.json()
    assert body["content_version"] == 1
    assert body["status"] == "approved"
    assert body["current_approval"]["id"] == approval.id
    assert body["edited_at"] is None
    assert snapshot_of(test_db, application_id) == before


# ---------------------------------------------------------------------
# Refusals that change nothing
# ---------------------------------------------------------------------


def assert_refused(response, test_db, application_id, before, status_code, code):
    assert response.status_code == status_code
    assert response.json()["code"] == code
    assert snapshot_of(test_db, application_id) == before


@pytest.mark.parametrize(
    "ids",
    [["fp9"], ["fp1", "fp5"], ["FP1"], ["fp1 "], ["fp1", "fp1"], ["fp2", "fp3", "fp2"]],
    ids=["unknown", "one-unknown", "case", "whitespace", "duplicate", "duplicate-later"],
)
def test_unknown_or_repeated_fit_point_ids(client, test_db, generated, ids):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.", ids=ids)

    assert_refused(response, test_db, application_id, before, 422, "invalid_fit_point_ids")


@pytest.mark.parametrize("letter", ["", "   ", "\n\t", "x" * 5001, " " + "x" * 5001 + " "])
def test_empty_or_oversized_cover_letter(client, test_db, generated, letter):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter=letter)

    assert_refused(response, test_db, application_id, before, 422, "invalid_cover_letter")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Reach me at [email removed].", "[email removed]"),
        ("Call [phone removed] any time.", "[email removed]"),
        ("Regards, [Your Name]", "square brackets"),
        ("I am excited to join [Company].", "square brackets"),
        ("Dear {{hiring_manager}},", "double braces"),
        ("Email me: alex.private@example.com", "an email address"),
        ("Call me on +230 5777 1234.", "a phone number"),
        ("My number is 5777 1234.", "a phone number"),
    ],
)
def test_unsafe_text_in_the_cover_letter(client, test_db, generated, log_capture, text, expected):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {text}")

    assert_refused(response, test_db, application_id, before, 422, "unsavable_text")
    assert expected in response.json()["detail"]
    # The submitted text is never echoed or logged.
    assert text not in response.text
    assert text not in log_capture.text


def test_stale_content_version(client, test_db, generated):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    for version in (0, 2, 7):
        response = edit(client, headers, application_id, version, cover_letter="Changed.")
        assert_refused(response, test_db, application_id, before, 409, "content_version_conflict")


def test_withdrawn_application(client, test_db, generated):
    application_id, headers, _ = generated
    client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.")

    assert_refused(response, test_db, application_id, before, 409, "application_withdrawn")


def test_generation_pending(client, test_db, generated):
    application_id, headers, _ = generated
    test_db.get(JobApplication, application_id).processing_status = "pending"
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.")

    assert_refused(response, test_db, application_id, before, 409, "generation_in_progress")


def test_nothing_generated_yet(client, test_db, application):
    application_id, headers = application
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 0, cover_letter="Changed.", ids=[])

    assert_refused(response, test_db, application_id, before, 409, "no_content")


def test_first_generation_failed_so_nothing_to_edit(client, test_db, application, fake_ai):
    application_id, headers = application
    fake_ai.error = RuntimeError("synthetic failure")
    generate(client, headers, application_id, 0)
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 0, cover_letter="Changed.", ids=[])

    assert_refused(response, test_db, application_id, before, 409, "no_content")


# ---------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------


def test_edit_invalidates_the_current_approval_and_keeps_the_record(client, test_db, job_seeker, generated):
    user, *_ = job_seeker
    application_id, headers, first = generated
    approval = approve_current(test_db, application_id, user.id)
    record_before = (
        approval.content_version,
        copy.deepcopy(approval.approved_content),
        approval.content_hash,
        approval.approved_at,
    )

    body = edit(client, headers, application_id, 1, ids=["fp1"]).json()

    assert body["status"] == "draft"
    assert body["current_approval"] is None
    assert body["content_version"] == 2

    stored = test_db.get(JobApplicationApproval, approval.id)
    assert (stored.content_version, stored.approved_content, stored.content_hash, stored.approved_at) == record_before
    assert stored.approved_content == first["content"]  # still the approved version

    events = events_for(test_db, application_id)
    assert [e.event_type for e in events][-2:] == ["approval_invalidated", "content_edited"]
    invalidated, edited = events[-2:]
    assert invalidated.details == {"approval_id": approval.id, "reason": "edited", "content_version": 1}
    assert (invalidated.previous_status, invalidated.new_status) == ("approved", "draft")
    assert edited.details["approval_invalidated"] is True
    assert (edited.previous_status, edited.new_status) == ("approved", "draft")


def test_approval_history_is_kept_across_edits(client, test_db, job_seeker, generated):
    user, *_ = job_seeker
    application_id, headers, _ = generated

    first = approve_current(test_db, application_id, user.id)
    edit(client, headers, application_id, 1, cover_letter="Second letter.")
    second = approve_current(test_db, application_id, user.id)
    edit(client, headers, application_id, 2, cover_letter="Third letter.")

    history = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers).json()

    assert [(a["id"], a["content_version"]) for a in history["approvals"]] == [(first.id, 1), (second.id, 2)]
    assert history["approvals"][0]["approved_content"]["cover_letter"] == LETTER
    assert history["approvals"][1]["approved_content"]["cover_letter"] == "Second letter."
    assert [e["event_type"] for e in history["events"]].count("approval_invalidated") == 2


# ---------------------------------------------------------------------
# Re-validation of the stored fit points
# ---------------------------------------------------------------------


def tamper(db, application_id, change):
    application = state(db, application_id)
    content = copy.deepcopy(application.content)
    change(content["fit_points"][0])
    application.content = content
    db.commit()


@pytest.mark.parametrize(
    "change, problem",
    [
        (lambda p: p["evidence"][0].update(quote="Rust"), "evidence"),
        (lambda p: p["evidence"][0].update(source_id="skills[9]"), "evidence"),
        (lambda p: p["evidence"][0].update(quote="Pyth"), "evidence"),
        (lambda p: p.update(evidence=[]), "evidence"),
        (lambda p: p.update(evidence=7), "evidence"),
        (lambda p: p["requirement"].update(text="Leadership"), "requirement"),
        (lambda p: p["requirement"].update(id="required_skills[9]"), "requirement"),
        (lambda p: p.update(text="Reach me at alex.private@example.com."), "statement"),
        (lambda p: p.update(text="x" * 501), "statement"),
        (lambda p: p.update(text=""), "statement"),
    ],
    ids=[
        "quote",
        "source",
        "fragment",
        "no-evidence",
        "evidence-int",
        "requirement-text",
        "requirement-id",
        "statement-email",
        "statement-long",
        "statement-empty",
    ],
)
def test_kept_fit_point_that_fails_the_checks_is_refused(client, test_db, generated, log_capture, change, problem):
    application_id, headers, _ = generated
    tamper(test_db, application_id, change)
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.", ids=["fp1", "fp2"])

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")
    [record] = log_capture.find("Saved application content failed re-validation")
    assert record["problem"] == problem
    assert record["application_id"] == application_id
    for text in ("Rust", "Leadership", "alex.private@example.com", "Uses Python daily"):
        assert text not in log_capture.text


def test_removing_the_failing_point_is_allowed(client, test_db, generated):
    application_id, headers, _ = generated
    tamper(test_db, application_id, lambda p: p["evidence"][0].update(quote="Rust"))

    body = edit(client, headers, application_id, 1, ids=["fp2", "fp3"]).json()

    assert [p["id"] for p in body["content"]["fit_points"]] == ["fp2", "fp3"]


def test_changed_cv_snapshot_fails_the_checks(client, test_db, generated):
    application_id, headers, _ = generated
    application = state(test_db, application_id)
    snapshot = copy.deepcopy(application.cv_snapshot)
    snapshot["skills"][0] = "Go"
    application.cv_snapshot = snapshot
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.", ids=["fp1"])

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")


@pytest.mark.parametrize(
    "content",
    [
        {"cover_letter": LETTER, "fit_points": 5},
        {"cover_letter": LETTER},
        ["not", "a", "dict"],
    ],
    ids=["int-fit-points", "no-fit-points", "list-content"],
)
def test_malformed_stored_content_is_refused(client, test_db, generated, content):
    application_id, headers, _ = generated
    application = state(test_db, application_id)
    application.content = content
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.", ids=[])

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")


def test_malformed_snapshot_is_refused(client, test_db, generated):
    application_id, headers, _ = generated
    application = state(test_db, application_id)
    application.cv_snapshot = {"skills": 7}
    test_db.commit()
    before = snapshot_of(test_db, application_id)

    response = edit(client, headers, application_id, 1, cover_letter="Changed.", ids=["fp1"])

    assert_refused(response, test_db, application_id, before, 409, "content_invalid")


# ---------------------------------------------------------------------
# Privacy: no content in logs, events or error responses
# ---------------------------------------------------------------------


def test_edited_content_is_never_logged_or_put_in_events(client, test_db, generated, log_capture):
    application_id, headers, _ = generated
    letter = f"Dear team. {MARKER}."

    response = edit(client, headers, application_id, 1, cover_letter=letter, ids=["fp2"])

    assert response.status_code == 200
    [record] = log_capture.find("Application content edited")
    assert record["application_id"] == application_id
    assert record["content_version"] == 2
    assert MARKER not in log_capture.text
    for text in ("Builds services with FastAPI", "Uses Python daily", "FastAPI"):
        assert text not in log_capture.text
    for event in events_for(test_db, application_id):
        assert MARKER not in json.dumps(event.details)
        assert "Uses Python daily" not in json.dumps(event.details)


def test_database_failure_is_safe_and_changes_nothing(client, test_db, generated, log_capture, monkeypatch):
    application_id, headers, _ = generated
    before = snapshot_of(test_db, application_id)

    def failing_event(*args, **kwargs):
        raise DBAPIError("INSERT INTO job_application_events ...", {"details": MARKER}, Exception(MARKER))

    monkeypatch.setattr(editing.service, "_record_event", failing_event)

    response = edit(client, headers, application_id, 1, cover_letter=f"Dear team. {MARKER}.")

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not save application content."
    assert snapshot_of(test_db, application_id) == before
    [record] = log_capture.find("Could not save edited application content")
    assert record["error_type"] == "DBAPIError"
    assert MARKER not in log_capture.text
    assert MARKER not in response.text
    for logged in log_capture.records():
        assert "exception" not in logged
