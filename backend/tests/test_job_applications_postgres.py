"""
Job applications on a real PostgreSQL database: the migration, the
partial unique index under real concurrency, row locking on withdrawal
and the audit-history foreign keys.

Opt-in, like the other PostgreSQL tests: they run only when
TEST_DATABASE_URL names a dedicated database whose name ends in
``_test`` (checked by the shared harness, which rebuilds that schema).
All data is synthetic. No AI service is called.
"""

import threading

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.models import (
    Candidate,
    CVDocument,
    JobApplication,
    JobApplicationEvent,
    JobDescription,
)
from app.models.user_role import UserRole
from app.services.job_application import service

# The safety-checked PostgreSQL harness (fixtures included).
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    make_user,
    pg,
    pg_client,
    pg_engine,
    run_alembic,
)


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

ENDPOINT = "/api/v1/job-applications"
PRE_APPLICATIONS_REVISION = "b5d18e6c3a90"
APPLICATION_TABLES = {
    "job_applications",
    "job_application_approvals",
    "job_application_events",
}


def make_job_seeker_with_job(SessionFactory, email="alex.sample@example.com"):
    """A verified job seeker with an active approved CV, and a
    published, processed job. Returns ids and auth headers."""

    user_id, headers = make_user(SessionFactory, email)

    with SessionFactory() as db:
        db.add(UserRole(user_id=user_id, role="job_seeker"))
        candidate = Candidate(user_id=user_id, full_name="Alex Sample", email=email)
        db.add(candidate)
        db.flush()
        cv = CVDocument(
            candidate_id=candidate.id,
            is_active=True,
            original_filename="cv.pdf",
            stored_filename=f"stored-{candidate.id}.pdf",
            file_path=f"storage/stored-{candidate.id}.pdf",
            file_type="pdf",
            file_size=1024,
            processing_status="processed",
            review_status="approved",
            approved_data={"full_name": "Alex Sample", "email": email, "skills": ["Python"]},
        )
        job = JobDescription(
            job_title="Python Backend Developer",
            company_name="Example Company",
            original_description="We need a Python developer to build FastAPI services.",
            processing_status="processed",
            visibility_status="published",
            extracted_data={"required_skills": ["Python"]},
        )
        db.add_all([cv, job])
        db.commit()
        return user_id, headers, candidate.id, cv.id, job.id


def application_row(candidate_id, cv_id, job_id, status="draft"):
    return JobApplication(
        candidate_id=candidate_id, cv_document_id=cv_id, job_description_id=job_id,
        status=status, cv_snapshot={}, job_snapshot={}, job_snapshot_hash="0" * 64,
    )


# ---------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------

def test_migration_creates_and_removes_application_tables(pg_engine):
    assert APPLICATION_TABLES <= set(inspect(pg_engine).get_table_names())

    run_alembic(pg_engine, command.downgrade, PRE_APPLICATIONS_REVISION)

    remaining = set(inspect(pg_engine).get_table_names())
    assert not APPLICATION_TABLES & remaining
    assert {"candidates", "cv_documents", "job_descriptions"} <= remaining

    run_alembic(pg_engine, command.upgrade, "head")

    assert APPLICATION_TABLES <= set(inspect(pg_engine).get_table_names())


def test_active_application_index_is_partial_and_unique(pg_engine):
    with pg_engine.connect() as connection:
        definition = connection.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE indexname = 'uq_job_applications_one_active_per_candidate_job'"
            )
        ).scalar_one()

    assert definition.startswith("CREATE UNIQUE INDEX")
    assert "(candidate_id, job_description_id)" in definition
    assert "WHERE ((status)::text <> 'withdrawn'::text)" in definition


# ---------------------------------------------------------------------
# One active application per candidate and job
# ---------------------------------------------------------------------

def test_index_allows_withdrawn_rows_and_rejects_a_second_active_one(pg):
    _, _, candidate_id, cv_id, job_id = make_job_seeker_with_job(pg)

    with pg() as db:
        db.add_all([
            application_row(candidate_id, cv_id, job_id, "withdrawn"),
            application_row(candidate_id, cv_id, job_id, "withdrawn"),
            application_row(candidate_id, cv_id, job_id, "draft"),
        ])
        db.commit()

    with pg() as db:
        db.add(application_row(candidate_id, cv_id, job_id, "approved"))
        with pytest.raises(IntegrityError) as exc_info:
            db.commit()

    # PostgreSQL reports the index by name; the service relies on it.
    assert service._is_active_application_violation(exc_info.value)


