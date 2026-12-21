"""
Job applications, milestone 1: verified access, ownership, eligibility,
snapshots, the one-active-application rule, withdrawal and history.

All data is synthetic. No AI service is called.
"""

import pytest
from sqlalchemy import false, select
from sqlalchemy.exc import DBAPIError, IntegrityError

import app.integrations.openai_client as openai_client
from app.models import (
    Candidate,
    CVDocument,
    JobApplication,
    JobApplicationApproval,
    JobApplicationEvent,
    JobDescription,
)
from app.services.job_application import service
from app.services.job_application.snapshots import canonical_hash


ENDPOINT = "/api/v1/job-applications"

APPROVED_CV_DATA = {
    "full_name": "Alex Sample",
    "email": "alex.sample@example.com",
    "phone": "+230 5555 0000",
    "location": "Port Louis",
    "professional_headline": "Backend Developer",
    "professional_summary": "Builds APIs with Python.",
    "skills": ["Python", "FastAPI", "PostgreSQL"],
    "education": [
        {
            "institution": "Example University",
            "qualification": "BSc",
            "field_of_study": "Computer Science",
        }
    ],
    "work_experience": [
        {
            "job_title": "Developer",
            "company": "Example Ltd",
            "location": "Remote",
            "responsibilities": ["Built REST APIs."],
        }
    ],
    "projects": [],
    "certifications": [],
}

JOB_EXTRACTED = {
    "required_skills": ["Python", "FastAPI"],
    "preferred_skills": [],
    "qualifications": ["Bachelor's degree in Computer Science"],
    "responsibilities": ["Build APIs."],
    "experience_requirement": None,
    "employment_type": None,
}


# ---------------------------------------------------------------------
# Synthetic data
# ---------------------------------------------------------------------

_files = iter(range(1, 10_000))


def make_candidate(db, user_id, email="alex.sample@example.com"):
    candidate = Candidate(user_id=user_id, full_name="Alex Sample", email=email)
    db.add(candidate)
    db.commit()
    return candidate


def make_cv(
    db,
    candidate,
    *,
    active=True,
    processing_status="processed",
    review_status="approved",
    approved_data=APPROVED_CV_DATA,
):
    number = next(_files)
    cv = CVDocument(
        candidate_id=candidate.id,
        is_active=active,
        original_filename=f"cv-{number}.pdf",
        stored_filename=f"stored-cv-{number}.pdf",
        file_path=f"storage/stored-cv-{number}.pdf",
        file_type="pdf",
        file_size=1024,
        processing_status=processing_status,
        review_status=review_status,
        approved_data=approved_data,
    )
    db.add(cv)
    db.commit()
    return cv


def make_job(
    db,
    *,
    title="Python Backend Developer",
    visibility_status="published",
    processing_status="processed",
    extracted_data=JOB_EXTRACTED,
):
    job = JobDescription(
        job_title=title,
        company_name="Example Company",
        location="Remote",
        original_description="We need a Python developer to build FastAPI services.",
        processing_status=processing_status,
        visibility_status=visibility_status,
        extracted_data=extracted_data,
    )
    db.add(job)
    db.commit()
    return job


@pytest.fixture
def job_seeker(test_db, authenticated_client):
    """A verified job seeker with an active approved CV, and a job."""

    user, headers = authenticated_client()
    candidate = make_candidate(test_db, user.id)
    cv = make_cv(test_db, candidate)
    job = make_job(test_db)

    return user, headers, candidate, cv, job


def create(client, headers, job_id, **extra):
    return client.post(ENDPOINT, headers=headers, json={"job_description_id": job_id, **extra})


def events_for(db, application_id):
    return db.scalars(
        select(JobApplicationEvent)
        .where(JobApplicationEvent.application_id == application_id)
        .order_by(JobApplicationEvent.id)
    ).all()


# ---------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------

ALL_REQUESTS = [
    ("post", ENDPOINT, {"job_description_id": 1}),
    ("get", ENDPOINT, None),
    ("get", f"{ENDPOINT}/1", None),
    ("post", f"{ENDPOINT}/1/withdraw", None),
    ("get", f"{ENDPOINT}/1/history", None),
]


