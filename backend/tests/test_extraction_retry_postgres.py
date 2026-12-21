"""Extraction retry on PostgreSQL (Feature E): the migration's upgrade
and downgrade, its constraints, cascade, and concurrent retry claims.
Opt-in through TEST_DATABASE_URL like the other *_postgres tests."""

import threading

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import Candidate, CVDocument
from app.models.extraction_attempt import ExtractionAttempt
from app.models.user import User
from app.services.processing.claims import claim_for_retry

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine, run_alembic  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

PREVIOUS = "c4e7a1b9d2f5"


def failed_cv(factory) -> int:
    with factory() as db:
        user = User(email="cal@example.com", hashed_password="x", is_active=True)
        db.add(user)
        db.flush()
        cand = Candidate(user_id=user.id, full_name="Cal", email="cal@example.com")
        db.add(cand)
        db.flush()
        cv = CVDocument(
            candidate_id=cand.id,
            original_filename="cv.pdf",
            stored_filename="cv.pdf",
            file_path="storage/cvs/cv.pdf",
            file_type="pdf",
            file_size=1,
            extracted_text="text",
            processing_status="extraction_failed",
            processing_failure_reason="provider_timeout",
            processing_attempts=1,
        )
        db.add(cv)
        db.commit()
        return cv.id


def test_downgrade_and_upgrade_round_trip(pg, pg_engine):
    cv_id = failed_cv(pg)
    run_alembic(pg_engine, command.downgrade, PREVIOUS)
    inspector = inspect(pg_engine)
    assert "extraction_attempts" not in inspector.get_table_names()
    assert "processing_failure_reason" not in {c["name"] for c in inspector.get_columns("cv_documents")}
    with pg_engine.connect() as connection:  # existing rows untouched
        assert connection.execute(
            text("SELECT processing_status FROM cv_documents WHERE id = :i"), {"i": cv_id}
        ).scalar() == ("extraction_failed")
    run_alembic(pg_engine, command.upgrade, "head")
    inspector = inspect(pg_engine)
    assert "extraction_attempts" in inspector.get_table_names()
    for table in ("cv_documents", "job_descriptions"):
        assert "processing_failure_reason" in {c["name"] for c in inspector.get_columns(table)}


def test_constraints_and_cascade(pg):
    cv_id = failed_cv(pg)
    with pg() as db:
        db.add(ExtractionAttempt(attempt=1, trigger="retry", outcome="processed"))  # no record
        with pytest.raises(IntegrityError):
            db.commit()
    with pg() as db:
        db.add(ExtractionAttempt(cv_document_id=cv_id, attempt=1, trigger="cron", outcome="processed"))
        with pytest.raises(IntegrityError):
            db.commit()
    with pg() as db:
        db.add(ExtractionAttempt(cv_document_id=cv_id, attempt=2, trigger="retry", outcome="processed"))
        db.commit()
        db.delete(db.get(CVDocument, cv_id))
        db.commit()
        assert db.scalar(select(ExtractionAttempt)) is None


def test_concurrent_retry_claims_have_one_winner(pg):
    cv_id = failed_cv(pg)
    barrier = threading.Barrier(8)
    results = []

    def attempt():
        with pg() as db:
            barrier.wait()
            results.append(
                claim_for_retry(
                    db,
                    CVDocument,
                    cv_id,
                    from_statuses=("extraction_failed",),
                    resume_status="text_extracted",
                )
            )

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(r is not None for r in results) == 1
    with pg() as db:
        cv = db.get(CVDocument, cv_id)
        assert (cv.processing_status, cv.processing_attempts, cv.processing_failure_reason) == (
            "text_extracted",
            2,
            None,
        )
