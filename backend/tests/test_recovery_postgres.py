"""
PostgreSQL integration tests for Step 3b crash recovery.

Real concurrency: every concurrent recoverer has its own thread,
session and connection; the interruption tests kill a separate Python
process in the middle of processing.

Opt-in like test_processing_postgres.py (whose safety-checked harness
is reused): they run only when TEST_DATABASE_URL names a dedicated
PostgreSQL ``*_test`` database. Only synthetic data is used.
"""

import os
import subprocess
import sys
import textwrap
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text, update

import app.services.cv.ai_extractor as cv_ai_extractor
from app.core.config import settings
from app.main import app
from app.models.candidate import Candidate
from app.models.cv_document import CVDocument
from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.schemas.cv_extraction import CVExtraction
from app.services.cv import processing as cv_processing
from app.services.job_description import processing as job_processing
from app.services.processing.claims import new_token, utc_now, write_if_owner
from app.services.processing.recovery import (
    STAGES,
    AbandonedRecord,
    RecoveryWorker,
    find_abandoned,
    finalize,
    reclaim,
    recover_record,
    run_recovery_pass,
)

# The safety-checked PostgreSQL harness (fixtures included).
from test_processing_postgres import (  # noqa: F401  (fixtures)
    BACKEND_DIR,
    TEST_DATABASE_URL,
    columns,
    company,
    extraction_for,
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

STEP_3A_REVISION = "7c2e9a41d5b3"
CV_TEXT = "Test Candidate. Skills: Python."
JOB_V1 = "Version one: Python developer wanted for API work."
JOB_V2 = "Version two: Go developer wanted for platform work."
TIMEOUT = settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS
STAGE = {(s.model, s.status): s for s in STAGES}


def ago(seconds):
    return utc_now() - timedelta(seconds=seconds)


def expired():
    return ago(TIMEOUT + 60)


@pytest.fixture
def owner(pg):
    user_id, _ = make_user(pg, "candidate@example.com")
    with pg() as db:
        candidate = Candidate(user_id=user_id, full_name="Test Candidate", email="candidate@example.com")
        organization = Organization(
            name="Owner Company", company_email="owner-company@example.com", is_active=True, is_verified=True
        )
        db.add_all([candidate, organization])
        db.commit()
        return SimpleNamespace(candidate_id=candidate.id, organization_id=organization.id)


def add_cv(pg, owner, status="text_extracted", *, token="auto", started_at="expired", attempts=1, created_at=None):
    with pg() as db:
        values = dict(
            candidate_id=owner.candidate_id,
            original_filename="synthetic.pdf",
            stored_filename=f"synthetic_{new_token()}.pdf",
            file_path="/nonexistent/synthetic.pdf",
            file_type="pdf",
            file_size=1,
            processing_status=status,
            processing_token=new_token() if token == "auto" else token,
            processing_started_at=expired() if started_at == "expired" else started_at,
            processing_attempts=attempts,
            extracted_text=CV_TEXT if status == "text_extracted" else None,
        )
        if created_at is not None:
            values["created_at"] = created_at
        document = CVDocument(**values)
        db.add(document)
        db.commit()
        return document.id


def add_job(
    pg,
    owner,
    *,
    token="auto",
    started_at="expired",
    attempts=1,
    created_at=None,
    description=JOB_V1,
    organization_id=None,
):
    with pg() as db:
        values = dict(
            organization_id=organization_id or owner.organization_id,
            job_title="Developer",
            company_name="Example Company",
            original_description=description,
            processing_status="pending",
            processing_token=new_token() if token == "auto" else token,
            processing_started_at=expired() if started_at == "expired" else started_at,
            processing_attempts=attempts,
        )
        if created_at is not None:
            values["created_at"] = created_at
        job = JobDescription(**values)
        db.add(job)
        db.commit()
        return job.id


def stored(pg, model, record_id):
    with pg() as db:
        row = db.get(model, record_id)
        db.expunge(row)
        return row


def set_columns(pg, model, record_id, **values):
    with pg() as db:
        db.execute(update(model).where(model.id == record_id).values(**values))
        db.commit()


class CountingAI:
    def __init__(self, result, delay=0.0):
        self.result, self.delay = result, delay
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, text_in):
        with self._lock:
            self.calls += 1
        time.sleep(self.delay)
        return self.result(text_in) if callable(self.result) else self.result


# ---------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------