@pytest.mark.parametrize("method, url, body", ALL_REQUESTS)
def test_requires_authentication(client, method, url, body):
    response = client.request(method, url, json=body)

    assert response.status_code == 401


@pytest.mark.parametrize("method, url, body", ALL_REQUESTS)
def test_requires_job_seeker_role(client, authenticated_client, method, url, body):
    _, headers = authenticated_client(email="admin@example.com", role="platform_admin")

    response = client.request(method, url, headers=headers, json=body)

    assert response.status_code == 403


@pytest.mark.parametrize("method, url, body", ALL_REQUESTS)
def test_requires_verified_email(client, test_db, job_seeker, method, url, body):
    user, headers, _, _, job = job_seeker
    # The application exists, so a 403 cannot be a 404 in disguise.
    assert create(client, headers, job.id).status_code == 201

    user.is_verified = False
    test_db.commit()

    response = client.request(method, url, headers=headers, json=body)

    assert response.status_code == 403
    assert response.json()["detail"] == ("Please verify your email address before continuing.")
    assert test_db.scalar(select(JobApplication).where(JobApplication.id == 1)).status == "draft"


def test_other_users_application_is_not_found(client, test_db, job_seeker, authenticated_client):
    _, owner_headers, _, _, job = job_seeker
    application_id = create(client, owner_headers, job.id).json()["id"]

    other_user, other_headers = authenticated_client(email="other@example.com")
    make_cv(test_db, make_candidate(test_db, other_user.id, email="other@example.com"))

    for method, url in (
        ("get", f"{ENDPOINT}/{application_id}"),
        ("post", f"{ENDPOINT}/{application_id}/withdraw"),
        ("get", f"{ENDPOINT}/{application_id}/history"),
    ):
        response = client.request(method, url, headers=other_headers)
        assert response.status_code == 404
        assert response.json()["detail"] == "Application not found."

    assert client.get(ENDPOINT, headers=other_headers).json() == []
    assert test_db.get(JobApplication, application_id).status == "draft"


# ---------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------


def test_create_saves_draft_with_snapshots(client, test_db, job_seeker):
    user, headers, candidate, cv, job = job_seeker

    response = create(client, headers, job.id)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "draft"
    assert body["processing_status"] == "not_started"
    assert body["cv_document_id"] == cv.id
    assert body["job_description_id"] == job.id
    assert body["generations_remaining"] == 5
    assert body["content"] is None
    assert body["content_hash"] is None
    assert body["content_version"] == 0
    assert body["current_approval"] is None
    assert body["job_changed_since_preparation"] is False
    assert body["job"] == {
        "job_title": "Python Backend Developer",
        "company_name": "Example Company",
        "location": "Remote",
    }

    # Internal data is never returned.
    for hidden in ("cv_snapshot", "job_snapshot", "processing_token", "processing_attempts", "candidate_id"):
        assert hidden not in body

    application = test_db.get(JobApplication, body["id"])
    assert application.candidate_id == candidate.id

    # The CV snapshot leaves out contact details and employment
    # locations; every other approved field is kept unchanged.
    assert application.cv_snapshot == {
        "full_name": "Alex Sample",
        "professional_headline": "Backend Developer",
        "professional_summary": "Builds APIs with Python.",
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "education": APPROVED_CV_DATA["education"],
        "work_experience": [
            {
                "job_title": "Developer",
                "company": "Example Ltd",
                "responsibilities": ["Built REST APIs."],
            }
        ],
        "projects": [],
        "certifications": [],
    }
    assert application.job_snapshot == {
        "job_title": job.job_title,
        "company_name": job.company_name,
        "location": job.location,
        "original_description": job.original_description,
        "extracted_data": JOB_EXTRACTED,
    }
    assert application.job_snapshot_hash == canonical_hash(application.job_snapshot)

    [event] = events_for(test_db, application.id)
    assert (event.event_type, event.previous_status, event.new_status) == ("created", None, "draft")
    assert event.actor_user_id == user.id
    assert event.application_id_snapshot == application.id
    assert event.details == {"cv_document_id": cv.id, "job_description_id": job.id}


