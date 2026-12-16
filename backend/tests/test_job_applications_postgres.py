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
    JobApplicationApproval,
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
from app.services.job_application import approval as approval_service
from app.services.job_application.snapshots import canonical_hash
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

    # Phase 3.8: an approval of the application (the current one).
    with pg() as db:
        approval = JobApplicationApproval(
            application_id=application_id, actor_user_id=user_id,
            application_id_snapshot=application_id, actor_user_id_snapshot=user_id,
            content_version=1, approved_content={"cover_letter": "Synthetic"}, content_hash="a" * 64,
        )
        db.add(approval)
        db.flush()
        db.get(JobApplication, application_id).current_approval_id = approval.id
        db.commit()

    # No endpoint deletes candidates; this checks the foreign keys.
    with pg() as db:
        db.delete(db.get(Candidate, candidate_id))
        db.commit()

    with pg() as db:
        assert db.get(JobApplication, application_id) is None  # CASCADE
        # Phase 3.8: approvals are deleted with their application (CASCADE).
        assert db.scalars(select(JobApplicationApproval)).all() == []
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
    assert event_types(pg, application_id) == [
        "created", "generation_requested", "generation_completed",
    ]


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


def test_two_recoverers_finalise_an_abandoned_application_once(pg, pg_client, pg_ai):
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

    # Never re-run: no AI call, one finalisation, one refund, one event.
    assert sum(result.finalized for result in results) == 1
    assert sum(result.recovered for result in results) == 0
    assert pg_ai.calls == 0

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert stored.processing_status == "generation_interrupted"
        assert stored.processing_token is None
        assert stored.generation_count == 0
        assert stored.content is None and stored.content_version == 0
    assert event_types(pg, application_id).count("generation_interrupted") == 1


# ---------------------------------------------------------------------
# Candidate editing (milestone 3, phase 3.2)
# ---------------------------------------------------------------------

def generated_application(pg, pg_ai):
    """An application generated once (content_version 1, fit point fp1)."""

    application_id, headers = created_application(pg)

    with TestClient(app) as client:
        body = client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 0}
        ).json()

    assert (body["processing_status"], body["content_version"]) == ("generated", 1)
    pg_ai.calls = 0
    return application_id, headers


def edit_request(client, headers, application_id, version, letter, ids=("fp1",)):
    return client.put(
        f"{ENDPOINT}/{application_id}/content",
        headers=headers,
        json={"content_version": version, "cover_letter": letter, "fit_point_ids": list(ids)},
    )


