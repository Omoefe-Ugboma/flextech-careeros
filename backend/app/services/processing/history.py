"""Extraction attempt history (Feature E).

``record_outcome`` adds one row to extraction_attempts after a run's
final write succeeded. It never raises: losing a history row must not
turn a finished extraction into an error, so a failure is logged and
rolled back on its own.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cv_document import CVDocument
from app.models.extraction_attempt import ExtractionAttempt
from app.models.job_description import JobDescription

logger = logging.getLogger(__name__)

_COLUMN = {CVDocument: "cv_document_id", JobDescription: "job_description_id"}


def record_outcome(
    db: Session,
    model,
    record_id: int,
    *,
    outcome: str,
    failure_reason: str | None = None,
    trigger: str = "automatic",
    requested_by_user_id: int | None = None,
) -> None:
    try:
        attempt = db.scalar(select(model.processing_attempts).where(model.id == record_id)) or 0
        db.add(
            ExtractionAttempt(
                **{_COLUMN[model]: record_id},
                attempt=attempt,
                trigger=trigger,
                outcome=outcome,
                failure_reason=failure_reason,
                requested_by_user_id=requested_by_user_id,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            "Could not record extraction attempt",
            extra={"operation": "extraction_history", "record_type": model.__tablename__, "record_id": record_id},
        )


def attempts_for(db: Session, model, record_id: int) -> list[ExtractionAttempt]:
    column = getattr(ExtractionAttempt, _COLUMN[model])
    return list(db.scalars(select(ExtractionAttempt).where(column == record_id).order_by(ExtractionAttempt.id.desc())))


def retries_used(db: Session, model, record_id: int) -> int:
    return sum(1 for a in attempts_for(db, model, record_id) if a.trigger == "retry")
