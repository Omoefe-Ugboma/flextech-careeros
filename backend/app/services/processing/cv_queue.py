"""The CV queue (CV_QUEUE_ENABLED).

An upload is stored and answered at once; the CV is then read here, in
order of arrival, however many arrive together. The queue is the
cv_documents table itself: status ``uploaded`` (to be read) or
``text_extracted`` (read, waiting for the AI), with no owner. Taking one
is the ordinary atomic claim (claims.py), so several workers, or
machines, never process the same CV, and a crash leaves a claim that
recovery resumes (recovery.py).

A CV that finds every parser or every AI slot busy goes back to the
queue instead of failing (cv/processing.py), without using up an attempt,
and is tried again after RETRY_SECONDS.
"""

import logging
import threading
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.cancellation import ProcessingCancelledError, cancellation_scope, check_cancelled
from app.models.cv_document import CVDocument
from app.services.cv.processing import continue_cv_extraction, process_cv_document
from app.services.processing.recovery import RecoveryWorker

logger = logging.getLogger(__name__)
RETRY_SECONDS = 5.0

# Set by each upload; every worker then looks at the table at once.
_wake = threading.Condition()
_arrivals = 0


def wake() -> None:
    global _arrivals
    with _wake:
        _arrivals += 1
        _wake.notify_all()


@dataclass
class QueueResult:
    processed: int = 0
    errors: int = 0
    # Put back because everything was busy.
    waiting: int = 0


def _next_waiting(db: Session, after: int):
    """(id, status) of the oldest one, or None."""
    found = db.execute(
        select(CVDocument.id, CVDocument.processing_status)
        .where(
            CVDocument.processing_status.in_(("uploaded", "text_extracted")),
            CVDocument.processing_token.is_(None),
            CVDocument.id > after,
        )
        .order_by(CVDocument.id)
        .limit(1)
    ).first()
    db.commit()  # hold nothing while the CV is read
    return found


def run_queue_pass(
    *, session_factory: Callable[[], Session] | None = None, stop_event: threading.Event | None = None
) -> QueueResult:
    """Read every waiting CV once, oldest first. One that fails unexpectedly
    is logged and passed over; recovery picks it up later."""
    if session_factory is None:
        from app.core.database import SessionLocal

        session_factory = SessionLocal
    result = QueueResult()
    last = 0
    with cancellation_scope(stop_event or threading.Event()):
        try:
            while True:
                check_cancelled()
                with session_factory() as db:
                    found = _next_waiting(db, last)
                if found is None:
                    return result
                document_id, status = found
                last = document_id
                try:
                    with session_factory() as db:
                        process = process_cv_document if status == "uploaded" else continue_cv_extraction
                        process(db, document_id)
                        again = _next_waiting(db, document_id - 1)
                    if again is not None and again.id == document_id:
                        result.waiting += 1
                    else:
                        result.processed += 1
                except ProcessingCancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 (type only: errors can quote the CV)
                    result.errors += 1
                    logger.error(
                        "Queued CV could not be processed",
                        extra={"cv_document_id": document_id, "error_type": type(exc).__name__},
                    )
        except ProcessingCancelledError:
            return result


class QueueWorker(RecoveryWorker):
    """Runs a pass at start, after every upload, and once an interval (for
    CVs stored by another machine); sooner when some had to be put back."""

    def __init__(self, *, interval_seconds: float, name: str) -> None:
        super().__init__(interval_seconds=interval_seconds, run_pass=self._pass, name=name)
        self._seen = -1
        self._retry_soon = False

    def _pass(self, *, stop_event: threading.Event) -> QueueResult:
        result = run_queue_pass(stop_event=stop_event)
        self._retry_soon = result.waiting > 0
        return result

    def _before_pass(self) -> None:
        with _wake:
            self._seen = _arrivals

    def _wait(self) -> bool:
        seconds = min(RETRY_SECONDS, self._interval) if self._retry_soon else self._interval
        with _wake:
            _wake.wait_for(lambda: self._stop.is_set() or _arrivals != self._seen, seconds)
        return self._stop.is_set()

    def stop(self, grace_seconds: float) -> bool:
        self._stop.set()
        with _wake:
            _wake.notify_all()
        return super().stop(grace_seconds)
