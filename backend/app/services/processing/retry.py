"""User-requested retry of a failed extraction (Feature E).

Policy (product defaults, flagged for owner approval):

* Only a record whose processing FAILED can be retried: a CV in
  ``failed`` (text) or ``extraction_failed`` (AI); a job description in
  ``extraction_failed``. Anything else is refused (409).
* At most MAX_RETRIES user retries per record (history rows with
  trigger 'retry'); automatic attempts and crash recovery do not count.
* A cooldown (EXTRACTION_RETRY_COOLDOWN_SECONDS, default 60 s) after
  each attempt, so repeated clicks cannot hammer the AI
  provider (429 with Retry-After).
* Failures a retry cannot fix (an encrypted, oversized or unreadable
  file, text too long) are refused with the reason, so attempts and AI
  budget are not wasted; the user is told to upload or edit instead.
* No AI configured: refused (503) before anything is claimed or counted.
* Each retry reserves AI usage like the original request (daily limit).
* Duplicate protection: the claim is one conditional UPDATE; of two
  concurrent retries exactly one runs, the other gets 409 and its AI
  reservation is rolled back.
* Approved information is never overwritten: the retry writes
  extracted_data only; an approved CV cannot be retried at all.

The retry runs in the request, like the upload or job creation it
repeats. A crash during it leaves an ordinary claim for recovery.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.models.cv_document import CVDocument
from app.models.job_description import JobDescription
from app.models.user import User
from app.services import ai_usage
from app.services.cv.processing import run_cv_ai_extraction, run_cv_processing
from app.services.job_description.processing import run_job_description_extraction
from app.services.processing.claims import claim_for_retry
from app.services.processing.history import attempts_for

MAX_RETRIES = 3
# None: use settings.EXTRACTION_RETRY_COOLDOWN_SECONDS (tests may override).
COOLDOWN: timedelta | None = None

CV_FAILED = ("failed", "extraction_failed")
JOB_FAILED = ("extraction_failed",)

# Failures that a retry of the same content cannot fix.
PERMANENT_REASONS = frozenset(
    {
        "encrypted_document",
        "too_many_pages",
        "unreadable_document",
        "archive_limits",
        "too_long",
        "no_readable_text",
        "input_too_large",
    }
)


class RetryRefused(AppError):
    status_code = 409
    code = "retry_not_allowed"


class RetryCoolingDown(AppError):
    status_code = 429
    code = "retry_cooling_down"


class AIUnavailable(AppError):
    status_code = 503
    code = "ai_unavailable"
    message = "AI extraction is not available right now. Please try again later."


@dataclass
class RetryState:
    can_retry: bool
    blocked_reason: str | None
    retries_used: int
    retries_allowed: int
    retry_after_seconds: int | None
    attempts: list


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def state(db: Session, model, record, failed_statuses: tuple[str, ...], now: datetime | None = None) -> RetryState:
    """Whether ``record`` may be retried now, and why not."""
    now = now or datetime.now(timezone.utc)
    attempts = attempts_for(db, model, record.id)
    used = sum(1 for a in attempts if a.trigger == "retry")
    wait = None
    cooldown = COOLDOWN if COOLDOWN is not None else timedelta(seconds=settings.EXTRACTION_RETRY_COOLDOWN_SECONDS)
    if attempts:
        remaining = _as_utc(attempts[0].finished_at) + cooldown - now
        if remaining.total_seconds() > 0:
            wait = max(1, int(remaining.total_seconds() + 0.999))

    blocked = None
    if record.processing_status not in failed_statuses:
        blocked = "not_failed"
    elif getattr(record, "review_status", None) == "approved":
        blocked = "approved"
    elif getattr(record, "visibility_status", None) == "archived":
        blocked = "archived"
    elif record.processing_failure_reason in PERMANENT_REASONS:
        blocked = "permanent_failure"
    elif used >= MAX_RETRIES:
        blocked = "retry_limit_reached"
    elif wait is not None:
        blocked = "cooling_down"

    return RetryState(
        can_retry=blocked is None,
        blocked_reason=blocked,
        retries_used=used,
        retries_allowed=MAX_RETRIES,
        retry_after_seconds=wait if blocked == "cooling_down" else None,
        attempts=attempts,
    )


_MESSAGES = {
    "not_failed": "Only an item whose extraction failed can be retried.",
    "approved": "This CV has been approved; its approved information is kept as it is.",
    "archived": "Archived jobs cannot be changed.",
    "permanent_failure": "Trying again will not help: the file or text cannot be processed as it is.",
    "retry_limit_reached": f"This has already been retried {MAX_RETRIES} times.",
}


def _refuse(current: RetryState, *, permanent_hint: str, limit_hint: str) -> None:
    reason = current.blocked_reason
    if reason is None:
        return
    if reason == "cooling_down":
        raise RetryCoolingDown(
            f"Please wait {current.retry_after_seconds} seconds before trying again.",
            headers={"Retry-After": str(current.retry_after_seconds)},
        )
    message = _MESSAGES[reason]
    if reason == "permanent_failure":
        message = f"{message} {permanent_hint}"
    elif reason == "retry_limit_reached":
        message = f"{message} {limit_hint}"
    raise RetryRefused(message)


def _require_ai() -> None:
    if not settings.OPENAI_API_KEY:
        raise AIUnavailable()


def retry_cv(db: Session, user: User, cv: CVDocument) -> None:
    """Retry a failed CV the caller owns (ownership checked by the caller)."""
    current = state(db, CVDocument, cv, CV_FAILED)
    _refuse(
        current,
        permanent_hint="Upload a different file, for example a PDF or DOCX with selectable text.",
        limit_hint="Upload the CV again, or try a different file.",
    )
    _require_ai()

    document_id = cv.id
    from_status = cv.processing_status
    resume = "text_extracted" if from_status == "extraction_failed" and cv.extracted_text else "uploaded"

    ai_usage.reserve(db, user.id, "cv_extraction")
    claimed = claim_for_retry(
        db,
        CVDocument,
        document_id,
        from_statuses=(from_status,),
        resume_status=resume,
        extra_where=(CVDocument.review_status != "approved",),
        returning=(CVDocument.file_path, CVDocument.file_type, CVDocument.candidate_id, CVDocument.extracted_text),
    )
    if claimed is None:
        raise RetryRefused("This CV is already being processed. Refresh to see the result.")
    token, row = claimed

    if resume == "text_extracted":
        run_cv_ai_extraction(
            db,
            document_id,
            token,
            row.extracted_text,
            candidate_id=row.candidate_id,
            trigger="retry",
            requested_by_user_id=user.id,
        )
    else:
        run_cv_processing(
            db,
            document_id,
            token,
            file_path=row.file_path,
            file_type=row.file_type,
            candidate_id=row.candidate_id,
            trigger="retry",
            requested_by_user_id=user.id,
        )


def retry_job(db: Session, user: User, job: JobDescription, organization_id: int) -> None:
    """Retry a failed job description of the caller's organisation."""
    current = state(db, JobDescription, job, JOB_FAILED)
    _refuse(
        current,
        permanent_hint="Shorten or edit the description, then save it.",
        limit_hint="Edit the description and save it to try again.",
    )
    _require_ai()

    job_id = job.id
    ai_usage.reserve(db, user.id, "job_description_extraction")
    claimed = claim_for_retry(
        db,
        JobDescription,
        job_id,
        from_statuses=JOB_FAILED,
        resume_status="pending",
        extra_where=(JobDescription.visibility_status != "archived",),
        returning=(JobDescription.original_description,),
    )
    if claimed is None:
        raise RetryRefused("This job is already being processed. Refresh to see the result.")
    token, row = claimed
    run_job_description_extraction(
        db,
        job_id,
        token,
        row.original_description,
        organization_id=organization_id,
        trigger="retry",
        requested_by_user_id=user.id,
    )
