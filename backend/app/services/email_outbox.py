"""Delivery of organisation notices from the email_outbox table.

Rows are written by services/organizations/notifications.enqueue, in the
same transaction as the change they report. Each is delivered by
whichever comes first: the background task that follows the response, or
the outbox worker's next pass (which also covers a crash, a restart and
provider outages).

A delivery first claims the row with one conditional UPDATE that moves
``next_attempt_at`` past the lease, so any number of workers can run at
once. If the process dies while sending, the lease expires and the row
is tried again with the same idempotency key, which the provider uses to
send it at most once (Resend keeps keys for 24 hours; a crash followed
by a longer outage could therefore send a duplicate).

No database connection is held while the provider is called.
"""

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core import alerts
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.email_outbox import EmailOutbox
from app.models.organization import Organization
from app.models.user import User
from app.services.email import EmailDeliveryError, log_email_delivery_failure, send_email
from app.services.organizations import notifications

logger = logging.getLogger(__name__)

BATCH = 50
MAX_BACKOFF = timedelta(hours=4)
# The organisation state each notice describes. A notice that is no
# longer true by the time it can be sent is dropped, not sent late.
_ORGANIZATION_ACTIVE = {
    "under_review": True,
    "approved": True,
    "rejected": False,
    "suspended": False,
    "reactivated": True,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease() -> timedelta:
    """Longer than one send_email call can take."""
    return timedelta(seconds=settings.EMAIL_SEND_DEADLINE_SECONDS + 2 * settings.EMAIL_TIMEOUT_SECONDS + 30)


def _backoff(attempts: int) -> timedelta:
    return min(timedelta(minutes=2 ** min(attempts - 1, 10)), MAX_BACKOFF)


def _claim(db: Session, row_id: int, now: datetime) -> bool:
    claimed = db.execute(
        update(EmailOutbox)
        .where(EmailOutbox.id == row_id, EmailOutbox.status == "pending", EmailOutbox.next_attempt_at <= now)
        .values(attempts=EmailOutbox.attempts + 1, next_attempt_at=now + _lease())
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    return claimed == 1


def _still_wanted(db: Session, event: str, organization: Organization, user_id: int) -> bool:
    return organization.is_active == _ORGANIZATION_ACTIVE[event] and bool(
        notifications.recipient_ids(db, organization.id, event, only_user_id=user_id)
    )


def _deliver_one(db: Session, row_id: int, now: datetime) -> bool:
    if not _claim(db, row_id, now):
        return False  # delivered, or another worker has it
    row = db.get(EmailOutbox, row_id, populate_existing=True)
    if row is None:
        return False
    organization = db.get(Organization, row.organization_id)
    address = db.scalar(select(User.email).where(User.id == row.user_id))
    event, key, attempts, organization_id = row.event, row.idempotency_key, row.attempts, row.organization_id
    created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
    if organization is None or address is None or not _still_wanted(db, event, organization, row.user_id):
        db.execute(delete(EmailOutbox).where(EmailOutbox.id == row_id))
        db.commit()
        logger.info("Organisation notice no longer applies; dropped", extra={"outbox_id": row_id, "event": event})
        return False
    subject, html = notifications.render(event, organization.name)
    db.commit()  # returns the connection to the pool before the provider is called

    try:
        send_email(recipient=address, subject=subject, html_content=html, idempotency_key=key)
    except Exception as exc:  # noqa: BLE001 (a notice must never fail its caller)
        operation = f"organization_{event}_email"
        if isinstance(exc, EmailDeliveryError):
            reason = log_email_delivery_failure(logger, operation, exc, organization_id=organization_id)
        else:
            reason = "unexpected_error"
            logger.error(
                "Organisation email failed unexpectedly",
                extra={"operation": operation, "organization_id": organization_id, "error_type": type(exc).__name__},
            )
        values = {"failure_reason": reason, "next_attempt_at": now + _backoff(attempts)}
        gave_up = now - created >= timedelta(hours=settings.EMAIL_OUTBOX_MAX_AGE_HOURS)
        if gave_up:
            values["status"] = "failed"
        db.execute(
            update(EmailOutbox)
            .where(EmailOutbox.id == row_id, EmailOutbox.attempts == attempts)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        db.commit()
        if gave_up:
            alerts.monitor.raise_alert("email_undeliverable")
        return False

    db.execute(delete(EmailOutbox).where(EmailOutbox.id == row_id))
    db.commit()
    return True


def deliver(db: Session, row_ids: list[int], now: datetime | None = None, stop_event=None) -> int:
    """Try each row once; returns how many were sent. Never raises: a
    row that could not be handled stays for the worker."""
    sent = 0
    for row_id in row_ids:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            sent += _deliver_one(db, row_id, now or _now())
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.error("Outbox delivery failed", extra={"outbox_id": row_id, "error_type": type(exc).__name__})
            alerts.monitor.failed(alerts.database_condition(exc) or "background_work_failing", detail="email-outbox")
    return sent


def due(db: Session, now: datetime | None = None) -> list[int]:
    return list(
        db.scalars(
            select(EmailOutbox.id)
            .where(EmailOutbox.status == "pending", EmailOutbox.next_attempt_at <= (now or _now()))
            .order_by(EmailOutbox.next_attempt_at, EmailOutbox.id)
            .limit(BATCH)
        )
    )


def run_outbox_pass(stop_event: threading.Event | None = None) -> int:
    """One worker pass over everything due, with its own session."""
    with SessionLocal() as db:
        rows = due(db)
        db.commit()
        return deliver(db, rows, stop_event=stop_event)