def test_attempts_migration_downgrade_and_upgrade(pg_engine, pg, owner):
    job = add_job(pg, owner, attempts=2)

    run_alembic(pg_engine, command.downgrade, STEP_3A_REVISION)
    for table in ("cv_documents", "job_descriptions"):
        assert "processing_attempts" not in columns(pg_engine, table)

    run_alembic(pg_engine, command.upgrade, "head")
    for table in ("cv_documents", "job_descriptions"):
        assert "processing_attempts" in columns(pg_engine, table)

    # Existing rows get the server default.
    assert stored(pg, JobDescription, job).processing_attempts == 0


# ---------------------------------------------------------------------
# Concurrent recovery
# ---------------------------------------------------------------------


def run_concurrently(count, target):
    barrier = threading.Barrier(count)
    results, errors = [None] * count, []

    def run(i):
        try:
            barrier.wait()
            results[i] = target()
        except Exception as exc:  # surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)

    assert not errors, errors
    return results


def test_two_recoverers_recover_each_record_exactly_once(pg, owner, monkeypatch):
    n = 10
    ai = CountingAI(extraction_for, delay=0.05)
    monkeypatch.setattr(job_processing, "extract_job_requirements", ai)
    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_BATCH_SIZE", 100)
    jobs = [add_job(pg, owner) for _ in range(n)]

    results = run_concurrently(2, lambda: run_recovery_pass(session_factory=pg))

    assert ai.calls == n
    assert sum(r.recovered for r in results) == n
    assert sum(r.errors for r in results) == 0
    for job in jobs:
        row = stored(pg, JobDescription, job)
        assert row.processing_status == "processed"
        assert row.processing_token is None and row.processing_attempts == 2


@pytest.mark.parametrize("claimed", [True, False], ids=["claimed", "orphan"])
def test_two_recoverers_cannot_both_finalize(pg, owner, claimed):
    stage = STAGE[(JobDescription, "pending")]

    for _ in range(20):
        token = new_token() if claimed else None
        job = add_job(
            pg,
            owner,
            token=token,
            attempts=3,
            started_at="expired" if claimed else None,
            created_at=None if claimed else expired(),
        )
        seen = AbandonedRecord(stage, job, token, 3, None)
        cutoff = ago(TIMEOUT)

        def contender():
            with pg() as db:
                return finalize(db, seen, cutoff)

        outcomes = run_concurrently(2, contender)

        assert sorted(outcomes) == [False, True]
        row = stored(pg, JobDescription, job)
        assert row.processing_status == "extraction_failed" and row.processing_token is None


def test_concurrent_passes_finalize_each_record_once(pg, owner, monkeypatch, log_capture):
    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_BATCH_SIZE", 100)
    claimed = [add_job(pg, owner, attempts=3) for _ in range(5)]
    orphans = [add_job(pg, owner, token=None, started_at=None, attempts=3, created_at=expired()) for _ in range(5)]

    results = run_concurrently(2, lambda: run_recovery_pass(session_factory=pg))

    assert sum(r.finalized for r in results) == 10
    assert len(log_capture.find("Processing abandoned after max attempts")) == 10
    for job in claimed + orphans:
        assert stored(pg, JobDescription, job).processing_status == "extraction_failed"


# ---------------------------------------------------------------------
# Stale tokens, expiry and edits
# ---------------------------------------------------------------------


def test_slow_original_owner_cannot_overwrite_recovered_result(pg, owner, monkeypatch, log_capture):
    token = new_token()
    doc = add_cv(pg, owner, token=token, started_at=utc_now())
    owner_waiting, release_owner = threading.Event(), threading.Event()

    def ai(text_in):
        if threading.current_thread().name == "original-owner":
            owner_waiting.set()
            release_owner.wait(30)
            return CVExtraction(full_name="Stale Owner")
        return CVExtraction(full_name="Recovered")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    def original_owner():
        with pg() as db:
            cv_processing.run_cv_ai_extraction(db, doc, token, CV_TEXT, candidate_id=owner.candidate_id)

    thread = threading.Thread(target=original_owner, name="original-owner")
    thread.start()
    assert owner_waiting.wait(10)

    # The owner stalls past the timeout; recovery takes over and finishes.
    set_columns(pg, CVDocument, doc, processing_started_at=expired())
    assert run_recovery_pass(session_factory=pg).recovered == 1

    release_owner.set()
    thread.join(10)

    row = stored(pg, CVDocument, doc)
    assert row.extracted_data["full_name"] == "Recovered"
    assert row.processing_token is None and row.processing_attempts == 2
    assert log_capture.find("Stale processing result discarded")


