"""
CV and job description processing (Step 3a), on SQLite:

* response contracts are unchanged and never expose claim columns;
* every status transition, with the claim always released at the end;
* no transaction is open while text extraction or the AI call runs;
* a record can only be claimed once;
* a stale result never overwrites newer data;
* the upload route does not block the event loop.

Real concurrency (separate connections, row locks) is covered on
PostgreSQL in test_processing_postgres.py.
"""

import inspect
import time

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api import candidates as candidates_api
from app.integrations.openai_client import AIDeadlineExceededError
from app.main import app
from app.models.candidate import Candidate
from app.models.cv_document import CVDocument
from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.schemas.cv_document import CVDocumentRead
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import (
    JobDescriptionExtraction,
    JobDescriptionRead,
)
from app.services.cv import file_service
from app.services.cv import processing as cv_processing
from app.services.job_description import processing as job_processing
from app.services.processing import claims


# Synthetic test content only; no real CVs or personal data.
CV_TEXT = "Test Candidate. Skills: Python, FastAPI."
JOB_V1 = "Version one: we need a Python developer with FastAPI experience."
UPLOAD_FILES = {"file": ("synthetic.pdf", b"%PDF-1.4", "application/pdf")}
JOB_V2 = "Version two: we need a Go developer with Kubernetes experience."


def other_session(db: Session) -> Session:
    """A second, independent session on the same test database."""
    return Session(bind=db.get_bind())


def db_row(db: Session, model, record_id: int):
    """Fresh copy of a row as stored, detached so it stays readable
    after the read transaction ends."""
    db.expire_all()
    row = db.get(model, record_id)
    db.expunge(row)
    db.commit()
    return row


# ---------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------

@pytest.fixture
def candidate_headers(client, test_db, authenticated_client):
    user, headers = authenticated_client()

    candidate = Candidate(
        user_id=user.id,
        full_name="Test Candidate",
        email="candidate@example.com",
    )
    test_db.add(candidate)
    test_db.commit()

    return candidate.id, headers


@pytest.fixture
def upload(client, candidate_headers, monkeypatch, tmp_path):
    candidate_id, headers = candidate_headers

    stored = tmp_path / "synthetic.pdf"
    stored.write_bytes(b"%PDF-1.4 synthetic")

    def fake_save(file):
        return {
            "original_filename": "synthetic.pdf",
            "stored_filename": "synthetic_unique.pdf",
            "file_path": str(stored),
            "file_type": "pdf",
            "file_size": 18,
        }

    monkeypatch.setattr(candidates_api, "save_cv_file", fake_save)
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: CV_TEXT)

    url = f"/api/v1/candidates/{candidate_id}/cv"

    def do_upload():
        return client.post(url, files=UPLOAD_FILES, headers=headers)

    do_upload.url = url
    do_upload.headers = headers
    return do_upload


@pytest.fixture
def company(client, test_db, authenticated_client):
    user, headers = authenticated_client(email="admin@example.com")

    organization = Organization(
        name="Example Company",
        company_email="company@example.com",
        is_active=True,
        is_verified=True,
    )
    test_db.add(organization)
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            role="company_admin",
            membership_status="active",
        )
    )
    test_db.commit()

    return organization.id, headers


def extraction_for(description: str) -> JobDescriptionExtraction:
    skill = "Python" if "Python" in description else "Go"
    return JobDescriptionExtraction(required_skills=[skill])


@pytest.fixture
def create_job(client, company, monkeypatch):
    organization_id, headers = company

    monkeypatch.setattr(
        job_processing, "extract_job_requirements", extraction_for
    )

    def do_create(description=JOB_V1):
        return client.post(
            "/api/v1/job-descriptions",
            params={"organization_id": organization_id},
            json={"job_title": "Developer", "original_description": description},
            headers=headers,
        )

    def do_edit(job_id, **fields):
        return client.patch(
            f"/api/v1/job-descriptions/{job_id}",
            params={"organization_id": organization_id},
            json=fields,
            headers=headers,
        )

    do_create.edit = do_edit
    return do_create


