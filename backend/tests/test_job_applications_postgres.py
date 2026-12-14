"""
Job applications on a real PostgreSQL database: the migration, the
partial unique index under real concurrency, row locking on withdrawal
and the audit-history foreign keys; and AI generation under concurrency
(one claim per application, no lock held during the AI call, token
fencing, recovery), with the AI replaced by a fake.

Opt-in, like the other PostgreSQL tests: they run only when
TEST_DATABASE_URL names a dedicated database whose name ends in
``_test`` (checked by the shared harness, which rebuilds that schema).
All data is synthetic. No AI service is called.
"""

import threading
import time
from datetime import timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import settings
from app.main import app
from app.models import (
    Candidate,
    CVDocument,
    JobApplication,
    JobApplicationEvent,
    JobDescription,
)
from app.models.user_role import UserRole
from app.schemas.application_generation import (
    ApplicationGenerationOutput,
    EvidenceReference,
    GeneratedFitPoint,
)
from app.services.job_application import ai_generator, generation, service
from app.services.processing.claims import new_token, utc_now
from app.services.processing.recovery import run_recovery_pass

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


# ---------------------------------------------------------------------
# AI generation (fake AI)
# ---------------------------------------------------------------------

def generation_output(letter="Dear Example Company hiring team."):
    return ApplicationGenerationOutput(
        cover_letter=letter,
        fit_points=[
            GeneratedFitPoint(
                statement="Uses Python.",
                requirement_id="required_skills[0]",
                evidence=[EvidenceReference(source_id="skills[0]", quote="Python")],
            )
        ],
    )


class BlockingAI:
    """A fake AI call; ``hook`` runs inside it, while the generation
    holds its claim and (it must) no database lock or transaction."""

    def __init__(self):
        self.calls = 0
        self.hook = None
        self.output = generation_output()
        self._lock = threading.Lock()

    def __call__(self, cv_input, job_input):
        with self._lock:
            self.calls += 1
        if self.hook:
            self.hook()
        return self.output


@pytest.fixture
def pg_ai(monkeypatch):
    fake = BlockingAI()
    monkeypatch.setattr(generation, "generate_application_content", fake)

    def no_real_client():
        raise AssertionError("The real AI client must never be used in tests.")

    monkeypatch.setattr(ai_generator, "get_openai_client", no_real_client)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    return fake


def created_application(pg):
    _, headers, _, _, job_id = make_job_seeker_with_job(pg)

    with TestClient(app) as client:
        application_id = client.post(
            ENDPOINT, headers=headers, json={"job_description_id": job_id}
        ).json()["id"]

    return application_id, headers


def wait_until(condition, timeout=20):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def event_types(pg, application_id):
    with pg() as db:
        return [
            event.event_type
            for event in db.scalars(
                select(JobApplicationEvent)
                .where(JobApplicationEvent.application_id == application_id)
                .order_by(JobApplicationEvent.id)
            )
        ]


def test_ai_call_runs_without_holding_the_row_lock(pg, pg_client, pg_ai):
    application_id, headers = created_application(pg)
    seen = {}

    def inside_ai_call():
        # Another transaction can lock the row at once: the request
        # committed its claim and holds no lock or transaction.
        with pg() as db:
            try:
                db.execute(
                    select(JobApplication.id)
                    .where(JobApplication.id == application_id)
                    .with_for_update(nowait=True)
                )
                seen["locked"] = False
            except OperationalError:
                seen["locked"] = True
            db.rollback()

            seen["status"] = db.get(JobApplication, application_id).processing_status

    pg_ai.hook = inside_ai_call

    with TestClient(app) as client:
        response = client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 0}
        )

    assert response.json()["processing_status"] == "generated"
    assert seen == {"locked": False, "status": "pending"}