def test_old_token_cannot_write_when_only_the_token_changed(pg, owner):
    """On PostgreSQL, separate sessions: the fencing token alone stops a
    stale operation when status, attempts and expiry all still match."""

    stage = STAGE[(CVDocument, "text_extracted")]
    token_a, token_b = new_token(), new_token()
    doc = add_cv(pg, owner, token=token_a, attempts=1)
    seen_by_old = AbandonedRecord(stage, doc, token_a, 1, None)
    cutoff = ago(TIMEOUT)

    # A newer operation replaces token A with B; nothing else changes.
    set_columns(pg, CVDocument, doc, processing_token=token_b, extracted_text="Newer operation text.")

    with pg() as db:
        assert reclaim(db, seen_by_old, cutoff) is None
    with pg() as db:
        assert finalize(db, seen_by_old, cutoff) is False
    with pg() as db:
        assert (
            write_if_owner(
                db,
                CVDocument,
                doc,
                token_a,
                release=True,
                processing_status="processed",
                extracted_data={"full_name": "Stale"},
            )
            is False
        )

    row = stored(pg, CVDocument, doc)
    assert row.processing_token == token_b
    assert row.processing_status == "text_extracted"
    assert row.processing_attempts == 1
    assert row.extracted_text == "Newer operation text."
    assert row.extracted_data is None

    with pg() as db:
        assert write_if_owner(
            db,
            CVDocument,
            doc,
            token_b,
            release=True,
            processing_status="processed",
            extracted_data={"full_name": "Newer"},
        )

    row = stored(pg, CVDocument, doc)
    assert row.extracted_data == {"full_name": "Newer"}
    assert row.processing_token is None


def test_only_expired_claims_are_reclaimed_and_renewal_wins(pg, owner, monkeypatch):
    ai = CountingAI(CVExtraction(full_name="Recovered"))
    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)
    stage = STAGE[(CVDocument, "text_extracted")]

    expired_a = add_cv(pg, owner)
    expired_b = add_cv(pg, owner)
    fresh = add_cv(pg, owner, started_at=ago(30))
    cutoff = ago(TIMEOUT)

    with pg() as db:
        found = find_abandoned(db, stage, cutoff, 10)
    assert sorted(r.record_id for r in found) == sorted([expired_a, expired_b])

    # expired_b's owner renews its claim between the read and the reclaim.
    set_columns(pg, CVDocument, expired_b, processing_started_at=utc_now())

    outcomes = {}
    for candidate in found:
        with pg() as db:
            outcomes[candidate.record_id] = recover_record(db, candidate, cutoff, 3)

    assert outcomes == {expired_a: "recovered", expired_b: "skipped"}
    assert ai.calls == 1
    assert stored(pg, CVDocument, expired_b).processing_status == "text_extracted"
    assert stored(pg, CVDocument, fresh).processing_attempts == 1


def test_company_edit_during_recovery_wins(pg, company, owner, monkeypatch, log_capture):
    organization_id, headers = company
    job = add_job(pg, owner, organization_id=organization_id)
    recovery_waiting, release_recovery = threading.Event(), threading.Event()

    def ai(description):
        if threading.current_thread().name == "recoverer":
            recovery_waiting.set()
            release_recovery.wait(30)
        return extraction_for(description)

    monkeypatch.setattr(job_processing, "extract_job_requirements", ai)

    recoverer = threading.Thread(target=lambda: run_recovery_pass(session_factory=pg), name="recoverer")
    recoverer.start()
    assert recovery_waiting.wait(10)

    with TestClient(app) as client:
        response = client.patch(
            f"/api/v1/job-descriptions/{job}",
            params={"organization_id": organization_id},
            json={"original_description": JOB_V2},
            headers=headers,
        )
    assert response.status_code == 200, response.text

    release_recovery.set()
    recoverer.join(10)

    row = stored(pg, JobDescription, job)
    assert row.original_description == JOB_V2
    assert row.extracted_data["required_skills"] == ["Go"]  # the edit's result
    assert row.processing_status == "processed" and row.processing_attempts == 1
    assert log_capture.find("Stale processing result discarded")


# ---------------------------------------------------------------------
# A real interruption: kill a separate process mid-processing
# ---------------------------------------------------------------------

CHILD = textwrap.dedent("""
    import os, sys, time
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from app.core.config import settings
    from app.services.cv import processing as cv_processing
    from app.services.processing.recovery import run_recovery_pass

    engine = create_engine(os.environ["TEST_DATABASE_URL"],
                           connect_args={"application_name": "recovery-test-child"})
    with engine.connect() as c:
        assert c.execute(text("select current_database()")).scalar().endswith("_test")
    Session = sessionmaker(bind=engine)

    def hang(text_in):
        print("AI_STARTED", flush=True)
        time.sleep(120)

    cv_processing.extract_cv_text = lambda path: "Synthetic CV text."
    cv_processing.extract_candidate_information = hang

    mode, doc, token, candidate_id = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    if mode == "owner":
        with Session() as db:
            cv_processing.run_cv_processing(db, doc, token, file_path="x",
                                            file_type="pdf", candidate_id=candidate_id)
    else:
        settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS = float(sys.argv[5])
        run_recovery_pass(session_factory=Session)
""")