# ---------------------------------------------------------------------
# Execution model
# ---------------------------------------------------------------------

def test_upload_route_and_file_saving_are_synchronous():
    # Sync routes run in the thread pool, never on the event loop.
    assert not inspect.iscoroutinefunction(candidates_api.upload_candidate_cv)
    assert not inspect.iscoroutinefunction(file_service.save_cv_file)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_upload_does_not_block_other_requests(upload, monkeypatch):
    """/health is answered while a CV upload waits 1 s on the AI."""

    import anyio

    events = {}

    def slow_ai(text):
        events["ai_started"] = time.perf_counter()
        time.sleep(1.0)  # a blocking call, like the real OpenAI client
        events["ai_finished"] = time.perf_counter()
        return CVExtraction(full_name="Test Candidate")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", slow_ai)

    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://t") as ac:

        async def run_upload():
            events["upload"] = await ac.post(
                upload.url, files=UPLOAD_FILES, headers=upload.headers
            )

        async with anyio.create_task_group() as tg:
            tg.start_soon(run_upload)

            while "ai_started" not in events:
                await anyio.sleep(0.01)

            health = await ac.get("/health")
            events["health_answered"] = time.perf_counter()

    assert health.status_code == 200
    assert events["upload"].status_code == 201
    # /health was answered while the AI call was still running.
    assert events["health_answered"] < events["ai_finished"]
    assert events["health_answered"] - events["ai_started"] < 0.5


# ---------------------------------------------------------------------
# CV transitions and contract
# ---------------------------------------------------------------------

def test_cv_success_contract_and_claim_released(upload, test_db, monkeypatch):
    monkeypatch.setattr(
        cv_processing,
        "extract_candidate_information",
        lambda text: CVExtraction(full_name="Test Candidate", skills=["Python"]),
    )

    response = upload()

    assert response.status_code == 201
    body = response.json()
    # Same response shape as before; claim columns are never exposed.
    assert set(body) == set(CVDocumentRead.model_fields)
    assert "processing_token" not in body
    assert body["processing_status"] == "processed"
    assert body["extracted_data"]["skills"] == ["Python"]

    row = db_row(test_db, CVDocument, body["id"])
    assert row.extracted_text == CV_TEXT
    assert row.processing_token is None
    assert row.processing_started_at is None


def test_cv_without_text_fails_and_releases_claim(upload, test_db, monkeypatch):
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: "  ")
    ai = []
    monkeypatch.setattr(
        cv_processing, "extract_candidate_information", lambda t: ai.append(t)
    )

    body = upload().json()

    assert body["processing_status"] == "failed"
    assert ai == []
    row = db_row(test_db, CVDocument, body["id"])
    assert row.processing_token is None


def test_unreadable_cv_fails_and_releases_claim(upload, test_db, monkeypatch, log_capture):
    def broken(path):
        raise OSError("cannot parse")

    monkeypatch.setattr(cv_processing, "extract_cv_text", broken)

    body = upload().json()

    assert body["processing_status"] == "failed"
    assert db_row(test_db, CVDocument, body["id"]).processing_token is None
    [record] = log_capture.find("CV text extraction failed")
    assert record["failure_reason"] == "unreadable_document"


def test_cv_ai_failure_and_claim_released(upload, test_db, monkeypatch):
    def fail(text):
        raise RuntimeError("AI down")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", fail)

    body = upload().json()

    assert body["processing_status"] == "extraction_failed"
    assert body["extracted_data"] is None
    row = db_row(test_db, CVDocument, body["id"])
    assert row.processing_token is None
    assert row.extracted_text == CV_TEXT


