"""
CV document processing: text extraction, then AI extraction.

State transitions (processing_status; the claim token is separate):

    upload:  inserted as uploaded + token, attempts = 1 (claimed at birth)
        --no readable text / unreadable--> failed            (token cleared)
        --text found--> text_extracted + token, claim renewed
            --AI ok-----> processed                          (token cleared)
            --AI failed-> extraction_failed, data NULL       (token cleared)

Every write after the claim requires the token. If it no longer
matches, the result is discarded and logged, never written.

Crash recovery (app.services.processing.recovery) reclaims an abandoned
document with a new token and resumes at the stage it stopped in:
``run_cv_processing`` for uploaded, ``run_cv_ai_extraction`` for
text_extracted. Writing text_extracted also renews the claim's start
time, so a healthy owner is never reclaimed during its AI call.

Background runs may be cancelled (app.core.cancellation): the stop is
checked before every write, and a cancelled run writes nothing.

Transactions: the claim, the text result and the AI result are each
one short transaction. Text extraction and the AI call happen with no
transaction open, so no database connection or lock is held while
waiting on them.

Runs entirely in the caller's thread with the caller's session.
"""

import logging

from sqlalchemy.orm import Session

from app.core import alerts
from app.core.cancellation import ProcessingCancelledError, check_cancelled
from app.core.config import settings
from app.integrations.openai_client import log_ai_failure
from app.models.cv_document import CVDocument
from app.services import ai_safety
from app.services.cv.ai_extractor import extract_candidate_information
from app.services.cv.text_extractor import DocumentParseError, extract_cv_text
from app.services.processing.history import record_outcome
from app.services.processing.claims import (
    claim,
    log_already_claimed,
    log_stale_result,
    utc_now,
    write_if_owner,
)


logger = logging.getLogger(__name__)

NO_READABLE_TEXT_MESSAGE = "No readable text was found in the CV."


def _back_to_queue(db: Session, document_id: int, token: str, trigger: str) -> bool:
    """Give the document up unfinished, for a queue worker to take again,
    without counting this attempt: everything was busy, which is not the
    document's fault. False when this deployment has no queue."""
    if not settings.CV_QUEUE_ENABLED or trigger != "automatic":
        return False
    attempts = CVDocument.processing_attempts - 1
    if not write_if_owner(db, CVDocument, document_id, token, release=True, processing_attempts=attempts):
        log_stale_result("cv_processing", cv_document_id=document_id)
    return True


def continue_cv_extraction(db: Session, document_id: int) -> None:
    """Claim a document whose text was read but that waits for the AI."""
    columns = (CVDocument.extracted_text, CVDocument.candidate_id)
    claimed = claim(db, CVDocument, document_id, expected_status="text_extracted", returning=columns)
    if claimed is None:
        log_already_claimed("cv_extraction", cv_document_id=document_id)
        return
    token, row = claimed
    run_cv_ai_extraction(db, document_id, token, row.extracted_text or "", candidate_id=row.candidate_id)


def process_cv_document(db: Session, document_id: int) -> None:
    """Claim an unclaimed uploaded CV document, then process it.

    Uploads are inserted already claimed and use ``run_cv_processing``
    directly; this is the entry point for an uploaded document that
    has no owner.
    """

    claimed = claim(
        db,
        CVDocument,
        document_id,
        expected_status="uploaded",
        returning=(
            CVDocument.file_path,
            CVDocument.file_type,
            CVDocument.candidate_id,
        ),
    )

    if claimed is None:
        log_already_claimed("cv_processing", cv_document_id=document_id)
        return

    token, row = claimed

    run_cv_processing(
        db,
        document_id,
        token,
        file_path=row.file_path,
        file_type=row.file_type,
        candidate_id=row.candidate_id,
    )