def run_child_until_ai_then_kill(*args):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, *map(str, args)],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = child.stdout.readline()
        assert line.strip() == "AI_STARTED", child.stderr.read()
    finally:
        child.kill()  # the crash: no cleanup code runs
        child.wait(30)


def wait_for_child_connections_gone(pg_engine):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with pg_engine.connect() as c:
            left = c.execute(
                text("select count(*) from pg_stat_activity where application_name = 'recovery-test-child'")
            ).scalar()
        if left == 0:
            return
        time.sleep(0.2)
    pytest.fail("The killed process's database connection was not closed.")


def test_process_killed_during_ai_call_is_recovered(pg, pg_engine, owner, monkeypatch):
    token = new_token()
    doc = add_cv(pg, owner, status="uploaded", token=token, started_at=utc_now())

    run_child_until_ai_then_kill("owner", doc, token, owner.candidate_id)
    wait_for_child_connections_gone(pg_engine)

    # The crash left the text stage committed and the claim behind.
    row = stored(pg, CVDocument, doc)
    assert row.processing_status == "text_extracted"
    assert row.processing_token == token and row.processing_attempts == 1

    # A restarted application (new engine/sessions) recovers it once the
    # claim expires; a short timeout keeps the test fast.
    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_TIMEOUT_SECONDS", 0.5)
    ai = CountingAI(CVExtraction(full_name="Recovered"))
    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    assert run_recovery_pass(session_factory=pg).recovered == 0  # not expired yet
    time.sleep(0.6)
    assert run_recovery_pass(session_factory=pg).recovered == 1

    row = stored(pg, CVDocument, doc)
    assert row.processing_status == "processed"
    assert row.extracted_data["full_name"] == "Recovered"
    assert row.processing_token is None and row.processing_attempts == 2
    assert ai.calls == 1


def test_process_killed_during_attempt_3_is_finally_failed(pg, pg_engine, owner, monkeypatch):
    doc = add_cv(pg, owner, attempts=2)  # expired after attempt 2

    # A recoverer process starts attempt 3 and is killed mid-AI call.
    run_child_until_ai_then_kill("recover", doc, "-", owner.candidate_id, 0.5)
    wait_for_child_connections_gone(pg_engine)

    row = stored(pg, CVDocument, doc)
    assert row.processing_status == "text_extracted" and row.processing_attempts == 3

    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_TIMEOUT_SECONDS", 0.5)
    ai = CountingAI(CVExtraction(full_name="Never"))
    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)
    time.sleep(0.6)

    result = run_recovery_pass(session_factory=pg)

    assert result.finalized == 1 and ai.calls == 0  # no attempt 4
    row = stored(pg, CVDocument, doc)
    assert row.processing_status == "extraction_failed"
    assert row.processing_token is None and row.processing_attempts == 3


# ---------------------------------------------------------------------
# Shutdown leaves no session or transaction behind
# ---------------------------------------------------------------------


class SlowClient:
    def __init__(self, seconds):
        self.started = threading.Event()
        self.responses = SimpleNamespace(parse=self._parse)
        self._seconds = seconds

    def _parse(self, **kwargs):
        self.started.set()
        time.sleep(self._seconds)
        return SimpleNamespace(output_parsed=CVExtraction(full_name="Too Late"))


def test_stopped_worker_leaves_no_connection_or_transaction(pg, pg_engine, owner, monkeypatch):
    slow = SlowClient(seconds=5.0)
    monkeypatch.setattr(cv_ai_extractor, "get_openai_client", lambda: slow)
    doc = add_cv(pg, owner)

    worker = RecoveryWorker(
        interval_seconds=3600,
        run_pass=lambda stop_event: run_recovery_pass(session_factory=pg, stop_event=stop_event),
    )
    worker.start()
    assert slow.started.wait(10)

    assert worker.stop(grace_seconds=2.0)
    assert not worker.thread.is_alive()
    assert pg_engine.pool.checkedout() == 0

    with pg_engine.connect() as c:
        idle_in_transaction = c.execute(
            text(
                "select count(*) from pg_stat_activity "
                "where datname = current_database() and state like 'idle in transaction%'"
            )
        ).scalar()
    assert idle_in_transaction == 0

    row = stored(pg, CVDocument, doc)
    assert row.processing_status == "text_extracted"  # nothing written
    assert row.processing_token is not None and row.processing_attempts == 2
