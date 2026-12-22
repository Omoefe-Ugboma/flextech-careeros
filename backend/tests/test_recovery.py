"""
Crash recovery for abandoned processing claims (Step 3b), on SQLite:

* new records are claimed at insert (attempt 1); edits restart at 1;
* only abandoned records are selected (expired claims, old orphans);
* reclaim and final failure are guarded on the exact state read, in
  separate forms for claimed records and unclaimed orphans;
* recovery resumes at the stage the record stopped in;
* attempts 2 and 3 may be started, never attempt 4;
* old owners and stale results never overwrite newer data;
* cancellation (shutdown) writes nothing and is not a failure;
* the worker, its startup hook and the command-line script.

Concurrency with real connections and processes is covered on
PostgreSQL in test_recovery_postgres.py.
"""

import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

import app.services.cv.ai_extractor as cv_ai_extractor
from app.api import candidates as candidates_api
from app.core.cancellation import (
    ProcessingCancelledError,
    cancellation_scope,
)
from app.core.config import ConfigurationError, Settings, load_settings, settings
from app.integrations import openai_client
from app.main import app
from app.models.candidate import Candidate
from app.models.cv_document import CVDocument
from app.models.job_application import JobApplication
from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.schemas.cv_document import CVDocumentRead
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import JobDescriptionExtraction, JobDescriptionRead
from app.services.cv import processing as cv_processing
from app.services.job_description import processing as job_processing
from app.services.processing import recovery
from app.services.processing.claims import new_token, utc_now, write_if_owner
from app.services.processing.recovery import (
    STAGES,
    AbandonedRecord,
    RecoveryWorker,
    find_abandoned,
    finalize,
    reclaim,
    run_recovery_pass,
)


# Synthetic test content only; no real CVs or personal data.
CV_TEXT = "Test Candidate. Skills: Python, FastAPI."
JOB_TEXT = "We need a Python developer with FastAPI experience."
JOB_V2 = "Version two: we need a Go developer with Kubernetes experience."

TIMEOUT = settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS
STAGE = {(s.model, s.status): s for s in STAGES}
CV_UPLOADED = STAGE[(CVDocument, "uploaded")]
CV_TEXT_EXTRACTED = STAGE[(CVDocument, "text_extracted")]
JOB_PENDING = STAGE[(JobDescription, "pending")]


def ago(seconds: float):
    return utc_now() - timedelta(seconds=seconds)


def expired():
    return ago(TIMEOUT + 60)


def other_session(db: Session) -> Session:
    return Session(bind=db.get_bind())


def db_row(db: Session, model, record_id: int):
    db.expire_all()
    row = db.get(model, record_id)
    db.expunge(row)
    db.commit()
    return row


def set_columns(db: Session, model, record_id: int, **values) -> None:
    with other_session(db) as s:
        s.execute(update(model).where(model.id == record_id).values(**values))
        s.commit()


def run_pass(db: Session, stop_event=None):
    return run_recovery_pass(session_factory=lambda: other_session(db), stop_event=stop_event)


# ---------------------------------------------------------------------
# Fixtures and record builders
# ---------------------------------------------------------------------