def test_cv_deadline_is_reported_as_extraction_failure(upload, monkeypatch, log_capture):
    def too_slow(text):
        raise AIDeadlineExceededError("late")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", too_slow)

    body = upload().json()

    assert body["processing_status"] == "extraction_failed"
    [record] = log_capture.find("AI extraction failed")
    assert record["failure_reason"] == "deadline_exceeded"


def test_no_transaction_is_open_during_text_or_ai(upload, test_db, monkeypatch):
    seen = {}

    def text(path):
        seen["during_text"] = test_db.in_transaction()
        return CV_TEXT

    def ai(cv_text):
        seen["during_ai"] = test_db.in_transaction()
        return CVExtraction()

    monkeypatch.setattr(cv_processing, "extract_cv_text", text)
    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    assert upload().status_code == 201
    assert seen == {"during_text": False, "during_ai": False}


# ---------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------

@pytest.fixture
def uploaded_document(test_db, candidate_headers, tmp_path):
    candidate_id, _ = candidate_headers
    document = CVDocument(
        candidate_id=candidate_id,
        original_filename="synthetic.pdf",
        stored_filename="synthetic_claims.pdf",
        file_path=str(tmp_path / "synthetic.pdf"),
        file_type="pdf",
        file_size=1,
        processing_status="uploaded",
    )
    test_db.add(document)
    test_db.commit()
    return document.id


def test_claim_succeeds_once(test_db, uploaded_document):
    first = claims.claim(test_db, CVDocument, uploaded_document, expected_status="uploaded")
    second = claims.claim(test_db, CVDocument, uploaded_document, expected_status="uploaded")

    assert first is not None
    assert second is None
    assert db_row(test_db, CVDocument, uploaded_document).processing_token == first[0]


def test_claim_requires_the_expected_status(test_db, uploaded_document):
    assert claims.claim(
        test_db, CVDocument, uploaded_document, expected_status="processed"
    ) is None


def test_processing_twice_calls_ai_once(test_db, uploaded_document, monkeypatch, log_capture):
    calls = []
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda p: CV_TEXT)
    monkeypatch.setattr(
        cv_processing,
        "extract_candidate_information",
        lambda t: calls.append(t) or CVExtraction(),
    )

    cv_processing.process_cv_document(test_db, uploaded_document)
    cv_processing.process_cv_document(test_db, uploaded_document)

    assert len(calls) == 1
    assert log_capture.find("Processing already claimed")


def test_second_processor_during_ai_does_nothing(test_db, uploaded_document, monkeypatch):
    calls = []
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda p: CV_TEXT)

    def ai(text):
        calls.append(text)
        if len(calls) == 1:
            # Another request tries to process the same CV meanwhile,
            # with its own session.
            with other_session(test_db) as second:
                cv_processing.process_cv_document(second, uploaded_document)
        return CVExtraction(full_name="Test Candidate")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    cv_processing.process_cv_document(test_db, uploaded_document)

    assert len(calls) == 1
    row = db_row(test_db, CVDocument, uploaded_document)
    assert row.processing_status == "processed"
    assert row.processing_token is None


def test_stale_cv_result_is_discarded(test_db, uploaded_document, monkeypatch, log_capture):
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda p: CV_TEXT)

    def ai(text):
        # While the AI runs, the claim passes to someone else.
        with other_session(test_db) as second:
            second.execute(
                update(CVDocument)
                .where(CVDocument.id == uploaded_document)
                .values(processing_token="someone-else")
            )
            second.commit()
        return CVExtraction(full_name="Stale Result")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    cv_processing.process_cv_document(test_db, uploaded_document)

    row = db_row(test_db, CVDocument, uploaded_document)
    assert row.processing_status == "text_extracted"
    assert row.extracted_data is None
    assert row.processing_token == "someone-else"
    [record] = log_capture.find("Stale processing result discarded")
    assert record["cv_document_id"] == uploaded_document


# ---------------------------------------------------------------------
# Job descriptions
# ---------------------------------------------------------------------

