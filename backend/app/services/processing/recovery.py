"""
Crash recovery for abandoned processing claims.

A processing claim is a lease: ``processing_token`` names its owner and
``processing_started_at`` says when it was taken (or last renewed). If
the owner dies (process crash, restart, killed worker), the claim stays
behind. Once it is older than PROCESSING_RECOVERY_TIMEOUT_SECONDS it is
considered abandoned, and recovery may take it over.

Every step is a single conditional UPDATE (compare-and-set) on exactly
the state recovery read, so it is safe with any number of recoverers
running at once (several workers, several instances, the command-line
script):

* Reclaim, claimed record: the token, status and attempt count must be
  exactly as read, and ``processing_started_at`` must still be older
  than the cutoff. Sets a NEW token and starts attempt n+1.
* Reclaim, unclaimed orphan (token NULL; rows created before claims
  were taken at insert): ``processing_token IS NULL``, same status and
  attempts, and ``created_at`` older than the cutoff.
* Final failure, when the abandoned attempt was the last one allowed
  (attempts >= PROCESSING_MAX_ATTEMPTS): the same two guarded forms,
  writing a final status and clearing the claim. No attempt is started.

Only one of several concurrent statements can match: the first to
commit changes the token (reclaim) or the status (final failure), so
the others' WHERE clauses no longer hold and they update 0 rows. On
PostgreSQL a concurrent UPDATE of the same row waits for the first to
commit and re-checks its WHERE clause against the new row version.

A record whose old owner is still alive (it was only slow) loses its
claim: its later writes carry the old token, match nothing, and are
discarded as stale. Recovery of CV and job extraction is therefore
at-least-once: work may be repeated (and an AI call paid for twice),
but results never overwrite newer ones. Application generation is
never repeated (see below).

Recovery resumes at the stage the record stopped in:

    CV  uploaded        -> text extraction, then AI   (final: failed)
    CV  text_extracted  -> AI, using the stored text  (final: extraction_failed)
    job pending         -> AI                         (final: extraction_failed)
    application pending -> NO AI call: finalised at once as
                           generation_interrupted, the generation given
                           back (app.services.job_application.generation
                           .finalize_interrupted)

Records that finished (processed, failed, extraction_failed) have no
claim and are never touched. Recovery changes processing columns only:
never review status, approved data, ownership or consent. An
interrupted application generation is a paid call the candidate asked
for, so it is never re-run automatically: it is finalised (the
generation given back, exactly once, and an event recorded) and the
candidate decides whether to generate again. Its content,
content_version, status and approval are never changed.
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.core import alerts
from app.core.cancellation import (
    ProcessingCancelledError,
    cancellation_scope,
    check_cancelled,
)
from app.core.config import settings
from app.core.demo_accounts import is_demo_address
from app.models.candidate import Candidate
from app.models.cv_document import CVDocument
from app.models.job_application import JobApplication
from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.models.user import User
from app.services.cv.processing import run_cv_ai_extraction, run_cv_processing
from app.services.job_application.generation import (
    INTERRUPTED_ABANDONED,
    finalize_interrupted,
)
from app.services.job_description.processing import (
    run_job_description_extraction,
)
from app.services.processing.claims import new_token, utc_now
from app.services.processing.history import record_outcome


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage:
    """An in-progress status that recovery can resume."""

    model: Any
    status: str
    final_status: str
    operation: str
    # Columns the resumed work needs, read by the reclaim statement.
    inputs: tuple
    resume: Callable[[Session, int, str, Any], None] | None
    # When set, an abandoned record is finalised by this function
    # instead of being reclaimed and resumed (no work is repeated).
    # It receives the as-read WHERE conditions and returns whether it
    # finalised the record.
    finalize_abandoned: Callable[[Session, int, list], bool] | None = None


def _resume_cv_uploaded(db: Session, record_id: int, token: str, row) -> None:
    run_cv_processing(
        db,
        record_id,
        token,
        file_path=row.file_path,
        file_type=row.file_type,
        candidate_id=row.candidate_id,
    )


def _resume_cv_text_extracted(db: Session, record_id: int, token: str, row) -> None:
    run_cv_ai_extraction(db, record_id, token, row.extracted_text, candidate_id=row.candidate_id)


def _resume_job_pending(db: Session, record_id: int, token: str, row) -> None:
    run_job_description_extraction(
        db,
        record_id,
        token,
        row.original_description,
        organization_id=row.organization_id,
    )


def _finalize_application_pending(db: Session, record_id: int, guard: list) -> bool:
    return finalize_interrupted(db, record_id, reason=INTERRUPTED_ABANDONED, guard=guard)


STAGES = (
    Stage(
        model=CVDocument,
        status="uploaded",
        final_status="failed",
        operation="cv_processing",
        inputs=(CVDocument.file_path, CVDocument.file_type, CVDocument.candidate_id),
        resume=_resume_cv_uploaded,
    ),
    Stage(
        model=CVDocument,
        status="text_extracted",
        final_status="extraction_failed",
        operation="cv_extraction",
        inputs=(CVDocument.extracted_text, CVDocument.candidate_id),
        resume=_resume_cv_text_extracted,
    ),
    Stage(
        model=JobDescription,
        status="pending",
        final_status="extraction_failed",
        operation="job_description_extraction",
        inputs=(JobDescription.original_description, JobDescription.organization_id),
        resume=_resume_job_pending,
    ),
    Stage(
        model=JobApplication,
        status="pending",
        final_status="generation_interrupted",
        operation="application_generation",
        inputs=(),
        resume=None,
        finalize_abandoned=_finalize_application_pending,
    ),
)


@dataclass(frozen=True)
class AbandonedRecord:
    """The exact state recovery read; every write is guarded on it."""

    stage: Stage
    record_id: int
    token: str | None
    attempts: int
    started_at: datetime | None


@dataclass
class RecoveryResult:
    scanned: int = 0
    recovered: int = 0
    finalized: int = 0
    skipped: int = 0
    errors: int = 0
    cancelled: bool = False
    by_operation: dict = field(default_factory=dict)


# ---------------------------------------------------------------------
# The guarded statements
# ---------------------------------------------------------------------


def _expired(model, cutoff: datetime):
    """Abandoned: a claim older than the cutoff, or an unclaimed
    in-progress record created before it."""

    return or_(
        and_(
            model.processing_token.is_not(None),
            model.processing_started_at < cutoff,
        ),
        and_(
            model.processing_token.is_(None),
            model.created_at < cutoff,
        ),
    )


def _exactly_as_read(candidate: AbandonedRecord, cutoff: datetime) -> list:
    """WHERE conditions matching only the state recovery read, still
    expired. Claimed records and unclaimed orphans use different
    expiry columns."""

    model = candidate.stage.model
    conditions = [
        model.id == candidate.record_id,
        model.processing_status == candidate.stage.status,
        model.processing_attempts == candidate.attempts,
    ]

    if candidate.token is not None:
        conditions += [
            model.processing_token == candidate.token,
            model.processing_started_at < cutoff,
        ]
    else:
        conditions += [
            model.processing_token.is_(None),
            model.created_at < cutoff,
        ]

    return conditions


def find_abandoned(db: Session, stage: Stage, cutoff: datetime, limit: int) -> list[AbandonedRecord]:
    """Oldest abandoned records in ``stage``, at most ``limit``."""

    model = stage.model
    statement = (
        select(
            model.id,
            model.processing_token,
            model.processing_attempts,
            model.processing_started_at,
        )
        .where(model.processing_status == stage.status, _expired(model, cutoff))
        .order_by(func.coalesce(model.processing_started_at, model.created_at), model.id)
        .limit(limit)
    )

    rows = db.execute(statement).all()
    db.commit()  # end the read transaction: hold nothing between steps

    return [
        AbandonedRecord(stage, row.id, row.processing_token, row.processing_attempts, row.processing_started_at)
        for row in rows
    ]


def reclaim(db: Session, candidate: AbandonedRecord, cutoff: datetime):
    """Take over an abandoned record, starting attempt n+1.

    Returns ``(new_token, inputs_row)`` or None if the record changed
    since it was read (another recoverer won, the owner renewed its
    claim, or an edit replaced it).
    """

    model = candidate.stage.model
    token = new_token()

    statement = (
        update(model)
        .where(*_exactly_as_read(candidate, cutoff))
        .values(
            processing_token=token,
            processing_started_at=utc_now(),
            processing_attempts=model.processing_attempts + 1,
        )
        .returning(model.id, *candidate.stage.inputs)
        .execution_options(synchronize_session=False)
    )

    row = db.execute(statement).first()
    db.commit()

    return None if row is None else (token, row)


def finalize(db: Session, candidate: AbandonedRecord, cutoff: datetime) -> bool:
    """Give up on a record whose last allowed attempt was abandoned.

    Writes the stage's final status and clears the claim, only if the
    record is exactly as read. Returns whether it was written.
    """

    stage = candidate.stage
    values = {
        "processing_status": stage.final_status,
        "processing_token": None,
        "processing_started_at": None,
    }

    if stage.final_status == "extraction_failed":
        values["extracted_data"] = None  # never leave partial AI output

    recorded = stage.model in (CVDocument, JobDescription)
    if recorded:
        values["processing_failure_reason"] = "processing_interrupted"

    statement = (
        update(stage.model)
        .where(*_exactly_as_read(candidate, cutoff))
        .values(**values)
        .execution_options(synchronize_session=False)
    )

    written = db.execute(statement).rowcount == 1
    db.commit()

    if written and recorded:
        record_outcome(
            db,
            stage.model,
            candidate.record_id,
            outcome=stage.final_status,
            failure_reason="processing_interrupted",
        )

    return written


# ---------------------------------------------------------------------
# One record, one pass
# ---------------------------------------------------------------------


def _belongs_to_demo(db: Session, candidate: AbandonedRecord) -> bool:
    if candidate.stage.model is CVDocument:
        owner = (
            select(User.email)
            .join(Candidate, Candidate.user_id == User.id)
            .join(CVDocument, CVDocument.candidate_id == Candidate.id)
            .where(CVDocument.id == candidate.record_id)
        )
    else:
        owner = (
            select(Organization.company_email)
            .join(JobDescription, JobDescription.organization_id == Organization.id)
            .where(JobDescription.id == candidate.record_id)
        )
    email = db.scalar(owner)
    db.commit()  # hold nothing between steps
    return is_demo_address(email)


def _log_context(candidate: AbandonedRecord, now: datetime) -> dict:
    context = {
        "operation": candidate.stage.operation,
        "record_type": candidate.stage.model.__tablename__,
        "record_id": candidate.record_id,
        "processing_status": candidate.stage.status,
        "attempts": candidate.attempts,
        "claimed": candidate.token is not None,
    }

    if candidate.started_at is not None:
        started = candidate.started_at

        if started.tzinfo is None:  # SQLite returns naive UTC
            started = started.replace(tzinfo=now.tzinfo)

        context["claim_age_seconds"] = round((now - started).total_seconds(), 1)

    return context


def recover_record(db: Session, candidate: AbandonedRecord, cutoff: datetime, max_attempts: int) -> str:
    """Recover one abandoned record. Returns recovered, finalized or
    skipped."""

    context = _log_context(candidate, utc_now())
    check_cancelled()

    if candidate.stage.finalize_abandoned is not None:
        # Never repeated: finalised as found (no attempt limit applies).
        if not candidate.stage.finalize_abandoned(db, candidate.record_id, _exactly_as_read(candidate, cutoff)):
            return "skipped"

        logger.warning(
            "Processing abandoned, finalised without retry",
            extra={**context, "final_status": candidate.stage.final_status},
        )
        return "finalized"

    if candidate.attempts >= max_attempts or _belongs_to_demo(db, candidate):
        # The last allowed attempt was abandoned, or it is a demo
        # account's, which may not use AI: no further attempt.
        if not finalize(db, candidate, cutoff):
            return "skipped"

        logger.warning(
            "Processing abandoned after max attempts",
            extra={**context, "final_status": candidate.stage.final_status, "max_attempts": max_attempts},
        )
        return "finalized"

    reclaimed = reclaim(db, candidate, cutoff)

    if reclaimed is None:
        return "skipped"

    token, row = reclaimed
    logger.info(
        "Processing claim recovered",
        extra={**context, "attempt": candidate.attempts + 1},
    )

    candidate.stage.resume(db, candidate.record_id, token, row)

    return "recovered"


def run_recovery_pass(
    *,
    session_factory: Callable[[], Session] | None = None,
    stop_event: threading.Event | None = None,
) -> RecoveryResult:
    """
    Find and recover abandoned records once.

    At most PROCESSING_RECOVERY_BATCH_SIZE records of each stage per
    pass. Each record uses its own session, created and closed in the
    calling thread. A record that fails is logged and skipped; it stays
    claimed and is retried (counting an attempt) once it expires again.
    If ``stop_event`` is set the pass stops at the next safe point and
    writes nothing more.
    """

    if session_factory is None:
        from app.core.database import SessionLocal

        session_factory = SessionLocal

    stop_event = stop_event or threading.Event()
    result = RecoveryResult()
    max_attempts = settings.PROCESSING_MAX_ATTEMPTS
    cutoff = utc_now() - timedelta(seconds=settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS)

    with cancellation_scope(stop_event):
        try:
            for stage in STAGES:
                check_cancelled()

                with session_factory() as db:
                    candidates = find_abandoned(db, stage, cutoff, settings.PROCESSING_RECOVERY_BATCH_SIZE)

                result.scanned += len(candidates)

                for candidate in candidates:
                    check_cancelled()

                    try:
                        with session_factory() as db:
                            outcome = recover_record(db, candidate, cutoff, max_attempts)

                    except ProcessingCancelledError:
                        raise

                    except Exception as exc:
                        # Type only: database errors can quote the
                        # statement's parameters (document content).
                        logger.error(
                            "Processing recovery failed",
                            extra={
                                "operation": stage.operation,
                                "record_id": candidate.record_id,
                                "error_type": type(exc).__name__,
                            },
                        )
                        result.errors += 1
                        continue

                    setattr(result, outcome, getattr(result, outcome) + 1)
                    key = f"{stage.operation}:{outcome}"
                    result.by_operation[key] = result.by_operation.get(key, 0) + 1

        except ProcessingCancelledError:
            # Shutdown: the record in hand keeps its claim (nothing was
            # written) and is recovered after it expires.
            result.cancelled = True

    if result.scanned or result.cancelled or result.errors:
        logger.info(
            "Processing recovery pass finished",
            extra={
                "scanned": result.scanned,
                "recovered": result.recovered,
                "finalized": result.finalized,
                "skipped": result.skipped,
                "errors": result.errors,
                "cancelled": result.cancelled,
            },
        )

    return result


# ---------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------


class RecoveryWorker:
    """
    Runs recovery passes in one dedicated daemon thread.

    A thread cannot be killed in Python, so shutdown is cooperative:
    ``stop`` sets an event that the pass checks before every database
    write and while waiting for an AI call, then waits up to a grace
    period for the thread to finish. Each record's session is created,
    used and closed inside the worker thread, so no session is shared
    with another thread or outlives its record.

    If the thread is still busy after the grace period, it is inside a
    step that cannot be interrupted (PDF parsing or one database
    statement). Being a daemon, it ends with the process; its database
    connection closes and any uncommitted work is rolled back, and the
    record's claim expires and is recovered by the next process.
    """

    def __init__(
        self,
        *,
        interval_seconds: float,
        run_pass: Callable[..., object] = run_recovery_pass,
        name: str = "processing-recovery",
    ) -> None:
        self._name = name
        self._interval = interval_seconds
        self._run_pass = run_pass
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def thread(self) -> threading.Thread | None:
        return self._thread

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()
        logger.info(
            "Processing recovery started",
            extra={"interval_seconds": self._interval, "worker": self._name},
        )

    def _before_pass(self) -> None:
        """For workers that can also be woken (cv_queue.py)."""

    def _wait(self) -> bool:
        """Until the next pass is due; True when stopping."""
        return self._stop.wait(self._interval)

    def _run(self) -> None:
        # First pass at startup, then one every interval.
        while not self._stop.is_set():
            self._before_pass()
            try:
                result = self._run_pass(stop_event=self._stop)
                alerts.monitor.worked("database_unreachable")  # it was just used
                if getattr(result, "errors", 0):
                    alerts.monitor.failed("background_work_failing", detail=self._name)
                else:
                    alerts.monitor.worked("background_work_failing")

            except Exception as exc:  # e.g. the database is unavailable
                alerts.monitor.failed(
                    alerts.database_condition(exc) or "background_work_failing",
                    detail=self._name,
                )
                logger.error(
                    "Processing recovery pass failed",
                    extra={"error_type": type(exc).__name__, "worker": self._name},
                )

            if self._wait():
                break

    def stop(self, grace_seconds: float) -> bool:
        """Request a stop and wait up to ``grace_seconds``.

        Returns True if the thread finished.
        """

        self._stop.set()

        if self._thread is None:
            return True

        self._thread.join(grace_seconds)
        stopped = not self._thread.is_alive()

        if stopped:
            logger.info("Processing recovery stopped")
        else:
            logger.warning(
                "Processing recovery still busy at shutdown",
                extra={"grace_seconds": grace_seconds},
            )

        return stopped