def test_concurrent_generate_requests_claim_once(pg, pg_client, pg_ai):
    application_id, headers = created_application(pg)
    contenders = 4
    barrier = threading.Barrier(contenders)
    responses = []

    # The winner's AI call lasts until every other request has answered.
    pg_ai.hook = lambda: wait_until(lambda: len(responses) == contenders - 1)

    def contender():
        with TestClient(app) as client:
            barrier.wait()
            responses.append(client.post(
                f"{ENDPOINT}/{application_id}/generate",
                headers=headers, json={"content_version": 0},
            ))

    threads = [threading.Thread(target=contender) for _ in range(contenders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert sorted(r.status_code for r in responses) == [200] + [409] * (contenders - 1)
    assert {r.json()["code"] for r in responses if r.status_code == 409} == {"generation_in_progress"}
    assert pg_ai.calls == 1

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert (stored.generation_count, stored.content_version) == (1, 1)
        assert stored.processing_status == "generated"
    assert event_types(pg, application_id) == ["created", "generation_requested"]


def test_withdrawal_is_refused_while_generation_runs(pg, pg_client, pg_ai):
    application_id, headers = created_application(pg)
    withdrawal = {}

    def withdraw_during_ai_call():
        with TestClient(app) as client:
            withdrawal["response"] = client.post(
                f"{ENDPOINT}/{application_id}/withdraw", headers=headers
            )

    pg_ai.hook = withdraw_during_ai_call

    with TestClient(app) as client:
        response = client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 0}
        )

    assert withdrawal["response"].status_code == 409
    assert withdrawal["response"].json()["code"] == "generation_in_progress"
    assert response.json()["processing_status"] == "generated"
    assert response.json()["status"] == "draft"


def test_generate_and_withdraw_race_has_one_winner(pg, pg_client, pg_ai):
    application_id, headers = created_application(pg)
    barrier = threading.Barrier(2)
    results = {}

    def call(name, url, body):
        with TestClient(app) as client:
            barrier.wait()
            results[name] = client.post(url, headers=headers, json=body)

    threads = [
        threading.Thread(target=call, args=(
            "generate", f"{ENDPOINT}/{application_id}/generate", {"content_version": 0})),
        threading.Thread(target=call, args=(
            "withdraw", f"{ENDPOINT}/{application_id}/withdraw", None)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    generated = results["generate"].status_code == 200
    withdrawn = results["withdraw"].status_code == 200
    assert generated != withdrawn  # exactly one succeeds

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        if generated:
            assert stored.status == "draft" and stored.processing_status == "generated"
            assert results["withdraw"].json()["code"] == "generation_in_progress"
        else:
            assert stored.status == "withdrawn" and stored.generation_count == 0
            assert results["generate"].status_code == 409
            assert pg_ai.calls == 0


def test_stale_worker_cannot_overwrite_a_newer_claim(pg, pg_client, pg_ai):
    application_id, headers = created_application(pg)
    newer = new_token()

    def taken_over():
        with pg() as db:
            db.execute(
                update(JobApplication)
                .where(JobApplication.id == application_id)
                .values(processing_token=newer, processing_started_at=utc_now())
            )
            db.commit()

    pg_ai.hook = taken_over

    with TestClient(app) as client:
        response = client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 0}
        )

    assert response.json()["processing_status"] == "pending"
    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert stored.processing_token == newer
        assert stored.content is None and stored.content_version == 0


def test_two_recoverers_regenerate_an_abandoned_application_once(pg, pg_client, pg_ai):
    application_id, _ = created_application(pg)

    with pg() as db:
        db.execute(
            update(JobApplication)
            .where(JobApplication.id == application_id)
            .values(
                processing_status="pending",
                processing_token=new_token(),
                processing_started_at=utc_now() - timedelta(
                    seconds=settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS + 60),
                processing_attempts=1,
                generation_count=1,
            )
        )
        db.commit()

    barrier = threading.Barrier(2)
    results = []

    def recoverer():
        barrier.wait()
        results.append(run_recovery_pass(session_factory=pg))

    threads = [threading.Thread(target=recoverer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert sum(result.recovered for result in results) == 1
    assert pg_ai.calls == 1

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert stored.processing_status == "generated"
        assert stored.processing_token is None
        assert stored.processing_attempts == 2
        assert stored.generation_count == 1  # recovery does not count
        assert stored.content_version == 1