def test_concurrent_edits_of_one_version_save_once(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    contenders = 4
    barrier = threading.Barrier(contenders)
    responses = {}

    def contender(n):
        with TestClient(app) as client:
            barrier.wait()
            responses[n] = edit_request(client, headers, application_id, 1, f"Letter number {n}.")

    threads = [threading.Thread(target=contender, args=(n,)) for n in range(contenders)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    statuses = sorted(r.status_code for r in responses.values())
    assert statuses == [200] + [409] * (contenders - 1)
    assert {r.json()["code"] for r in responses.values() if r.status_code == 409} == {
        "content_version_conflict"
    }
    [winner] = [n for n, r in responses.items() if r.status_code == 200]

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        # No silent overwrite: the one saved letter is the winner's.
        assert stored.content["cover_letter"] == f"Letter number {winner}."
        assert stored.content_version == 2
    assert event_types(pg, application_id).count("content_edited") == 1


def test_edit_is_refused_while_generation_runs(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    attempt = {}

    def edit_during_ai_call():
        with TestClient(app) as client:
            attempt["response"] = edit_request(client, headers, application_id, 1, "Edited.")

    pg_ai.hook = edit_during_ai_call
    pg_ai.output = generation_output("A regenerated letter.")

    with TestClient(app) as client:
        response = client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 1}
        )

    assert attempt["response"].status_code == 409
    assert attempt["response"].json()["code"] == "generation_in_progress"
    # The generation's fenced write still lands.
    assert response.json()["processing_status"] == "generated"
    assert response.json()["content"]["cover_letter"] == "A regenerated letter."
    assert response.json()["content_version"] == 2
    assert "content_edited" not in event_types(pg, application_id)


def test_edit_and_generate_race_has_one_coherent_result(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    pg_ai.output = generation_output("A regenerated letter.")
    barrier = threading.Barrier(2)
    results = {}

    def edit_call():
        with TestClient(app) as client:
            barrier.wait()
            results["edit"] = edit_request(client, headers, application_id, 1, "Edited letter.")

    def generate_call():
        with TestClient(app) as client:
            barrier.wait()
            results["generate"] = client.post(
                f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 1}
            )

    threads = [threading.Thread(target=edit_call), threading.Thread(target=generate_call)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    edited = results["edit"].status_code == 200
    generated = results["generate"].status_code == 200
    assert edited != generated  # exactly one wins; the other is told why

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert stored.content_version == 2
        assert stored.processing_status == "generated"
        assert stored.processing_token is None
        if edited:
            assert stored.content["cover_letter"] == "Edited letter."
            assert stored.generation_count == 1
            assert results["generate"].json()["code"] == "content_version_conflict"
            assert pg_ai.calls == 0
        else:
            assert stored.content["cover_letter"] == "A regenerated letter."
            assert stored.generation_count == 2
            assert results["edit"].json()["code"] in {
                "generation_in_progress", "content_version_conflict"
            }
            assert "content_edited" not in event_types(pg, application_id)


def test_edit_and_withdraw_race(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    barrier = threading.Barrier(2)
    results = {}

    def edit_call():
        with TestClient(app) as client:
            barrier.wait()
            results["edit"] = edit_request(client, headers, application_id, 1, "Edited letter.")

    def withdraw_call():
        with TestClient(app) as client:
            barrier.wait()
            results["withdraw"] = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)

    threads = [threading.Thread(target=edit_call), threading.Thread(target=withdraw_call)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    # Withdrawal always succeeds; the edit either landed first or is refused.
    assert results["withdraw"].status_code == 200
    types = event_types(pg, application_id)

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert stored.status == "withdrawn"
        if results["edit"].status_code == 200:
            assert types[-2:] == ["content_edited", "withdrawn"]
            assert stored.content["cover_letter"] == "Edited letter."
        else:
            assert results["edit"].json()["code"] == "application_withdrawn"
            assert "content_edited" not in types
            assert stored.content_version == 1


# ---------------------------------------------------------------------
# Candidate approval (milestone 3, phase 3.3)
# ---------------------------------------------------------------------

def approve_request(client, headers, application_id, body, ack=None):
    return client.post(
        f"{ENDPOINT}/{application_id}/approve",
        headers=headers,
        json={
            "content_version": body["content_version"],
            "content_hash": body["content_hash"],
            "acknowledged_job_hash": ack,
        },
    )


def current_body(application_id, headers):
    with TestClient(app) as client:
        return client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()


def approval_records(pg, application_id):
    with pg() as db:
        records = db.scalars(
            select(JobApplicationApproval)
            .where(JobApplicationApproval.application_id == application_id)
            .order_by(JobApplicationApproval.id)
        ).all()
        # Every record is internally consistent: its hash is the hash
        # of the content it holds.
        for record in records:
            assert canonical_hash(record.approved_content) == record.content_hash
        return [(record.id, record.content_version, record.approved_content) for record in records]


def race(*calls):
    """Run the calls at the same moment, each with its own client."""

    barrier = threading.Barrier(len(calls))
    results = {}

    def run(name, call):
        with TestClient(app) as client:
            barrier.wait()
            results[name] = call(client)

    threads = [threading.Thread(target=run, args=(name, call)) for name, call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def test_concurrent_approvals_create_one_record(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)

    results = race(*[
        (n, lambda client: approve_request(client, headers, application_id, body)) for n in range(4)
    ])

    # The first approves; the others find it already approved.
    assert [r.status_code for r in results.values()] == [200] * 4
    assert len({r.json()["current_approval"]["id"] for r in results.values()}) == 1
    assert len(approval_records(pg, application_id)) == 1
    assert event_types(pg, application_id).count("approved") == 1


def test_edit_and_approve_race(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)

    results = race(
        ("approve", lambda client: approve_request(client, headers, application_id, body)),
        ("edit", lambda client: edit_request(client, headers, application_id, 1, "Edited letter.")),
    )

    assert results["edit"].status_code == 200  # the edit never conflicts with an approval
    records = approval_records(pg, application_id)

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        # Either way the edited content is not approved.
        assert (stored.status, stored.current_approval_id, stored.content_version) == ("draft", None, 2)

    if results["approve"].status_code == 200:
        # Approved first, then the edit invalidated it: the record holds
        # the content that was approved, not the edit.
        assert [(version, content["cover_letter"]) for _, version, content in records] == [
            (1, body["content"]["cover_letter"])
        ]
        assert event_types(pg, application_id)[-3:] == [
            "approved", "approval_invalidated", "content_edited"
        ]
    else:
        assert results["approve"].json()["code"] == "content_version_conflict"
        assert records == []


def test_generate_and_approve_race(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)
    pg_ai.output = generation_output("A regenerated letter.")

    results = race(
        ("approve", lambda client: approve_request(client, headers, application_id, body)),
        ("generate", lambda client: client.post(
            f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 1})),
    )

    assert results["generate"].json()["processing_status"] == "generated"
    records = approval_records(pg, application_id)

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert (stored.status, stored.current_approval_id, stored.content_version) == ("draft", None, 2)
        assert stored.content["cover_letter"] == "A regenerated letter."

    if results["approve"].status_code == 200:
        assert [version for _, version, _ in records] == [1]
        assert "approval_invalidated" in event_types(pg, application_id)
    else:
        assert results["approve"].json()["code"] in {
            "generation_in_progress", "content_version_conflict"
        }
        assert records == []


def test_withdraw_and_approve_race(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)

    results = race(
        ("approve", lambda client: approve_request(client, headers, application_id, body)),
        ("withdraw", lambda client: client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers)),
    )

    assert results["withdraw"].status_code == 200
    records = approval_records(pg, application_id)

    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert (stored.status, stored.current_approval_id) == ("withdrawn", None)

    if results["approve"].status_code == 200:
        assert len(records) == 1
        assert event_types(pg, application_id)[-3:] == [
            "approved", "approval_invalidated", "withdrawn"
        ]
    else:
        assert results["approve"].json()["code"] == "application_withdrawn"
        assert records == []


def test_job_cannot_be_edited_while_an_approval_checks_it(pg, pg_client, pg_ai, monkeypatch):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)
    with pg() as db:
        job_id = db.get(JobApplication, application_id).job_description_id
    seen = {}
    real_job_changes = approval_service.job_changes

    def job_changes_while_employer_edits(snapshot, live_job):
        # Between the eligibility check and the commit, an employer
        # tries to edit the job: the approval's FOR SHARE lock stops it.
        with pg() as db:
            db.execute(text("SET LOCAL lock_timeout = '300ms'"))
            try:
                db.execute(
                    update(JobDescription)
                    .where(JobDescription.id == job_id)
                    .values(job_title="Changed during approval")
                )
                seen["blocked"] = False
            except OperationalError:
                seen["blocked"] = True
            db.rollback()
        return real_job_changes(snapshot, live_job)

    monkeypatch.setattr(approval_service, "job_changes", job_changes_while_employer_edits)

    with TestClient(app) as client:
        response = approve_request(client, headers, application_id, body)

    assert seen == {"blocked": True}
    assert response.status_code == 200
    with pg() as db:
        assert db.get(JobDescription, job_id).job_title == "Python Backend Developer"


def test_approval_waits_for_a_job_edit_and_sees_it(pg, pg_client, pg_ai):
    application_id, headers = generated_application(pg, pg_ai)
    body = current_body(application_id, headers)
    with pg() as db:
        job_id = db.get(JobApplication, application_id).job_description_id
    result = {}

    with pg() as employer:
        # An employer's edit is in progress (row locked, not committed).
        employer.execute(
            update(JobDescription)
            .where(JobDescription.id == job_id)
            .values(job_title="Senior Python Backend Developer")
        )

        def approve_now():
            with TestClient(app) as client:
                result["response"] = approve_request(client, headers, application_id, body)

        thread = threading.Thread(target=approve_now)
        thread.start()
        time.sleep(0.5)
        assert "response" not in result  # waiting for the job row
        employer.commit()

    thread.join(timeout=30)

    # The approval saw the committed change and asks for acknowledgement.
    assert result["response"].status_code == 409
    assert result["response"].json()["code"] == "job_change_not_acknowledged"
    assert approval_records(pg, application_id) == []

    current = current_body(application_id, headers)
    assert current["job_changes"] == ["job_title"]
    with TestClient(app) as client:
        approved = approve_request(client, headers, application_id, current, ack=current["live_job_hash"])
    assert approved.status_code == 200


def test_real_lock_timeout_during_approval_logs_no_content(pg, pg_client, pg_ai, monkeypatch, log_capture):
    """A real PostgreSQL lock error (55P03, lock_not_available) while
    the approval waits for the job row: rolled back, a fixed 500, and
    logged with its type and SQLSTATE only."""

    marker = "SENSITIVE-APPROVAL-MARKER"
    application_id, headers = generated_application(pg, pg_ai)
    with TestClient(app) as client:
        edit_request(client, headers, application_id, 1, f"Dear team. {marker}.")
    body = current_body(application_id, headers)
    with pg() as db:
        job_id = db.get(JobApplication, application_id).job_description_id

    real_lock = approval_service._lock_live_job

    def lock_with_timeout(db, job_description_id):
        # Applies to this transaction only.
        db.execute(text("SET LOCAL lock_timeout = '200ms'"))
        return real_lock(db, job_description_id)

    monkeypatch.setattr(approval_service, "_lock_live_job", lock_with_timeout)

    with pg() as employer:
        # An employer's uncommitted edit holds the job row.
        employer.execute(
            update(JobDescription).where(JobDescription.id == job_id).values(job_title="Held")
        )
        with TestClient(app) as client:
            response = approve_request(client, headers, application_id, body)
        employer.rollback()

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not approve application."
    assert approval_records(pg, application_id) == []
    with pg() as db:
        stored = db.get(JobApplication, application_id)
        assert (stored.status, stored.current_approval_id) == ("draft", None)

    [record] = log_capture.find("Could not approve application")
    assert record["error_type"] == "OperationalError"
    assert record["sqlstate"] == "55P03"
    assert marker not in log_capture.text
    assert "lock timeout" not in log_capture.text.lower()
    assert not log_capture.find("Unhandled exception while processing request")
    for logged in log_capture.records():
        assert "exception" not in logged