@pytest.fixture
def owner(test_db):
    """A candidate and a company to own synthetic records."""
    from app.models.user import User

    user = User(email="owner@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(user)
    test_db.flush()
    candidate = Candidate(user_id=user.id, full_name="Test Candidate", email="candidate@example.com")
    organization = Organization(
        name="Example Company", company_email="company@example.com", is_active=True, is_verified=True
    )
    test_db.add_all([candidate, organization])
    test_db.commit()
    return SimpleNamespace(candidate_id=candidate.id, organization_id=organization.id)


@pytest.fixture
def make_cv(test_db, owner, tmp_path):
    def build(
        status="uploaded", *, token="auto", started_at="expired", attempts=1, created_at=None, text=None, data=None
    ):
        path = tmp_path / f"cv_{new_token()}.pdf"
        path.write_bytes(b"%PDF-1.4 synthetic")
        values = dict(
            candidate_id=owner.candidate_id,
            original_filename="synthetic.pdf",
            stored_filename=path.name,
            file_path=str(path),
            file_type="pdf",
            file_size=18,
            processing_status=status,
            processing_token=new_token() if token == "auto" else token,
            processing_started_at=expired() if started_at == "expired" else started_at,
            processing_attempts=attempts,
            extracted_text=text,
            extracted_data=data,
        )
        if created_at is not None:
            values["created_at"] = created_at
        document = CVDocument(**values)
        test_db.add(document)
        test_db.commit()
        return document.id

    return build


@pytest.fixture
def make_job(test_db, owner):
    def build(
        status="pending", *, token="auto", started_at="expired", attempts=1, created_at=None, description=JOB_TEXT
    ):
        values = dict(
            organization_id=owner.organization_id,
            job_title="Developer",
            company_name="Example Company",
            original_description=description,
            processing_status=status,
            processing_token=new_token() if token == "auto" else token,
            processing_started_at=expired() if started_at == "expired" else started_at,
            processing_attempts=attempts,
        )
        if created_at is not None:
            values["created_at"] = created_at
        job = JobDescription(**values)
        test_db.add(job)
        test_db.commit()
        return job.id

    return build


class FakeAI:
    """Counts calls; optionally runs a hook during the call."""

    def __init__(self, result, during=None):
        self.result = result
        self.during = during
        self.calls = 0

    def __call__(self, text):
        self.calls += 1
        if self.during is not None:
            self.during(self.calls)
        return self.result(text) if callable(self.result) else self.result


@pytest.fixture
def cv_ai(monkeypatch):
    fake = FakeAI(CVExtraction(full_name="Test Candidate"))
    monkeypatch.setattr(cv_processing, "extract_candidate_information", fake)
    return fake


@pytest.fixture
def parser(monkeypatch):
    fake = FakeAI(CV_TEXT)
    monkeypatch.setattr(cv_processing, "extract_cv_text", fake)
    return fake


@pytest.fixture
def job_ai(monkeypatch):
    fake = FakeAI(lambda text: JobDescriptionExtraction(required_skills=["Python" if "Python" in text else "Go"]))
    monkeypatch.setattr(job_processing, "extract_job_requirements", fake)
    return fake


def record(candidate_id, stage, token, attempts, started_at=None):
    return AbandonedRecord(stage, candidate_id, token, attempts, started_at)


# ---------------------------------------------------------------------
# Claim at insert; attempt 1
# ---------------------------------------------------------------------


@pytest.fixture
def candidate_upload(client, test_db, authenticated_client, monkeypatch, tmp_path):
    user, headers = authenticated_client()
    candidate = Candidate(user_id=user.id, full_name="Test Candidate", email="candidate@example.com")
    test_db.add(candidate)
    test_db.commit()

    stored = tmp_path / "synthetic.pdf"
    stored.write_bytes(b"%PDF-1.4 synthetic")
    monkeypatch.setattr(
        candidates_api,
        "save_cv_file",
        lambda file: {
            "original_filename": "synthetic.pdf",
            "stored_filename": "synthetic_unique.pdf",
            "file_path": str(stored),
            "file_type": "pdf",
            "file_size": 18,
        },
    )

    def do_upload():
        return client.post(
            f"/api/v1/candidates/{candidate.id}/cv",
            data={"data_acknowledgement": "synthetic_data"},
            files={"file": ("synthetic.pdf", b"%PDF-1.4", "application/pdf")},
            headers=headers,
        )

    return do_upload


def test_upload_is_claimed_at_insert_as_attempt_1(candidate_upload, test_db, cv_ai, monkeypatch):
    seen = {}

    def parse(path):
        # The record exists only once committed; it must already be claimed.
        with other_session(test_db) as s:
            row = s.query(CVDocument).one()
            seen.update(
                token=row.processing_token,
                attempts=row.processing_attempts,
                started=row.processing_started_at,
                status=row.processing_status,
            )
        return CV_TEXT

    monkeypatch.setattr(cv_processing, "extract_cv_text", parse)

    response = candidate_upload()

    assert response.status_code == 201
    assert seen["status"] == "uploaded"
    assert seen["token"] is not None and seen["started"] is not None
    assert seen["attempts"] == 1

    stored = db_row(test_db, CVDocument, response.json()["id"])
    assert stored.processing_status == "processed"
    assert stored.processing_token is None
    assert stored.processing_attempts == 1


@pytest.fixture
def company(client, test_db, authenticated_client):
    user, headers = authenticated_client(email="admin@example.com")
    organization = Organization(
        name="Example Company", company_email="company@example.com", is_active=True, is_verified=True
    )
    test_db.add(organization)
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=user.id, organization_id=organization.id, role="company_admin", membership_status="active"
        )
    )
    test_db.commit()

    def call(method, path, **kwargs):
        return client.request(
            method,
            f"/api/v1/job-descriptions{path}",
            params={"organization_id": organization.id},
            headers=headers,
            **kwargs,
        )

    return call


