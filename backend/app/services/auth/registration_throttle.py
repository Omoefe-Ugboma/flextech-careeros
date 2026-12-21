"""Rate limit for public registration (Phase 3, P3).

Every request to a public registration endpoint is counted, whether it
creates an account or not, so the limit cannot reveal which addresses
already have one. Two limits over ``REGISTRATION_WINDOW_MINUTES``:

* Per client address, only when ``CLIENT_IP_HEADER`` names a trusted
  proxy header (the same keyed hash as the sign-in throttle):
  ``REGISTRATION_MAX_PER_CLIENT``.
* For everyone together: ``REGISTRATION_MAX_GLOBAL``. It bounds mass
  account creation and verification email volume even when no client
  address is known. Reaching it pauses registration for everyone until
  the window moves on, so it is set well above normal traffic.

On PostgreSQL a transaction-scoped advisory lock serialises the check
and the record, so concurrent requests cannot exceed either limit. The
attempt is committed before registration proceeds.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.registration_attempt import RegistrationAttempt

# "REGI": separates this advisory lock from the others.
_LOCK_NAMESPACE = 0x52454749


class RegistrationThrottled(Exception):
    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many registration attempts.")
        self.retry_after_seconds = retry_after_seconds


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _retry_after(oldest: datetime, window: timedelta, now: datetime) -> int:
    return max(1, int((_as_utc(oldest) + window - now).total_seconds()) + 1)


def check_and_record(db: Session, client: str | None, now: datetime | None = None) -> None:
    """Record this attempt and commit, or raise RegistrationThrottled
    (nothing recorded) when a limit is reached."""
    now = now or datetime.now(timezone.utc)
    window = timedelta(minutes=settings.REGISTRATION_WINDOW_MINUTES)
    since = now - window
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:namespace, 0)"), {"namespace": _LOCK_NAMESPACE})
    try:
        db.execute(delete(RegistrationAttempt).where(RegistrationAttempt.created_at <= since))
        limits = [(None, settings.REGISTRATION_MAX_GLOBAL)]
        if client is not None:
            limits.append((client, settings.REGISTRATION_MAX_PER_CLIENT))
        for key, limit in limits:
            statement = select(func.count(), func.min(RegistrationAttempt.created_at)).where(
                RegistrationAttempt.created_at > since
            )
            if key is not None:
                statement = statement.where(RegistrationAttempt.client_key == key)
            count, oldest = db.execute(statement).one()
            if count >= limit:
                raise RegistrationThrottled(_retry_after(oldest, window, now))
        db.add(RegistrationAttempt(client_key=client, created_at=now))
        db.commit()
    except RegistrationThrottled:
        db.rollback()
        raise