def run_cv_processing(
    db: Session,
    document_id: int,
    token: str,
    *,
    file_path: str,
    file_type: str,
    candidate_id: int,
    trigger: str = "automatic",
    requested_by_user_id: int | None = None,
) -> None:
    """Extract text, then AI data, for a document ``token`` owns."""

    # Stage 1: text extraction (no transaction open).
    try:
        extracted_text = extract_cv_text(file_path)

        if not extracted_text.strip():
            raise ValueError(NO_READABLE_TEXT_MESSAGE)

    except Exception as exc:
        # Phase 4.1: a fixed code from the bounded parser.
        reason = (
            exc.reason
            if isinstance(exc, DocumentParseError)
            else "no_readable_text"
            if isinstance(exc, ValueError) and str(exc) == NO_READABLE_TEXT_MESSAGE
            else "unreadable_document"
        )
        # Only the exception type is logged: parser messages can
        # quote document content.
        logger.warning(
            "CV text extraction failed",
            extra={
                "operation": "cv_text_extraction",
                "failure_reason": reason,
                "error_type": type(exc).__name__,
                "cv_document_id": document_id,
                "candidate_id": candidate_id,
                "file_type": file_type,
            },
        )

        check_cancelled()

        if reason == "parse_busy" and _back_to_queue(db, document_id, token, trigger):
            return

        alerts.monitor.failed("server_busy" if reason == "parse_busy" else "cv_reading_failing", detail=reason)

        if not write_if_owner(
            db,
            CVDocument,
            document_id,
            token,
            release=True,
            processing_status="failed",
            processing_failure_reason=reason,
        ):
            log_stale_result("cv_text_extraction", cv_document_id=document_id)
        else:
            record_outcome(
                db,
                CVDocument,
                document_id,
                outcome="failed",
                failure_reason=reason,
                trigger=trigger,
                requested_by_user_id=requested_by_user_id,
            )

        return

    check_cancelled()

    alerts.monitor.worked("cv_reading_failing")

    # Renewing processing_started_at gives the AI stage a full recovery
    # timeout, so a slow parse cannot get a healthy owner reclaimed
    # in the middle of its AI call.
    if not write_if_owner(
        db,
        CVDocument,
        document_id,
        token,
        release=False,
        extracted_text=extracted_text,
        processing_status="text_extracted",
        processing_started_at=utc_now(),
    ):
        # Lost the claim (e.g. reclaimed while parsing): stop before
        # spending an AI call on a document someone else now owns.
        log_stale_result("cv_text_extraction", cv_document_id=document_id)
        return

    run_cv_ai_extraction(
        db,
        document_id,
        token,
        extracted_text,
        candidate_id=candidate_id,
        trigger=trigger,
        requested_by_user_id=requested_by_user_id,
    )


def run_cv_ai_extraction(
    db: Session,
    document_id: int,
    token: str,
    extracted_text: str,
    *,
    candidate_id: int,
    trigger: str = "automatic",
    requested_by_user_id: int | None = None,
) -> None:
    """AI extraction for a text_extracted document ``token`` owns.

    Writes extracted_data only: approved_data and review_status are
    never touched, so a retry can never overwrite approved information.
    """

    # Stage 2: AI extraction (no transaction open).
    try:
        information = extract_candidate_information(extracted_text)
        result = {
            "extracted_data": ai_safety.with_review(
                information.model_dump(mode="json"), extracted_text, ai_safety.cv_values
            ),
            "processing_status": "processed",
            "processing_failure_reason": None,
        }

    except ProcessingCancelledError:
        raise  # a shutdown, not an AI failure: write nothing

    except Exception as exc:
        reason = log_ai_failure(
            logger,
            "cv_extraction",
            exc,
            cv_document_id=document_id,
            candidate_id=candidate_id,
        )

        # Our own AI slots were all taken: not a failure of this document.
        if reason == "ai_busy":
            check_cancelled()
            if _back_to_queue(db, document_id, token, trigger):
                return

        # Never leave partial AI output on a failed document.
        result = {
            "extracted_data": None,
            "processing_status": "extraction_failed",
            "processing_failure_reason": reason,
        }

    check_cancelled()

    if not write_if_owner(db, CVDocument, document_id, token, release=True, **result):
        log_stale_result("cv_extraction", cv_document_id=document_id)
        return

    record_outcome(
        db,
        CVDocument,
        document_id,
        outcome=result["processing_status"],
        failure_reason=result["processing_failure_reason"],
        trigger=trigger,
        requested_by_user_id=requested_by_user_id,
    )
