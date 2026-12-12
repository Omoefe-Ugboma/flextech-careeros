"""
CV document processing: text extraction, then AI extraction.

State transitions (processing_status; the claim token is separate):

    uploaded --claim--> uploaded + token
        --no readable text / unreadable--> failed            (token cleared)
        --text found--> text_extracted + token
            --AI ok-----> processed                          (token cleared)
            --AI failed-> extraction_failed, data NULL       (token cleared)

Every write after the claim requires the token. If it no longer
matches, the result is discarded and logged, never written.

Transactions: the claim, the text result and the AI result are each
one short transaction. Text extraction and the AI call happen with no
transaction open, so no database connection or lock is held while
waiting on them.

Runs entirely in the caller's thread with the caller's session.
"""

import logging

from sqlalchemy.orm import Session

from app.integrations.openai_client import log_ai_failure
from app.models.cv_document import CVDocument
from app.services.cv.ai_extractor import extract_candidate_information
from app.services.cv.text_extractor import extract_cv_text
from app.services.processing.claims import (
    claim,
    log_already_claimed,
    log_stale_result,
    write_if_owner,
)


logger = logging.getLogger(__name__)

NO_READABLE_TEXT_MESSAGE = "No readable text was found in the CV."


def process_cv_document(db: Session, document_id: int) -> None:
    """Claim and process an uploaded CV document."""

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
    candidate_id = row.candidate_id

    # Stage 1: text extraction (no transaction open).
    try:
        extracted_text = extract_cv_text(row.file_path)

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
                    "no_readable_text"
                    if isinstance(exc, ValueError)
                    and str(exc) == NO_READABLE_TEXT_MESSAGE
                    else "unreadable_document"
                ),
                "error_type": type(exc).__name__,
                "cv_document_id": document_id,
                "candidate_id": candidate_id,
                "file_type": row.file_type,
            },
        )

        if not write_if_owner(
            db, CVDocument, document_id, token,
            release=True,
            processing_status="failed",
        ):
            log_stale_result("cv_text_extraction", cv_document_id=document_id)

        return

    if not write_if_owner(
        db, CVDocument, document_id, token,
        release=False,
        extracted_text=extracted_text,
        processing_status="text_extracted",
    ):
        log_stale_result("cv_text_extraction", cv_document_id=document_id)
        return

    # Stage 2: AI extraction (no transaction open).
    try:
        information = extract_candidate_information(extracted_text)
        result = {
            "extracted_data": information.model_dump(mode="json"),
            "processing_status": "processed",
        }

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

    if not write_if_owner(
        db, CVDocument, document_id, token, release=True, **result
    ):
        log_stale_result("cv_extraction", cv_document_id=document_id)