def test_job_is_claimed_at_insert_and_edit_restarts_at_attempt_1(company, test_db, job_ai):
    seen = []

    def during(_):
        with other_session(test_db) as s:
            row = s.query(JobDescription).one()
            seen.append((row.processing_status, row.processing_token is not None, row.processing_attempts))

    job_ai.during = during

    created = company("POST", "", json={"job_title": "Developer", "original_description": JOB_TEXT})
    assert created.status_code == 201
    job_id = created.json()["id"]

    # Pretend earlier runs used attempts up; new content starts again.
    set_columns(test_db, JobDescription, job_id, processing_attempts=3)
    edited = company("PATCH", f"/{job_id}", json={"original_description": JOB_V2})
    assert edited.status_code == 200

    assert seen == [("pending", True, 1), ("pending", True, 1)]
    stored = db_row(test_db, JobDescription, job_id)
    assert stored.processing_attempts == 1 and stored.processing_token is None


def test_attempts_column_is_never_in_responses(candidate_upload, cv_ai, parser):
    assert "processing_attempts" not in CVDocumentRead.model_fields
    assert "processing_attempts" not in JobDescriptionRead.model_fields

    body = candidate_upload().json()
    assert not {"processing_attempts", "processing_token", "processing_started_at"} & body.keys()


# ---------------------------------------------------------------------
# Selecting abandoned records
# ---------------------------------------------------------------------


def test_only_abandoned_records_are_selected(test_db, make_cv, make_job):
    old = ago(TIMEOUT + 60)
    young = ago(30)

    expired_claim = make_cv()
    make_cv(started_at=young)  # fresh claim
    old_orphan = make_cv(token=None, started_at=None, attempts=0, created_at=old)
    make_cv(token=None, started_at=None, attempts=0, created_at=young)  # young orphan
    make_cv("processed", token=None, started_at=None, created_at=old)
    make_cv("failed", token=None, started_at=None, created_at=old)
    expired_text = make_cv("text_extracted", text=CV_TEXT)
    make_cv("extraction_failed", token=None, started_at=None, created_at=old)
    expired_job = make_job()
    make_job(started_at=young)
    make_job("processed", token=None, started_at=None, created_at=old)

    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        # Keyed by model and status: two models share "pending".
        found = {
            (stage.model, stage.status): sorted(r.record_id for r in find_abandoned(s, stage, cutoff, 100))
            for stage in STAGES
        }

    assert found == {
        (CVDocument, "uploaded"): sorted([expired_claim, old_orphan]),
        (CVDocument, "text_extracted"): [expired_text],
        (JobDescription, "pending"): [expired_job],
        (JobApplication, "pending"): [],
    }


def test_orphan_expiry_compares_database_written_created_at(test_db, make_cv):
    """On SQLite created_at is written by the database as text; it must
    compare correctly with the application's UTC cutoff."""

    orphan = make_cv(token=None, started_at=None, attempts=0)  # server default

    with other_session(test_db) as s:
        assert [r.record_id for r in find_abandoned(s, CV_UPLOADED, ago(-5), 10)] == [orphan]
        assert find_abandoned(s, CV_UPLOADED, ago(60), 10) == []


def test_batch_size_limits_records_per_stage_oldest_first(test_db, make_cv):
    ids = [make_cv(started_at=ago(TIMEOUT + 100 - i)) for i in range(5)]

    with other_session(test_db) as s:
        found = find_abandoned(s, CV_UPLOADED, ago(TIMEOUT), 3)

    assert [r.record_id for r in found] == ids[:3]


# ---------------------------------------------------------------------
# Guarded reclaim and final failure
# ---------------------------------------------------------------------


def test_reclaim_of_claimed_record_succeeds_once(test_db, make_cv):
    token = new_token()
    doc = make_cv(token=token, attempts=1)
    seen = record(doc, CV_UPLOADED, token, 1)
    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        first = reclaim(s, seen, cutoff)
        second = reclaim(s, seen, cutoff)

    assert first is not None and second is None
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_token == first[0] != token
    assert stored.processing_attempts == 2
    assert first[1].file_path == stored.file_path


@pytest.mark.parametrize(
    "change",
    [
        {"processing_token": "someone-else"},
        {"processing_status": "processed"},
        {"processing_attempts": 2},
        {"processing_started_at": "now"},  # the owner renewed its claim
    ],
)
def test_reclaim_misses_when_record_changed(test_db, make_cv, change):
    token = new_token()
    doc = make_cv(token=token, attempts=1)
    if change.get("processing_started_at") == "now":
        change = {"processing_started_at": utc_now()}
    set_columns(test_db, CVDocument, doc, **change)

    with other_session(test_db) as s:
        assert reclaim(s, record(doc, CV_UPLOADED, token, 1), ago(TIMEOUT)) is None


