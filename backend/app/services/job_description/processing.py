"""
Job description processing: AI extraction of structured requirements.

State transitions (processing_status; the claim token is separate):

    create:  pending --claim--> pending + token
    edit with a new description (under the row lock, one transaction):
             any status --> pending + NEW token, extracted_data NULL
             (replaces any older token: the latest edit wins)

    then:    --AI ok-----> processed                     (token cleared)
             --AI failed-> extraction_failed, data NULL  (token cleared)

The result is written only if the token still matches. If a newer
edit replaced it while the AI call was running, the result belongs to
an old description and is discarded, never written.

The AI call happens with no transaction open, so no connection or
row lock is held while waiting on it.

Runs entirely in the caller's thread with the caller's session.
"""

import logging

from sqlalchemy.orm import Session

from app.integrations.openai_client import log_ai_failure
from app.models.job_description import JobDescription
from app.services.job_description.ai_extractor import extract_job_requirements
from app.services.processing.claims import (
    claim,
    log_already_claimed,
    log_stale_result,
    write_if_owner,
)


logger = logging.getLogger(__name__)


def claim_new_job_description(
    db: Session,
    job_description_id: int,
) -> tuple[str, str] | None:
    """
    Claim a newly created (pending) job description.

    Returns ``(token, description)`` or None if it is already claimed.
    """

    claimed = claim(
        db,
        JobDescription,
        job_description_id,
        expected_status="pending",
        returning=(JobDescription.original_description,),
    )

    if claimed is None:
        log_already_claimed(
            "job_description_extraction",
            job_description_id=job_description_id,
        )
        return None

    token, row = claimed

    return token, row.original_description


def run_job_description_extraction(
    db: Session,
    job_description_id: int,
    token: str,
    description: str,
    *,
    organization_id: int | None = None,
) -> None:
    """Extract requirements for ``description`` and save them if
    ``token`` still owns the record."""

    try:
        information = extract_job_requirements(description)
        result = {
            "extracted_data": information.model_dump(mode="json"),
            "processing_status": "processed",
        }

    except Exception as exc:
        log_ai_failure(
            logger,
            "job_description_extraction",
            exc,
            job_description_id=job_description_id,
            organization_id=organization_id,
        )

        result = {
            "extracted_data": None,
            "processing_status": "extraction_failed",
        }

    if not write_if_owner(
        db, JobDescription, job_description_id, token, release=True, **result
    ):
        log_stale_result(
            "job_description_extraction",
            job_description_id=job_description_id,
        )