def test_snapshot_leaves_out_every_employment_location(client, test_db, authenticated_client):
    user, headers = authenticated_client()
    approved = {
        **APPROVED_CV_DATA,
        "work_experience": [
            {
                "job_title": "Developer",
                "company": "Example Ltd",
                "location": "Curepipe",
                "start_date": "2021",
                "end_date": "2023",
                "responsibilities": ["Built REST APIs."],
            },
            {
                "job_title": "Junior Developer",
                "company": "Sample Co",
                "location": "Remote",
                "start_date": "2019",
                "end_date": "2021",
                "responsibilities": [],
            },
        ],
    }
    cv = make_cv(test_db, make_candidate(test_db, user.id), approved_data=approved)
    job = make_job(test_db)

    response = create(client, headers, job.id)

    assert response.status_code == 201
    snapshot = test_db.get(JobApplication, response.json()["id"]).cv_snapshot
    assert [set(entry) for entry in snapshot["work_experience"]] == [
        {"job_title", "company", "start_date", "end_date", "responsibilities"}
    ] * 2
    assert [entry["company"] for entry in snapshot["work_experience"]] == [
        "Example Ltd",
        "Sample Co",
    ]
    for private in ("Curepipe", "Port Louis", "alex.sample@example.com", "+230 5555 0000"):
        assert private not in str(snapshot)

    # The approved CV itself is not changed.
    test_db.expire_all()
    assert test_db.get(CVDocument, cv.id).approved_data == approved


def test_create_does_not_call_ai_or_change_cv_and_job(client, test_db, job_seeker, monkeypatch):
    _, headers, _, cv, job = job_seeker

    def no_ai():
        raise AssertionError("No AI call is allowed when creating an application.")

    monkeypatch.setattr(openai_client, "get_openai_client", no_ai)

    cv_before = (cv.approved_data, cv.review_status, cv.processing_status, cv.is_active)
    job_before = (job.original_description, job.extracted_data, job.visibility_status)

    assert create(client, headers, job.id).status_code == 201

    test_db.expire_all()
    cv_after = test_db.get(CVDocument, cv.id)
    job_after = test_db.get(JobDescription, job.id)
    assert (cv_after.approved_data, cv_after.review_status, cv_after.processing_status, cv_after.is_active) == cv_before
    assert (job_after.original_description, job_after.extracted_data, job_after.visibility_status) == job_before


def test_create_ignores_client_supplied_candidate_and_cv(client, test_db, job_seeker, authenticated_client):
    _, headers, candidate, cv, job = job_seeker

    other_user, _ = authenticated_client(email="other@example.com")
    other_candidate = make_candidate(test_db, other_user.id, email="other@example.com")
    other_cv = make_cv(test_db, other_candidate)

    response = create(
        client,
        headers,
        job.id,
        candidate_id=other_candidate.id,
        cv_document_id=other_cv.id,
    )

    assert response.status_code == 201
    application = test_db.get(JobApplication, response.json()["id"])
    assert (application.candidate_id, application.cv_document_id) == (candidate.id, cv.id)


def test_create_requires_candidate_profile(client, test_db, authenticated_client):
    _, headers = authenticated_client()
    job = make_job(test_db)

    response = create(client, headers, job.id)

    assert response.status_code == 404
    assert response.json()["detail"] == "Candidate not found."


def test_create_requires_an_active_cv(client, test_db, authenticated_client):
    user, headers = authenticated_client()
    make_cv(test_db, make_candidate(test_db, user.id), active=False)
    job = make_job(test_db)

    response = create(client, headers, job.id)

    assert response.status_code == 409
    assert response.json()["detail"] == ("Activate an approved CV before preparing an application.")


@pytest.mark.parametrize(
    "cv_fields",
    [
        {"review_status": "pending_review"},
        {"processing_status": "extraction_failed"},
        {"approved_data": None},
        {"approved_data": {}},
    ],
)
def test_create_requires_the_active_cv_to_be_approved_and_processed(client, test_db, authenticated_client, cv_fields):
    user, headers = authenticated_client()
    make_cv(test_db, make_candidate(test_db, user.id), **cv_fields)
    job = make_job(test_db)

    response = create(client, headers, job.id)

    assert response.status_code == 409
    assert test_db.scalar(select(JobApplication)) is None