def test_reclaim_of_orphan_uses_created_at(test_db, make_cv):
    old_orphan = make_cv(token=None, started_at=None, attempts=0, created_at=ago(TIMEOUT + 60))
    young_orphan = make_cv(token=None, started_at=None, attempts=0, created_at=ago(30))
    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        assert reclaim(s, record(young_orphan, CV_UPLOADED, None, 0), cutoff) is None
        won = reclaim(s, record(old_orphan, CV_UPLOADED, None, 0), cutoff)
        # A second reclaim of the orphan form no longer matches: token set.
        assert reclaim(s, record(old_orphan, CV_UPLOADED, None, 0), cutoff) is None

    assert won is not None
    stored = db_row(test_db, CVDocument, old_orphan)
    assert stored.processing_token == won[0]
    assert stored.processing_attempts == 1


def test_final_failure_of_claimed_record_is_guarded(test_db, make_cv):
    token = new_token()
    doc = make_cv("text_extracted", token=token, attempts=3, text=CV_TEXT, data={"partial": True})
    seen = record(doc, CV_TEXT_EXTRACTED, token, 3)
    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        assert not finalize(s, record(doc, CV_TEXT_EXTRACTED, "wrong", 3), cutoff)
        assert not finalize(s, record(doc, CV_TEXT_EXTRACTED, token, 2), cutoff)
        assert finalize(s, seen, cutoff)
        assert not finalize(s, seen, cutoff)  # status changed: no second write

    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "extraction_failed"
    assert stored.extracted_data is None
    assert stored.processing_token is None and stored.processing_started_at is None
    assert stored.processing_attempts == 3


def test_final_failure_of_orphan_is_guarded(test_db, make_cv):
    doc = make_cv(token=None, started_at=None, attempts=3, created_at=ago(TIMEOUT + 60))
    young = make_cv(token=None, started_at=None, attempts=3, created_at=ago(30))
    cutoff = ago(TIMEOUT)

    with other_session(test_db) as s:
        assert not finalize(s, record(young, CV_UPLOADED, None, 3), cutoff)
        assert finalize(s, record(doc, CV_UPLOADED, None, 3), cutoff)
        # The orphan form keeps token NULL; the status guard stops a repeat.
        assert not finalize(s, record(doc, CV_UPLOADED, None, 3), cutoff)

    assert db_row(test_db, CVDocument, doc).processing_status == "failed"
    assert db_row(test_db, CVDocument, young).processing_status == "uploaded"


# ---------------------------------------------------------------------
# Resuming at the right stage
# ---------------------------------------------------------------------


def test_recovery_resumes_uploaded_cv_with_parse_then_ai(test_db, make_cv, parser, cv_ai):
    doc = make_cv()

    result = run_pass(test_db)

    assert (result.recovered, result.finalized, result.errors) == (1, 0, 0)
    assert (parser.calls, cv_ai.calls) == (1, 1)
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "processed"
    assert stored.extracted_data["full_name"] == "Test Candidate"
    assert stored.processing_token is None and stored.processing_attempts == 2


def test_recovery_resumes_text_extracted_cv_without_parsing(test_db, make_cv, parser, cv_ai):
    received = []
    cv_ai.result = lambda text: received.append(text) or CVExtraction(full_name="Test Candidate")
    doc = make_cv("text_extracted", text=CV_TEXT)

    run_pass(test_db)

    assert parser.calls == 0
    assert received == [CV_TEXT]  # the stored text
    assert db_row(test_db, CVDocument, doc).processing_status == "processed"


def test_recovery_resumes_pending_job(test_db, make_job, job_ai):
    job = make_job()

    run_pass(test_db)

    stored = db_row(test_db, JobDescription, job)
    assert job_ai.calls == 1
    assert stored.processing_status == "processed"
    assert stored.extracted_data["required_skills"] == ["Python"]
    assert stored.processing_token is None and stored.processing_attempts == 2


def test_recovery_adopts_unclaimed_orphan(test_db, make_cv, parser, cv_ai):
    doc = make_cv(token=None, started_at=None, attempts=0, created_at=ago(TIMEOUT + 60))

    run_pass(test_db)

    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "processed" and stored.processing_attempts == 1