def test_concurrent_inserts_wait_on_the_index_and_one_fails(pg):
    """The second insert blocks until the first commits, then fails:
    the race the service's pre-check cannot close on its own."""

    _, _, candidate_id, cv_id, job_id = make_job_seeker_with_job(pg)
    outcome = {}

    first = pg()
    first.add(application_row(candidate_id, cv_id, job_id))
    first.flush()  # holds the index entry, uncommitted

    def second_insert():
        with pg() as db:
            db.add(application_row(candidate_id, cv_id, job_id))
            try:
                db.commit()
                outcome["result"] = "committed"
            except IntegrityError as exc:
                outcome["result"] = (
                    "active_violation"
                    if service._is_active_application_violation(exc)
                    else "other_violation"
                )

    thread = threading.Thread(target=second_insert)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive(), "the second insert should wait for the first"

    first.commit()
    first.close()
    thread.join(timeout=10)

    assert outcome["result"] == "active_violation"


def test_concurrent_create_requests_have_exactly_one_winner(pg, pg_client):
    _, headers, _, _, job_id = make_job_seeker_with_job(pg)
    contenders = 6
    barrier = threading.Barrier(contenders)
    responses = []

    def contender():
        with TestClient(app) as client:
            barrier.wait()
            responses.append(
                client.post(ENDPOINT, headers=headers, json={"job_description_id": job_id})
            )

    threads = [threading.Thread(target=contender) for _ in range(contenders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201] + [409] * (contenders - 1)
    assert {
        response.json()["code"] for response in responses if response.status_code == 409
    } == {"application_exists"}

    with pg() as db:
        assert len(db.scalars(select(JobApplication)).all()) == 1
        events = db.scalars(select(JobApplicationEvent)).all()
        assert [event.event_type for event in events] == ["created"]


def test_create_again_after_withdrawal(pg, pg_client):
    _, headers, _, _, job_id = make_job_seeker_with_job(pg)

    with TestClient(app) as client:
        first = client.post(ENDPOINT, headers=headers, json={"job_description_id": job_id})
        assert first.status_code == 201
        withdrawn = client.post(f"{ENDPOINT}/{first.json()['id']}/withdraw", headers=headers)
        assert withdrawn.status_code == 200
        second = client.post(ENDPOINT, headers=headers, json={"job_description_id": job_id})

    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]


# ---------------------------------------------------------------------
# Withdrawal under concurrency
# ---------------------------------------------------------------------

def test_concurrent_withdrawals_succeed_once(pg, pg_client):
    _, headers, _, _, job_id = make_job_seeker_with_job(pg)

    with TestClient(app) as client:
        application_id = client.post(
            ENDPOINT, headers=headers, json={"job_description_id": job_id}
        ).json()["id"]

    contenders = 4
    barrier = threading.Barrier(contenders)
    statuses = []

    def contender():
        with TestClient(app) as client:
            barrier.wait()
            statuses.append(
                client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers).status_code
            )

    threads = [threading.Thread(target=contender) for _ in range(contenders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(statuses) == [200] + [409] * (contenders - 1)

    with pg() as db:
        events = db.scalars(
            select(JobApplicationEvent).order_by(JobApplicationEvent.id)
        ).all()
        assert [event.event_type for event in events] == ["created", "withdrawn"]


# ---------------------------------------------------------------------
# Audit history outlives deleted records
# ---------------------------------------------------------------------

def test_events_are_kept_when_the_candidate_is_deleted(pg, pg_client):
    user_id, headers, candidate_id, _, job_id = make_job_seeker_with_job(pg)

    with TestClient(app) as client:
        application_id = client.post(
            ENDPOINT, headers=headers, json={"job_description_id": job_id}
        ).json()["id"]

    # No endpoint deletes candidates; this checks the foreign keys.
    with pg() as db:
        db.delete(db.get(Candidate, candidate_id))
        db.commit()

    with pg() as db:
        assert db.get(JobApplication, application_id) is None  # CASCADE
        [event] = db.scalars(select(JobApplicationEvent)).all()
        assert event.application_id is None  # SET NULL
        assert event.application_id_snapshot == application_id
        assert event.actor_user_id_snapshot == user_id