def test_job_create_contract_and_claim_released(create_job, test_db):
    response = create_job()

    assert response.status_code == 201
    body = response.json()
    assert set(body) == set(JobDescriptionRead.model_fields)
    assert "processing_token" not in body
    assert body["processing_status"] == "processed"
    assert body["extracted_data"]["required_skills"] == ["Python"]
    assert db_row(test_db, JobDescription, body["id"]).processing_token is None


def test_job_edit_without_new_description_does_not_reprocess(create_job, monkeypatch):
    job_id = create_job().json()["id"]
    calls = []
    monkeypatch.setattr(
        job_processing, "extract_job_requirements", lambda d: calls.append(d)
    )

    response = create_job.edit(job_id, job_title="Senior Developer")

    assert response.status_code == 200
    assert response.json()["processing_status"] == "processed"
    assert calls == []


def test_job_edit_releases_lock_and_transaction_before_ai(create_job, test_db, monkeypatch):
    job_id = create_job().json()["id"]
    seen = {}

    def ai(description):
        seen["in_transaction"] = test_db.in_transaction()
        row = db_row(other_session(test_db), JobDescription, job_id)
        seen["status"], seen["token"] = row.processing_status, row.processing_token
        return extraction_for(description)

    monkeypatch.setattr(job_processing, "extract_job_requirements", ai)

    response = create_job.edit(job_id, original_description=JOB_V2)

    assert seen["in_transaction"] is False
    # The edit (with its claim) was committed before the AI call.
    assert seen["status"] == "pending"
    assert seen["token"] is not None
    body = response.json()
    assert body["processing_status"] == "processed"
    assert body["extracted_data"]["required_skills"] == ["Go"]
    assert db_row(test_db, JobDescription, job_id).processing_token is None


def test_stale_job_extraction_never_overwrites_newer_description(
    create_job, test_db, monkeypatch, log_capture
):
    job_id = create_job().json()["id"]
    newer = {}

    def ai(description):
        # While v1 is being extracted, a newer edit (v2) is committed,
        # exactly as the edit route would: new description, new token.
        newer["token"] = claims.new_token()
        with other_session(test_db) as second:
            second.execute(
                update(JobDescription)
                .where(JobDescription.id == job_id)
                .values(
                    original_description=JOB_V2,
                    extracted_data=None,
                    processing_status="pending",
                    processing_token=newer["token"],
                )
            )
            second.commit()
        return extraction_for(description)  # the v1 result

    monkeypatch.setattr(job_processing, "extract_job_requirements", ai)

    create_job.edit(job_id, original_description=JOB_V1 + " (edited)")

    row = db_row(test_db, JobDescription, job_id)
    assert row.original_description == JOB_V2
    assert row.extracted_data is None  # the v1 result was not written
    assert row.processing_token == newer["token"]
    assert log_capture.find("Stale processing result discarded")

    # The newer edit's own extraction then completes normally.
    monkeypatch.setattr(job_processing, "extract_job_requirements", extraction_for)
    with other_session(test_db) as second:
        job_processing.run_job_description_extraction(
            second, job_id, newer["token"], JOB_V2
        )

    row = db_row(test_db, JobDescription, job_id)
    assert row.processing_status == "processed"
    assert row.extracted_data["required_skills"] == ["Go"]
    assert row.processing_token is None


def test_publish_is_refused_while_processing(create_job, company, client, test_db):
    organization_id, headers = company
    job_id = create_job().json()["id"]

    # Simulate an edit whose extraction is still running.
    test_db.execute(
        update(JobDescription)
        .where(JobDescription.id == job_id)
        .values(processing_status="pending", processing_token="in-progress")
    )
    test_db.commit()

    response = client.post(
        f"/api/v1/job-descriptions/{job_id}/publish",
        params={"organization_id": organization_id},
        headers=headers,
    )

    assert response.status_code == 409