def test_finished_records_are_never_touched(test_db, make_cv, make_job, parser, cv_ai, job_ai):
    old = ago(TIMEOUT + 60)
    for status in ("processed", "failed", "extraction_failed"):
        make_cv(status, token=None, started_at=None, created_at=old)
    make_job("extraction_failed", token=None, started_at=None, created_at=old)

    result = run_pass(test_db)

    assert result.scanned == 0
    assert (parser.calls, cv_ai.calls, job_ai.calls) == (0, 0, 0)


# ---------------------------------------------------------------------
# Attempts: 2 and 3 may start; never 4
# ---------------------------------------------------------------------


def test_attempts_two_and_three_then_final_failure(test_db, make_cv, cv_ai, log_capture):
    attempts_seen = []
    doc = make_cv("text_extracted", text=CV_TEXT, attempts=1)

    def crash(_):
        # The recovering run dies mid-AI call: its claim stays behind.
        attempts_seen.append(db_row(test_db, CVDocument, doc).processing_attempts)
        raise ProcessingCancelledError("simulated crash")

    cv_ai.during = crash

    for _ in range(2):
        run_pass(test_db)
        set_columns(test_db, CVDocument, doc, processing_started_at=expired())

    assert attempts_seen == [2, 3]
    assert cv_ai.calls == 2

    result = run_pass(test_db)

    assert result.finalized == 1 and result.recovered == 0
    assert cv_ai.calls == 2  # attempt 4 never started
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "extraction_failed"
    assert stored.processing_token is None
    assert stored.processing_attempts == 3

    [log] = log_capture.find("Processing abandoned after max attempts")
    assert log["record_id"] == doc and log["final_status"] == "extraction_failed"
    assert CV_TEXT not in log_capture.text


@pytest.mark.parametrize(
    "stage_key, final",
    [
        ("cv_uploaded", "failed"),
        ("cv_text_extracted", "extraction_failed"),
        ("job_pending", "extraction_failed"),
    ],
)
def test_final_status_per_stage(test_db, make_cv, make_job, parser, cv_ai, job_ai, stage_key, final):
    if stage_key == "job_pending":
        model, record_id = JobDescription, make_job(attempts=3)
    elif stage_key == "cv_uploaded":
        model, record_id = CVDocument, make_cv(attempts=3)
    else:
        model, record_id = CVDocument, make_cv("text_extracted", text=CV_TEXT, attempts=3)

    run_pass(test_db)

    assert (parser.calls, cv_ai.calls, job_ai.calls) == (0, 0, 0)
    stored = db_row(test_db, model, record_id)
    assert stored.processing_status == final and stored.processing_token is None


def test_attempt_that_failed_normally_is_not_retried(test_db, make_cv, parser, cv_ai):
    def ai_error(_):
        raise RuntimeError("provider down")

    cv_ai.during = ai_error
    doc = make_cv("text_extracted", text=CV_TEXT, attempts=1)

    run_pass(test_db)  # attempt 2 runs and fails normally
    run_pass(test_db)  # nothing left to recover

    assert cv_ai.calls == 1
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "extraction_failed"
    assert stored.processing_token is None and stored.processing_attempts == 2


# ---------------------------------------------------------------------
# Old owners and stale results
# ---------------------------------------------------------------------


def test_text_write_renews_the_claim(test_db, make_cv, parser, cv_ai):
    token = new_token()
    doc = make_cv(token=token, started_at=ago(TIMEOUT - 10))  # nearly expired
    renewed = []
    cv_ai.during = lambda _: renewed.append(db_row(test_db, CVDocument, doc))

    cv_processing.run_cv_processing(test_db, doc, token, file_path="x", file_type="pdf", candidate_id=1)

    started = renewed[0].processing_started_at.replace(tzinfo=None)
    assert started > ago(5).replace(tzinfo=None)


def test_healthy_owner_reclaimed_while_parsing_makes_no_ai_call(test_db, make_cv, parser, cv_ai, log_capture):
    token = new_token()
    doc = make_cv(token=token, started_at=ago(10))

    def slow_parse(call_number):
        if call_number == 1:
            # The original owner's parse is so slow its claim expires,
            # and recovery takes the document over meanwhile.
            set_columns(test_db, CVDocument, doc, processing_started_at=expired())
            run_pass(test_db)

    parser.during = slow_parse

    cv_processing.run_cv_processing(test_db, doc, token, file_path="x", file_type="pdf", candidate_id=1)

    assert parser.calls == 2  # parsed twice (owner + recovery)
    assert cv_ai.calls == 1  # but the owner never reached the AI
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "processed" and stored.processing_attempts == 2
    assert log_capture.find("Stale processing result discarded")