@pytest.mark.parametrize(
    "job_fields",
    [
        {"visibility_status": "draft"},
        {"visibility_status": "archived"},
        {"processing_status": "pending"},
        {"processing_status": "extraction_failed", "extracted_data": None},
        {"extracted_data": None},
    ],
)
def test_create_requires_published_processed_job(client, test_db, job_seeker, job_fields):
    _, headers, _, _, _ = job_seeker
    job = make_job(test_db, title="Ineligible job", **job_fields)

    response = create(client, headers, job.id)

    assert response.status_code == 409
    assert test_db.scalar(select(JobApplication)) is None


def test_create_rejects_unknown_job(client, job_seeker):
    _, headers, _, _, _ = job_seeker

    response = create(client, headers, 999_999)

    assert response.status_code == 404


def test_create_validates_request(client, job_seeker):
    _, headers, _, _, _ = job_seeker

    assert client.post(ENDPOINT, headers=headers, json={}).status_code == 422
    assert create(client, headers, 0).status_code == 422


@pytest.mark.parametrize("existing_status", ["draft", "approved"])
def test_only_one_active_application_per_job(client, test_db, job_seeker, existing_status):
    _, headers, _, _, job = job_seeker
    first = create(client, headers, job.id).json()
    test_db.get(JobApplication, first["id"]).status = existing_status
    test_db.commit()

    response = create(client, headers, job.id)

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "application_exists"
    assert body["detail"] == "You already have an active application for this job."
    assert body["request_id"]
    assert len(test_db.scalars(select(JobApplication)).all()) == 1


