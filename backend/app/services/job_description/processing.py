"""
Job description processing: AI extraction of structured requirements.

State transitions (processing_status; the claim token is separate):

    create:  inserted as pending + token, attempts = 1 (claimed at birth)
    edit with a new description (under the row lock, one transaction):
             any status --> pending + NEW token, attempts = 1,
             extracted_data NULL
             (replaces any older token: the latest edit wins)

    then:    --AI ok-----> processed                     (token cleared)
             --AI failed-> extraction_failed, data NULL  (token cleared)

The result is written only if the token still matches. If a newer
edit replaced it while the AI call was running, the result belongs to
an old description and is discarded, never written.

The AI call happens with no transaction open, so no connection or
row lock is held while waiting on it.

Crash recovery (app.services.processing.recovery) reclaims an abandoned
pending record with a new token and runs the extraction again.
Background runs may be cancelled (app.core.cancellation); a cancelled
run writes nothing.

Runs entirely in the caller's thread with the caller's session.
"""

import logging

from sqlalchemy.orm import Session

from app.core.cancellation import ProcessingCancelledError, check_cancelled
from app.integrations.openai_client import log_ai_failure
from app.models.job_description import JobDescription
from app.services import ai_safety
from app.services.job_description.ai_extractor import extract_job_requirements
from app.services.processing.claims import log_stale_result, write_if_owner
from app.services.processing.history import record_outcome


logger = logging.getLogger(__name__)


def run_job_description_extraction(
    db: Session,
    job_description_id: int,
    token: str,
    description: str,
    *,
    organization_id: int | None = None,
    trigger: str = "automatic",
    requested_by_user_id: int | None = None,
) -> None:
    """Extract requirements for ``description`` and save them if
    ``token`` still owns the record."""

    try:
        information = extract_job_requirements(description)
        result = {
            "extracted_data": ai_safety.with_review(
                information.model_dump(mode="json"), description, ai_safety.job_values
            ),
            "processing_status": "processed",
            "processing_failure_reason": None,
        }

    except ProcessingCancelledError:
        raise  # a shutdown, not an AI failure: write nothing

    except Exception as exc:
        reason = log_ai_failure(
            logger,
            "job_description_extraction",
            exc,
            job_description_id=job_description_id,
            organization_id=organization_id,
        )

        result = {
            "extracted_data": None,
            "processing_status": "extraction_failed",
            "processing_failure_reason": reason,
        }

    check_cancelled()

    if not write_if_owner(db, JobDescription, job_description_id, token, release=True, **result):
        log_stale_result(
            "job_description_extraction",
            job_description_id=job_description_id,
        )
        return

    record_outcome(
        db,
        JobDescription,
        job_description_id,
        outcome=result["processing_status"],
        failure_reason=result["processing_failure_reason"],
        trigger=trigger,
        requested_by_user_id=requested_by_user_id,
    )
