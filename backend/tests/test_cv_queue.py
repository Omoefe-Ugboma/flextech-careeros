"""Uploads are answered at once and read in order of arrival
(CV_QUEUE_ENABLED). Synthetic files; the AI and parser are stand-ins."""

import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

import app.api.candidates as candidates_api
import app.services.cv.processing as cv_processing
from app.core.config import settings
from app.models import CVDocument
from app.services.processing import cv_queue


@pytest.fixture
def queue(client, authenticated_client, test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CV_QUEUE_ENABLED", True)
    _, headers = authenticated_client()
    body = {"full_name": "Synthetic Uploader", "email": "uploader@example.com"}
    candidate = client.post("/api/v1/candidates", json=body, headers=headers).json()["id"]
    read, stored = [], []

    def save(file):
        path = tmp_path / f"{len(stored)}.pdf"
        path.write_bytes(b"%PDF-1.4 synthetic")
        stored.append(path)
        return {"original_filename": file.filename, "stored_filename": path.name, "file_path": str(path),
                "file_type": "pdf", "file_size": 18}  # fmt: skip

    def extract(path):
        read.append(path)
        return "Synthetic CV"

    monkeypatch.setattr(candidates_api, "save_cv_file", save)
    monkeypatch.setattr(cv_processing, "extract_cv_text", extract)
    monkeypatch.setattr(
        cv_processing, "extract_candidate_information", lambda text: SimpleNamespace(model_dump=lambda mode: {})
    )

    def upload(name="cv.pdf"):
        return client.post(
            f"/api/v1/candidates/{candidate}/cv",
            data={"data_acknowledgement": "synthetic_data"},
            files={"file": (name, b"%PDF-1.4 synthetic", "application/pdf")},
            headers=headers,
        )

    def rows():
        test_db.expire_all()
        return test_db.scalars(select(CVDocument).order_by(CVDocument.id)).all()

    factory = sessionmaker(bind=test_db.get_bind(), autoflush=False)
    return SimpleNamespace(
        upload=upload, rows=rows, read=read, stored=stored, factory=factory, headers=headers, client=client,
        run=lambda **kw: cv_queue.run_queue_pass(session_factory=factory, **kw),
    )  # fmt: skip


def test_an_upload_is_answered_before_it_is_read(queue):
    answer = queue.upload()
    assert answer.status_code == 201 and answer.json()["processing_status"] == "uploaded"
    assert queue.read == []
    row = queue.rows()[0]
    assert (row.processing_token, row.processing_attempts) == (None, 0)
    assert queue.run().processed == 1
    row = queue.rows()[0]
    assert (row.processing_status, row.processing_token, row.processing_attempts) == ("processed", None, 1)


def test_without_the_setting_uploads_are_read_as_before(queue, monkeypatch):
    monkeypatch.setattr(settings, "CV_QUEUE_ENABLED", False)
    assert queue.upload().json()["processing_status"] == "processed"


def test_many_uploads_are_all_read_in_order(queue):
    for n in range(12):
        assert queue.upload(f"cv-{n}.pdf").status_code == 201
    assert queue.run().processed == 12
    assert queue.read == [str(path) for path in queue.stored]
    assert {row.processing_status for row in queue.rows()} == {"processed"}


def test_a_cv_that_finds_the_parser_busy_waits_without_losing_an_attempt(queue, monkeypatch):
    from app.services.cv import text_extractor

    works = cv_processing.extract_cv_text
    queue.upload()

    def busy(path):
        raise text_extractor.DocumentParseError("parse_busy")

    monkeypatch.setattr(cv_processing, "extract_cv_text", busy)
    for _ in range(5):  # more often than the attempts a CV has
        queue.run()
        row = queue.rows()[0]
        assert (row.processing_status, row.processing_token, row.processing_attempts) == ("uploaded", None, 0)
    monkeypatch.setattr(cv_processing, "extract_cv_text", works)
    queue.run()
    assert queue.rows()[0].processing_status == "processed"


def test_a_cv_that_finds_the_ai_busy_keeps_its_text_and_waits(queue, monkeypatch):
    from app.integrations.openai_client import AIBusyError

    works = cv_processing.extract_candidate_information
    queue.upload()

    def busy(text):
        raise AIBusyError()

    monkeypatch.setattr(cv_processing, "extract_candidate_information", busy)
    for _ in range(5):
        result = queue.run()
        row = queue.rows()[0]
        assert (result.processed, result.waiting) == (0, 1)
        assert (row.processing_status, row.processing_token, row.processing_attempts) == ("text_extracted", None, 0)
    monkeypatch.setattr(cv_processing, "extract_candidate_information", works)
    assert queue.run().processed == 1
    assert queue.rows()[0].processing_status == "processed" and len(queue.read) == 1  # read once only


def test_an_ai_failure_that_is_not_busyness_still_fails(queue, monkeypatch):
    def broken(text):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", broken)
    queue.upload()
    assert queue.run().waiting == 0
    assert queue.rows()[0].processing_status == "extraction_failed"


def test_the_worker_comes_back_soon_when_something_had_to_wait(monkeypatch):
    monkeypatch.setattr(cv_queue, "RETRY_SECONDS", 0.05)
    passes = []
    monkeypatch.setattr(
        cv_queue, "run_queue_pass", lambda **kw: passes.append(1) or cv_queue.QueueResult(waiting=int(len(passes) < 3))
    )
    worker = cv_queue.QueueWorker(interval_seconds=3600, name="cv-queue-test")
    worker.start()
    time.sleep(1)
    assert worker.stop(5) and len(passes) == 3


def test_an_unexpected_failure_does_not_stop_the_queue(queue, monkeypatch, log_capture):
    queue.upload(), queue.upload()
    real = cv_queue.process_cv_document
    first = queue.rows()[0].id

    def fails_once(db, document_id):
        if document_id == first:
            raise RuntimeError("Synthetic CV text")
        return real(db, document_id)

    monkeypatch.setattr(cv_queue, "process_cv_document", fails_once)
    result = queue.run()
    assert (result.processed, result.errors) == (1, 1)
    assert "Synthetic CV text" not in log_capture.text


def test_a_deleted_cv_is_passed_over(queue):
    document = queue.upload().json()["id"]
    assert queue.client.delete(f"/api/v1/candidates/me/cvs/{document}", headers=queue.headers).status_code < 300
    assert queue.run().processed == 0 and queue.read == []


def test_stopping_leaves_the_rest_for_the_next_start(queue):
    queue.upload(), queue.upload()
    stop = threading.Event()
    stop.set()
    assert queue.run(stop_event=stop).processed == 0
    assert {row.processing_status for row in queue.rows()} == {"uploaded"}
    assert queue.run().processed == 2


def test_the_worker_wakes_for_an_upload_and_stops_quickly(monkeypatch):
    passes = threading.Semaphore(0)
    worker = cv_queue.QueueWorker(interval_seconds=3600, name="cv-queue-test")

    def one_pass(*, stop_event):
        passes.release()
        return cv_queue.QueueResult()

    monkeypatch.setattr(worker, "_run_pass", one_pass)
    worker.start()
    assert passes.acquire(timeout=5)  # at start
    cv_queue.wake()
    assert passes.acquire(timeout=5)  # for the upload, not an hour later
    started = time.monotonic()
    assert worker.stop(5) and time.monotonic() - started < 2
