"""Brute-force protection for sign-in (Phase 2).

Two limits, both counted in the ``login_attempts`` table over a sliding
window of ``LOGIN_WINDOW_MINUTES``:

* Per account: after ``LOGIN_MAX_ACCOUNT_FAILURES`` wrong passwords
  (with no correct one since), the account is locked until the oldest of
  those failures leaves the window. While locked every attempt, even
  with the right password, gets the ordinary "invalid email or password"
  answer, so the lock cannot be used to discover accounts or passwords.
  Attempts refused by the lock are recorded as "locked" and do not
  extend it, so an attacker cannot keep someone's account locked forever.
  Unknown email addresses are counted exactly like real ones.
* Per client address, only when ``CLIENT_IP_HEADER`` names a header set
  by a trusted proxy: after ``LOGIN_MAX_CLIENT_FAILURES`` failed or
  locked attempts, that address gets 429 until the window moves on.

Neither the email nor the address is stored: both are keyed hashes. On
PostgreSQL, an advisory lock per account serialises the check, the
password verification and the record, so concurrent guesses cannot
exceed the account limit.
"""

import hashlib
import hmac
import ipaddress
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.login_attempt import LoginAttempt

# "LOGN": separates these advisory locks from the AI-usage ones.
_LOCK_NAMESPACE = 0x4C4F474E


class ClientThrottled(Exception):
    """Too many failed sign-ins from one client address."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("Too many sign-in attempts.")
        self.retry_after_seconds = retry_after_seconds


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they were written as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _window() -> timedelta:
    return timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)


def _keyed_hash(purpose: str, value: str) -> str:
    # A key derived from the server secret: the stored hashes cannot be
    # reversed by guessing emails or addresses without it.
    key = hmac.new(settings.JWT_SECRET_KEY.encode(), b"careeros-login-throttle", hashlib.sha256).digest()
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def account_key(email: str) -> str:
    return _keyed_hash("account", email.strip().lower())


def client_address(request: Request) -> str | None:
    """The client address from the trusted proxy header, normalised, or
    None when no header is configured, the request lacks it, or it is not
    exactly one IP address. A list (as in X-Forwarded-For) is refused: the
    header must be one the proxy sets to a single address."""
    header = settings.CLIENT_IP_HEADER
    if not header:
        return None
    raw = (request.headers.get(header) or "").strip()
    try:
        return str(ipaddress.ip_address(raw)) if raw else None
    except ValueError:
        return None


def client_key(request: Request) -> str | None:
    """The keyed hash of the client address (see client_address)."""
    address = client_address(request)
    return _keyed_hash("client", address) if address else None


def lock_account(db: Session, key: str) -> None:
    """Serialise sign-ins for one account until the transaction ends."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :key)"),
            # The first 32 bits of the hash, as a signed int4.
            {"namespace": _LOCK_NAMESPACE, "key": int(key[:8], 16) - (1 << 31)},
        )


def check_client(db: Session, key: str | None, now: datetime | None = None) -> None:
    """Raise ClientThrottled when this client has too many recent failures."""
    if key is None:
        return
    now = now or _now()
    limit = settings.LOGIN_MAX_CLIENT_FAILURES
    recent = db.scalars(
        select(LoginAttempt.created_at)
        .where(
            LoginAttempt.client_key == key,
            LoginAttempt.outcome.in_(("failure", "locked")),
            LoginAttempt.created_at > now - _window(),
        )
        .order_by(LoginAttempt.created_at.desc())
        .limit(limit)
    ).all()
    if len(recent) >= limit:
        # Allowed again once the oldest of the latest `limit` failures expires.
        retry = _as_utc(recent[-1]) + _window() - now
        raise ClientThrottled(max(1, int(retry.total_seconds()) + 1))


def account_locked(db: Session, key: str, now: datetime | None = None) -> bool:
    """True when the account has too many failures since its last success."""
    now = now or _now()
    since = now - _window()
    last_success = db.scalar(
        select(func.max(LoginAttempt.created_at)).where(
            LoginAttempt.account_key == key,
            LoginAttempt.outcome == "success",
            LoginAttempt.created_at > since,
        )
    )
    if last_success is not None:
        since = max(since, _as_utc(last_success))
    failures = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.account_key == key,
            LoginAttempt.outcome == "failure",
            LoginAttempt.created_at > since,
        )
    )
    return failures >= settings.LOGIN_MAX_ACCOUNT_FAILURES


def record(db: Session, account: str, client: str | None, outcome: str, now: datetime | None = None) -> None:
    """Add the attempt to the caller's transaction (no commit) and delete
    attempts older than the retention period."""
    now = now or _now()
    db.execute(
        delete(LoginAttempt).where(
            LoginAttempt.created_at < now - timedelta(hours=settings.LOGIN_ATTEMPT_RETENTION_HOURS)
        )
    )
    db.add(LoginAttempt(account_key=account, client_key=client, outcome=outcome, created_at=now))
    db.flush()
