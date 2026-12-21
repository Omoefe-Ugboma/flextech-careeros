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

from app.core.cancellation import ProcessingCancelledError, check_cancelled
from app.integrations.openai_client import log_ai_failure
from app.models.cv_document import CVDocument
from app.services.cv.ai_extractor import extract_candidate_information
from app.services.cv.text_extractor import DocumentParseError, extract_cv_text
from app.services.processing.claims import (
    claim,
    log_already_claimed,
    log_stale_result,
    utc_now,
    write_if_owner,
)


logger = logging.getLogger(__name__)

NO_READABLE_TEXT_MESSAGE = "No readable text was found in the CV."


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
) -> None:
    """Extract text, then AI data, for a document ``token`` owns."""

    # Stage 1: text extraction (no transaction open).
    try:
        extracted_text = extract_cv_text(file_path)

        if not extracted_text.strip():
            raise ValueError(NO_READABLE_TEXT_MESSAGE)

    except Exception as exc:
        # Only the exception type is logged: parser messages can
        # quote document content.
        logger.warning(
            "CV text extraction failed",
            extra={
                "operation": "cv_text_extraction",
                "failure_reason": (
                    # Phase 4.1: a fixed code from the bounded parser.
                    exc.reason
                    if isinstance(exc, DocumentParseError)
                    else "no_readable_text"
                    if isinstance(exc, ValueError) and str(exc) == NO_READABLE_TEXT_MESSAGE
                    else "unreadable_document"
                ),
                "error_type": type(exc).__name__,
                "cv_document_id": document_id,
                "candidate_id": candidate_id,
                "file_type": file_type,
            },
        )

        check_cancelled()

        if not write_if_owner(
            db,
            CVDocument,
            document_id,
            token,
            release=True,
            processing_status="failed",
        ):
            log_stale_result("cv_text_extraction", cv_document_id=document_id)

        return

    check_cancelled()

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

    run_cv_ai_extraction(db, document_id, token, extracted_text, candidate_id=candidate_id)


def run_cv_ai_extraction(
    db: Session,
    document_id: int,
    token: str,
    extracted_text: str,
    *,
    candidate_id: int,
) -> None:
    """AI extraction for a text_extracted document ``token`` owns."""

    # Stage 2: AI extraction (no transaction open).
    try:
        information = extract_candidate_information(extracted_text)
        result = {
            "extracted_data": information.model_dump(mode="json"),
            "processing_status": "processed",
        }

    except ProcessingCancelledError:
        raise  # a shutdown, not an AI failure: write nothing

    except Exception as exc:
        log_ai_failure(
            logger,
            "cv_extraction",
            exc,
            cv_document_id=document_id,
            candidate_id=candidate_id,
        )

        # Never leave partial AI output on a failed document.
        result = {
            "extracted_data": None,
            "processing_status": "extraction_failed",
        }

    check_cancelled()

    if not write_if_owner(db, CVDocument, document_id, token, release=True, **result):
        log_stale_result("cv_extraction", cv_document_id=document_id)