def test_old_owner_result_after_reclaim_is_discarded(test_db, make_cv, cv_ai, log_capture):
    token = new_token()
    doc = make_cv("text_extracted", token=token, started_at=ago(10), text=CV_TEXT)
    # The nested recovery call returns first, then the paused owner's.
    results = iter([CVExtraction(full_name="Recovered"), CVExtraction(full_name="Old Owner")])
    cv_ai.result = lambda text: next(results)

    def paused_owner(call_number):
        if call_number == 1:
            # The owner is paused past the timeout; recovery completes.
            set_columns(test_db, CVDocument, doc, processing_started_at=expired())
            run_pass(test_db)

    cv_ai.during = paused_owner

    # The owner's AI call returns after recovery wrote its result.
    cv_processing.run_cv_ai_extraction(test_db, doc, token, CV_TEXT, candidate_id=1)

    stored = db_row(test_db, CVDocument, doc)
    assert cv_ai.calls == 2
    # Recovery wrote first; the owner's later write was discarded.
    assert stored.extracted_data["full_name"] == "Recovered"
    assert stored.processing_token is None
    assert log_capture.find("Stale processing result discarded")


def test_edit_during_recovery_wins(test_db, make_job, job_ai, log_capture):
    job = make_job()

    def edit_lands(call_number):
        if call_number == 1:
            # A company edit commits while recovery waits on the AI.
            set_columns(
                test_db,
                JobDescription,
                job,
                original_description=JOB_V2,
                processing_status="pending",
                processing_token=new_token(),
                processing_started_at=utc_now(),
                processing_attempts=1,
            )

    job_ai.during = edit_lands

    run_pass(test_db)

    stored = db_row(test_db, JobDescription, job)
    assert stored.processing_status == "pending"  # the edit's run owns it
    assert stored.extracted_data is None  # recovery wrote nothing
    assert stored.processing_attempts == 1
    assert log_capture.find("Stale processing result discarded")


def test_old_token_cannot_write_when_only_the_token_changed(test_db, make_cv):
    """The fencing token alone stops a stale operation.

    Status, attempt count and expiry stay exactly as the old operation
    saw them; only the token differs. Every guarded write that uses the
    old token must update zero rows."""

    token_a, token_b = new_token(), new_token()
    doc = make_cv("text_extracted", token=token_a, attempts=1, text=CV_TEXT)
    seen_by_old = record(doc, CV_TEXT_EXTRACTED, token_a, 1)
    cutoff = ago(TIMEOUT)

    # A newer operation takes over: same status, same attempt count,
    # claim still old enough to look expired. Only the token changes.
    set_columns(test_db, CVDocument, doc, processing_token=token_b, extracted_text="Newer operation text.")

    with other_session(test_db) as s:
        assert reclaim(s, seen_by_old, cutoff) is None
        assert finalize(s, seen_by_old, cutoff) is False
        assert (
            write_if_owner(
                s,
                CVDocument,
                doc,
                token_a,
                release=True,
                processing_status="processed",
                extracted_data={"full_name": "Stale"},
            )
            is False
        )

    row = db_row(test_db, CVDocument, doc)
    assert row.processing_token == token_b
    assert row.processing_status == "text_extracted"
    assert row.processing_attempts == 1
    assert row.extracted_text == "Newer operation text."
    assert row.extracted_data is None

    # The newer operation still owns the record and can finish it.
    with other_session(test_db) as s:
        assert write_if_owner(
            s,
            CVDocument,
            doc,
            token_b,
            release=True,
            processing_status="processed",
            extracted_data={"full_name": "Newer"},
        )

    row = db_row(test_db, CVDocument, doc)
    assert row.extracted_data == {"full_name": "Newer"}
    assert row.processing_token is None


def test_final_failure_loses_to_a_concurrent_edit(test_db, make_job):
    token = new_token()
    job = make_job(token=token, attempts=3)
    seen = record(job, JOB_PENDING, token, 3)
    set_columns(
        test_db,
        JobDescription,
        job,
        processing_token=new_token(),
        processing_started_at=utc_now(),
        processing_attempts=1,
    )

    with other_session(test_db) as s:
        assert not finalize(s, seen, ago(TIMEOUT))

    assert db_row(test_db, JobDescription, job).processing_status == "pending"


