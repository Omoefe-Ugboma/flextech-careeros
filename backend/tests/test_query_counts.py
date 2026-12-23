"""The number of SQL statements must not grow with the data (Phase 5).
Before, the export ran 4 queries per application and the organisation
list 2 to 4 per organisation. Also: the export archive is not held in memory."""

import io
import json
import zipfile
from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import event

from app.models import (
    ApplicationTrackingEvent,
    Candidate,
    CandidateJobMatch,
    CVDocument,
    JobApplication,
    JobApplicationEvent,
    JobDescription,
    SavedJob,
)
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import account_export


@contextmanager
def statements(db):
    seen = []
    listener = lambda conn, cursor, statement, *rest: seen.append(statement)  # noqa: E731
    event.listen(db.get_bind(), "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", listener)


@pytest.fixture
def person(test_db, authenticated_client):
    user, headers = authenticated_client()
    candidate = Candidate(user_id=user.id, full_name="Cal Candidate", email=user.email)
    test_db.add(candidate)
    test_db.flush()
    cv = CVDocument(candidate_id=candidate.id, original_filename="a.pdf", stored_filename="a.pdf", file_path="none",
                    file_type="pdf", file_size=1, processing_status="processed")  # fmt: skip
    test_db.add(cv)
    test_db.commit()
    return user, headers, candidate, cv


def add_applications(db, person, count):
    user, _, candidate, cv = person
    for _ in range(count):
        job = JobDescription(job_title="Role", original_description="x", processing_status="processed")
        db.add(job)
        db.flush()
        job.job_title = f"Role {job.id}"
        application = JobApplication(candidate_id=candidate.id, cv_document_id=cv.id, job_description_id=job.id,
                                     cv_snapshot={}, job_snapshot={}, job_snapshot_hash="0" * 64)  # fmt: skip
        db.add_all(
            [
                application,
                SavedJob(candidate_id=candidate.id, job_description_id=job.id),
                CandidateJobMatch(
                    candidate_id=candidate.id, cv_document_id=cv.id, job_description_id=job.id, match_results={}
                ),
            ]
        )
        db.flush()
        for number in range(2):
            db.add(JobApplicationEvent(application_id=application.id, application_id_snapshot=application.id,
                                       actor_user_id=user.id, actor_user_id_snapshot=user.id,
                                       event_type="created" if number == 0 else "edited", new_status="draft"))  # fmt: skip
        db.add(ApplicationTrackingEvent(application_id=application.id, stage="submitted", occurred_on=date(2026, 1, 2)))
    db.commit()


def test_the_export_is_complete_and_its_queries_do_not_grow(test_db, person):
    user = person[0]
    add_applications(test_db, person, 2)
    with statements(test_db) as few:
        account_export.collect(test_db, user)
    few = len(few)
    add_applications(test_db, person, 10)
    test_db.expire_all()
    with statements(test_db) as many:
        data, _ = account_export.collect(test_db, user)
    assert len(many) <= few + 1  # + 1: the expired user is read again

    assert len(data["applications"]) == len(data["saved_jobs"]) == len(data["job_matches"]) == 12
    for item in data["applications"]:
        assert item["job"] == {"job_title": f"Role {item['job_description_id']}", "organization_name": None}
        assert [e["event_type"] for e in item["events"]] == ["created", "edited"]
        assert {e["application_id"] for e in [*item["events"], *item["tracking"]]} == {item["id"]}
        assert len(item["tracking"]) == 1 and item["approvals"] == []
    assert all(item["job"]["job_title"] == f"Role {item['job_description_id']}" for item in data["saved_jobs"])


def test_a_large_export_is_on_disk_and_arrives_whole(client, test_db, person, monkeypatch):
    _, headers, _, _ = person
    monkeypatch.setattr(account_export, "IN_MEMORY_BYTES", 10)
    made = []
    original = account_export.build_zip
    monkeypatch.setattr(account_export, "build_zip", lambda *a: made.append(original(*a)) or made[-1])
    response = client.get("/api/v1/account/export", headers=headers)
    assert response.status_code == 200
    assert made[0]._rolled and made[0].closed  # was a real file, and is gone
    assert int(response.headers["content-length"]) == len(response.content)
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    assert json.loads(archive.read("data.json"))["candidate_profile"]["full_name"] == "Cal Candidate"


def test_the_organisation_list_queries_do_not_grow(client, test_db, authenticated_client):
    _, headers = authenticated_client(email="platform@example.com", role="platform_admin")

    def add(count):
        for _ in range(count):
            number = test_db.query(Organization).count()
            organization = Organization(name=f"Org {number}", company_email=f"o{number}@example.com", is_active=True,
                                        is_verified=False)  # fmt: skip
            people = [User(email=f"{role}{number}@example.com", full_name=f"{role} {number}", hashed_password="x",
                           is_active=True, is_verified=True) for role in ("first", "second", "staff")]  # fmt: skip
            test_db.add_all([organization, *people])
            test_db.flush()
            for user, role in zip(people, ("company_admin", "company_admin", "recruiter"), strict=True):
                test_db.add(OrganizationMembership(user_id=user.id, organization_id=organization.id, role=role,
                                                   membership_status="pending"))  # fmt: skip
        test_db.commit()

    def fetch():
        test_db.expire_all()
        with statements(test_db) as seen:
            response = client.get("/api/v1/admin/organizations", headers=headers)
        assert response.status_code == 200
        return len(seen), response.json()

    add(2)
    few, _ = fetch()
    add(10)
    many, body = fetch()
    assert many == few
    assert [o["name"] for o in body] == [f"Org {n}" for n in range(12)]
    for number, organization in enumerate(body):
        assert [a["email"] for a in organization["administrators"]] == [
            f"first{number}@example.com",
            f"second{number}@example.com",
        ]