def test_applications_for_different_jobs_are_independent(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    second_job = make_job(test_db, title="Platform Engineer")

    assert create(client, headers, job.id).status_code == 201
    assert create(client, headers, second_job.id).status_code == 201


def test_new_application_allowed_after_withdrawal(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    first_id = create(client, headers, job.id).json()["id"]
    assert client.post(f"{ENDPOINT}/{first_id}/withdraw", headers=headers).status_code == 200

    response = create(client, headers, job.id)

    assert response.status_code == 201
    assert response.json()["id"] != first_id
    assert test_db.get(JobApplication, first_id).status == "withdrawn"


def test_database_index_rejects_a_second_active_application(test_db, job_seeker):
    """The partial unique index itself, without the service pre-check."""

    _, _, candidate, cv, job = job_seeker

    def row(status):
        return JobApplication(
            candidate_id=candidate.id,
            cv_document_id=cv.id,
            job_description_id=job.id,
            status=status,
            cv_snapshot={},
            job_snapshot={},
            job_snapshot_hash="0" * 64,
        )

    # Withdrawn rows are outside the index: any number may exist.
    test_db.add_all([row("withdrawn"), row("withdrawn"), row("draft")])
    test_db.commit()

    test_db.add(row("approved"))
    with pytest.raises(IntegrityError) as exc_info:
        test_db.commit()
    test_db.rollback()

    assert service._is_active_application_violation(exc_info.value)


def make_precheck_miss(monkeypatch):
    """
    Make create_application's duplicate pre-check find nothing, as when
    a concurrent request inserts its application just after the check.
    Only the pre-check's ``select(JobApplication.id)`` is changed; every
    other query in the service runs normally.
    """

    real_select = service.select

    def select_with_missing_precheck(*entities):
        if len(entities) == 1 and entities[0] is JobApplication.id:
            return real_select(*entities).where(false())
        return real_select(*entities)

    monkeypatch.setattr(service, "select", select_with_missing_precheck)


def test_index_violation_after_missed_precheck_is_reported_as_existing(client, test_db, job_seeker, monkeypatch):
    _, headers, _, _, job = job_seeker
    first = create(client, headers, job.id)
    assert first.status_code == 201

    make_precheck_miss(monkeypatch)

    recognised = []
    real_check = service._is_active_application_violation

    def spy(exc):
        recognised.append(real_check(exc))
        return recognised[-1]

    monkeypatch.setattr(service, "_is_active_application_violation", spy)

    response = create(client, headers, job.id)

    # The database index decided, and the service reported it as a
    # duplicate, not as a server error.
    assert recognised == [True]
    assert response.status_code == 409
    assert response.json()["code"] == "application_exists"
    assert response.json()["detail"] == "You already have an active application for this job."

    test_db.expire_all()
    [application] = test_db.scalars(select(JobApplication)).all()
    assert application.id == first.json()["id"]
    [event] = test_db.scalars(select(JobApplicationEvent)).all()
    assert (event.event_type, event.application_id) == ("created", application.id)


def test_failed_event_write_rolls_back_the_application(client, test_db, job_seeker, monkeypatch, log_capture):
    _, headers, _, _, job = job_seeker

    def failing_record_event(*args, **kwargs):
        # The message deliberately contains CV text: it must not leak.
        raise RuntimeError("synthetic failure for Alex Sample, Built REST APIs.")

    monkeypatch.setattr(service, "_record_event", failing_record_event)

    response = create(client, headers, job.id)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not save application."
    assert response.json()["code"] == "internal_error"

    # The application was flushed before the event failed; the rollback
    # removed it, so nothing is left half-written.
    test_db.expire_all()
    assert test_db.scalars(select(JobApplication)).all() == []
    assert test_db.scalars(select(JobApplicationEvent)).all() == []

    [record] = log_capture.find("Could not save job application")
    assert record["error_type"] == "RuntimeError"
    assert "exception" not in record
    for private in ("Alex Sample", "Built REST APIs", "synthetic failure"):
        assert private not in log_capture.text
        assert private not in response.text


def test_failed_save_logs_no_cv_content(client, test_db, job_seeker, monkeypatch, log_capture):
    _, headers, _, _, job = job_seeker

    def failing_commit():
        # SQLAlchemy errors carry the statement parameters in their
        # message, which here would include the CV snapshot.
        raise DBAPIError(
            "INSERT INTO job_applications ...",
            {"cv_snapshot": APPROVED_CV_DATA},
            Exception("synthetic database failure"),
        )

    monkeypatch.setattr(test_db, "commit", failing_commit)

    response = create(client, headers, job.id)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not save application."

    [record] = log_capture.find("Could not save job application")
    assert record["error_type"] == "DBAPIError"
    assert "exception" not in record
    for private in ("Alex Sample", "Built REST APIs", "Builds APIs with Python", "synthetic database failure"):
        assert private not in log_capture.text
        assert private not in response.text


# ---------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------


def test_list_returns_own_applications_newest_first_with_paging(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    jobs = [job, make_job(test_db, title="Second"), make_job(test_db, title="Third")]
    ids = [create(client, headers, j.id).json()["id"] for j in jobs]

    listed = client.get(ENDPOINT, headers=headers).json()

    assert [item["id"] for item in listed] == list(reversed(ids))
    assert listed[0]["job"]["job_title"] == "Third"
    assert set(listed[0]) == {
        "id",
        "job_description_id",
        "status",
        "processing_status",
        "job",
        "current_approval",
        "withdrawn_at",
        "created_at",
        "updated_at",
    }

    page = client.get(ENDPOINT, headers=headers, params={"skip": 1, "limit": 1}).json()
    assert [item["id"] for item in page] == [ids[1]]

    assert client.get(ENDPOINT, headers=headers, params={"limit": 0}).status_code == 422
    assert client.get(ENDPOINT, headers=headers, params={"limit": 101}).status_code == 422


def test_list_is_empty_without_candidate_profile(client, authenticated_client):
    _, headers = authenticated_client()

    response = client.get(ENDPOINT, headers=headers)

    assert response.status_code == 200
    assert response.json() == []


def test_detail_reports_job_changed_after_preparation(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]

    assert client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()["job_changed_since_preparation"] is False

    job.original_description = "We now need a Go developer for platform services."
    test_db.commit()

    body = client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()
    assert body["job_changed_since_preparation"] is True
    # The snapshot, and what the candidate sees, are unchanged.
    assert body["job"]["job_title"] == "Python Backend Developer"
    assert (
        test_db.get(JobApplication, application_id).job_snapshot["original_description"]
        == "We need a Python developer to build FastAPI services."
    )


def test_unknown_application_is_not_found(client, job_seeker):
    _, headers, _, _, _ = job_seeker

    assert client.get(f"{ENDPOINT}/999", headers=headers).status_code == 404


# ---------------------------------------------------------------------
# Withdraw
# ---------------------------------------------------------------------


def test_withdraw_records_status_and_event(client, test_db, job_seeker):
    user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]

    response = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "withdrawn"
    assert body["withdrawn_at"] is not None

    created, withdrawn = events_for(test_db, application_id)
    assert created.event_type == "created"
    assert (withdrawn.event_type, withdrawn.previous_status, withdrawn.new_status) == (
        "withdrawn",
        "draft",
        "withdrawn",
    )
    assert withdrawn.actor_user_id == user.id


def test_withdraw_twice_is_refused(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    response = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "This application has already been withdrawn."
    assert len(events_for(test_db, application_id)) == 2


def test_withdraw_refused_while_generation_is_pending(client, test_db, job_seeker):
    _, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    test_db.get(JobApplication, application_id).processing_status = "pending"
    test_db.commit()

    response = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    assert response.status_code == 409
    assert response.json()["code"] == "generation_in_progress"
    test_db.expire_all()
    assert test_db.get(JobApplication, application_id).status == "draft"
    assert len(events_for(test_db, application_id)) == 1


def add_approval(db, application, user_id):
    """Simulate an approval (approval itself is a later milestone)."""

    content = {"cover_letter": "Synthetic letter.", "fit_points": []}
    approval = JobApplicationApproval(
        application_id=application.id,
        actor_user_id=user_id,
        application_id_snapshot=application.id,
        actor_user_id_snapshot=user_id,
        content_version=1,
        approved_content=content,
        content_hash=canonical_hash(content),
    )
    db.add(approval)
    db.flush()
    application.content = content
    application.content_version = 1
    application.status = "approved"
    application.current_approval_id = approval.id
    db.commit()
    return approval


def test_withdraw_invalidates_current_approval_and_keeps_the_record(client, test_db, job_seeker):
    user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    application = test_db.get(JobApplication, application_id)
    approval = add_approval(test_db, application, user.id)
    approved_before = (approval.approved_content, approval.content_hash, approval.approved_at)

    assert client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()["current_approval"]["id"] == approval.id

    response = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    assert response.status_code == 200
    assert response.json()["current_approval"] is None

    test_db.expire_all()
    assert test_db.get(JobApplication, application_id).current_approval_id is None

    stored = test_db.get(JobApplicationApproval, approval.id)
    assert (stored.approved_content, stored.content_hash, stored.approved_at) == approved_before

    event_types = [e.event_type for e in events_for(test_db, application_id)]
    assert event_types == ["created", "approval_invalidated", "withdrawn"]
    invalidated = events_for(test_db, application_id)[1]
    assert invalidated.details == {
        "approval_id": approval.id,
        "reason": "withdrawn",
        "content_version": 1,
    }
    assert (invalidated.previous_status, invalidated.new_status) == ("approved", "withdrawn")


# ---------------------------------------------------------------------
# History
# ---------------------------------------------------------------------


def test_history_lists_approvals_and_events_in_order(client, test_db, job_seeker):
    user, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]
    approval = add_approval(test_db, test_db.get(JobApplication, application_id), user.id)
    client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    response = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert [a["id"] for a in body["approvals"]] == [approval.id]
    assert body["approvals"][0]["approved_content"] == approval.approved_content
    assert [e["event_type"] for e in body["events"]] == [
        "created",
        "approval_invalidated",
        "withdrawn",
    ]
    assert set(body["events"][0]) == {
        "id",
        "event_type",
        "previous_status",
        "new_status",
        "details",
        "occurred_at",
    }


def test_history_of_new_application(client, job_seeker):
    _, headers, _, _, job = job_seeker
    application_id = create(client, headers, job.id).json()["id"]

    body = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers).json()

    assert body["approvals"] == []
    assert [e["event_type"] for e in body["events"]] == ["created"]