# ---------------------------------------------------------------------
# Cancellation (shutdown)
# ---------------------------------------------------------------------


class SlowClient:
    """Stands in for the OpenAI client: one call that takes a while."""

    def __init__(self, seconds):
        self.started = threading.Event()
        self.responses = SimpleNamespace(parse=self._parse)
        self._seconds = seconds

    def _parse(self, **kwargs):
        self.started.set()
        time.sleep(self._seconds)
        return SimpleNamespace(output_parsed=CVExtraction(full_name="Too Late"))


def test_stop_during_ai_call_writes_nothing(test_db, make_cv, monkeypatch, log_capture):
    slow = SlowClient(seconds=3.0)
    monkeypatch.setattr(cv_ai_extractor, "get_openai_client", lambda: slow)
    doc = make_cv("text_extracted", text=CV_TEXT, attempts=1)

    worker = RecoveryWorker(
        interval_seconds=3600,
        run_pass=lambda stop_event: run_pass(test_db, stop_event),
    )
    worker.start()
    assert slow.started.wait(5)

    began = time.perf_counter()
    stopped = worker.stop(grace_seconds=2.0)
    elapsed = time.perf_counter() - began

    assert stopped and not worker.thread.is_alive()
    assert elapsed < 1.0  # stopped at a checkpoint, not after the 3 s call

    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_status == "text_extracted"  # not extraction_failed
    assert stored.extracted_data is None
    assert stored.processing_token is not None  # claim kept: expires later
    assert stored.processing_attempts == 2
    assert not log_capture.find("AI extraction failed")
    [summary] = log_capture.find("Processing recovery pass finished")
    assert summary["cancelled"] is True


def test_cancellation_check_inside_ai_deadline_wait():
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()

    began = time.perf_counter()
    with cancellation_scope(stop), pytest.raises(ProcessingCancelledError):
        openai_client.call_with_deadline(lambda timeout: time.sleep(2), operation="test")

    assert time.perf_counter() - began < 1.0


def test_requests_without_a_cancel_event_are_unaffected():
    assert openai_client.call_with_deadline(lambda timeout: "ok", operation="test") == "ok"


def test_stop_before_a_record_writes_nothing(test_db, make_cv, parser, cv_ai):
    doc = make_cv()
    stop = threading.Event()
    stop.set()

    result = run_pass(test_db, stop)

    assert result.cancelled and result.recovered == 0
    stored = db_row(test_db, CVDocument, doc)
    assert stored.processing_attempts == 1 and stored.processing_status == "uploaded"


# ---------------------------------------------------------------------
# Worker resilience, startup hook, settings, script
# ---------------------------------------------------------------------


def test_one_failing_record_does_not_stop_the_pass(test_db, make_job, job_ai, monkeypatch, log_capture):
    first, second = make_job(started_at=ago(TIMEOUT + 200)), make_job()
    real = recovery.run_job_description_extraction

    def flaky(db, record_id, *args, **kwargs):
        if record_id == first:
            raise RuntimeError("database glitch with secret parameters")
        return real(db, record_id, *args, **kwargs)

    monkeypatch.setattr(recovery, "run_job_description_extraction", flaky)

    result = run_pass(test_db)

    assert (result.recovered, result.errors) == (1, 1)
    assert db_row(test_db, JobDescription, second).processing_status == "processed"
    [error] = log_capture.find("Processing recovery failed")
    assert error["error_type"] == "RuntimeError"
    assert "secret parameters" not in log_capture.text


def test_worker_survives_a_failing_pass(log_capture):
    calls = []

    def failing_pass(stop_event):
        calls.append(1)
        raise ConnectionError("database down")

    worker = RecoveryWorker(interval_seconds=0.05, run_pass=failing_pass)
    worker.start()
    time.sleep(0.3)
    assert worker.stop(grace_seconds=1.0)

    assert len(calls) >= 2
    assert log_capture.find("Processing recovery pass failed")[0]["error_type"] == "ConnectionError"


def test_app_starts_and_stops_worker_when_enabled(monkeypatch):
    passes = []

    def fake_pass(stop_event):
        passes.append(stop_event)
        return recovery.RecoveryResult()

    monkeypatch.setattr(settings, "PROCESSING_RECOVERY_ENABLED", True)
    monkeypatch.setattr(
        "app.main.RecoveryWorker",
        # Both workers (processing recovery, email outbox) run the fake pass.
        lambda interval_seconds, run_pass=None, name="processing-recovery": RecoveryWorker(
            interval_seconds=interval_seconds, run_pass=fake_pass, name=name
        ),
    )

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        threads = [t for t in threading.enumerate() if t.name == "processing-recovery"]
        assert len(threads) == 1
        threads += [t for t in threading.enumerate() if t.name == "email-outbox"]
        assert len(threads) == 2

    for thread in threads:
        thread.join(1)
        assert not thread.is_alive()
    assert len(passes) >= 1 and passes[0].is_set()


def test_app_does_not_start_worker_when_disabled():
    with TestClient(app) as client:
        client.get("/health")
        assert not [t for t in threading.enumerate() if t.name in ("processing-recovery", "email-outbox")]


REQUIRED = {"DATABASE_URL": "postgresql+psycopg://u:p@127.0.0.1:1/db", "JWT_SECRET_KEY": "x"}


@pytest.fixture
def isolated_env(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


def test_recovery_setting_defaults(isolated_env):
    loaded = load_settings(_env_file=None, **REQUIRED)
    assert loaded.PROCESSING_RECOVERY_ENABLED is True
    assert loaded.PROCESSING_RECOVERY_TIMEOUT_SECONDS == 600
    assert loaded.PROCESSING_RECOVERY_INTERVAL_SECONDS == 60
    assert loaded.PROCESSING_RECOVERY_BATCH_SIZE == 10
    assert loaded.PROCESSING_MAX_ATTEMPTS == 3
    assert loaded.PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS == 5


@pytest.mark.parametrize("timeout", [100, 132, 192, 222])
def test_recovery_timeout_must_exceed_ai_deadline_timeout_and_margin(isolated_env, timeout):
    # Defaults: 132 s deadline + 60 s per-request timeout + 30 s margin.
    with pytest.raises(ConfigurationError, match="PROCESSING_RECOVERY_TIMEOUT_SECONDS"):
        load_settings(_env_file=None, PROCESSING_RECOVERY_TIMEOUT_SECONDS=timeout, **REQUIRED)


def test_recovery_timeout_just_above_the_minimum_is_accepted(isolated_env):
    loaded = load_settings(_env_file=None, PROCESSING_RECOVERY_TIMEOUT_SECONDS=223, **REQUIRED)
    assert loaded.PROCESSING_RECOVERY_TIMEOUT_SECONDS == 223


def test_generation_retry_setting_is_bounded(isolated_env):
    assert load_settings(_env_file=None, **REQUIRED).OPENAI_GENERATION_MAX_RETRIES == 0
    with pytest.raises(ConfigurationError, match="OPENAI_GENERATION_MAX_RETRIES"):
        load_settings(_env_file=None, OPENAI_GENERATION_MAX_RETRIES=2, **REQUIRED)


@pytest.mark.parametrize(
    "name, value",
    [
        ("PROCESSING_RECOVERY_INTERVAL_SECONDS", 0),
        ("PROCESSING_RECOVERY_BATCH_SIZE", 0),
        ("PROCESSING_RECOVERY_BATCH_SIZE", 101),
        ("PROCESSING_MAX_ATTEMPTS", 0),
        ("PROCESSING_MAX_ATTEMPTS", 11),
        ("PROCESSING_RECOVERY_SHUTDOWN_GRACE_SECONDS", -1),
    ],
)
def test_recovery_setting_bounds(isolated_env, name, value):
    with pytest.raises(ConfigurationError, match=name):
        load_settings(_env_file=None, **{name: value}, **REQUIRED)


def test_script_runs_one_pass_and_prints_counts_only(monkeypatch, capsys):
    from scripts import recover_processing

    monkeypatch.setattr(recover_processing, "configure_logging", lambda *a: None)
    monkeypatch.setattr(
        recover_processing,
        "run_recovery_pass",
        lambda stop_event: recovery.RecoveryResult(scanned=3, recovered=2, finalized=1),
    )

    assert recover_processing.main() == 0
    assert capsys.readouterr().out.strip() == ("scanned=3 recovered=2 finalized=1 skipped=0 errors=0 cancelled=False")


def test_script_reports_failure_without_details(monkeypatch, capsys):
    from scripts import recover_processing

    def broken(stop_event):
        raise ConnectionError("postgresql://user:secret@host/db unreachable")

    monkeypatch.setattr(recover_processing, "configure_logging", lambda *a: None)
    monkeypatch.setattr(recover_processing, "run_recovery_pass", broken)

    assert recover_processing.main() == 1
    output = capsys.readouterr().out
    assert output.strip() == "Recovery failed: ConnectionError"
    assert "secret" not in output
