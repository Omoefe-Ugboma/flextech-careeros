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
* Per client address, only when ``CLIENT_IP_HEADER`` is set
  (core/client_ip.py): after ``LOGIN_MAX_CLIENT_FAILURES`` failed or
  locked attempts, that address gets 429 until the window moves on.
  Counted in ``rate_limit_events`` (rate_limits.py): each attempt is
  counted before the password is checked and uncounted if it was right,
  so simultaneous guesses cannot pass the limit.

People behind one office or campus address share that limit. A browser
that has signed in to an account before holds a signed cookie that
exempts it from the address limit for that account only, so an attacker
on the same network cannot lock out its owner. The account limit always
applies.

Neither the email nor the address is stored: both are keyed hashes. On
PostgreSQL, an advisory lock per account serialises the check, the
password verification and the record, so concurrent guesses cannot
exceed the account limit.
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core.client_ip import AddressRefused, network_of, visitor_address
from app.core.config import settings
from app.models.login_attempt import LoginAttempt

# "LOGN": separates these advisory locks from the AI-usage ones.
_LOCK_NAMESPACE = 0x4C4F474E


KNOWN_DEVICE_COOKIE = "known_device"
KNOWN_DEVICE_DAYS = 90


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they were written as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def now() -> datetime:
    return _now()


def window() -> timedelta:
    return timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)


def _keyed_hash(purpose: str, value: str) -> str:
    # A key derived from the server secret: the stored hashes cannot be
    # reversed by guessing emails or addresses without it.
    key = hmac.new(settings.JWT_SECRET_KEY.encode(), b"careeros-login-throttle", hashlib.sha256).digest()
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def account_key(email: str) -> str:
    return _keyed_hash("account", email.strip().lower())


def client_address(request: Request) -> str | None:
    """The visitor's address, or None when no trusted header is
    configured or its value is refused (core/client_ip.py). Limited
    endpoints answer 400 to a refused value before this is used."""
    try:
        return visitor_address(request)
    except AddressRefused:
        return None


def network_key(network: str) -> str:
    return _keyed_hash("client", network)


def client_key(request: Request) -> str | None:
    """The keyed hash of the client's network (see network_of)."""
    address = client_address(request)
    return network_key(network_of(address)) if address else None


def _device_signature(email: str, issued: int) -> str:
    return _keyed_hash("device", f"{account_key(email)}:{issued}")


def known_device_value(email: str) -> str:
    """The cookie for a browser that has just signed in to this account.
    It names nobody and opens nothing: see the module docstring."""
    issued = int(_now().timestamp())
    return f"{issued}.{_device_signature(email, issued)}"


def is_known_device(cookie: str | None, email: str) -> bool:
    issued, _, signature = (cookie or "").partition(".")
    if not (issued.isascii() and issued.isdigit() and len(issued) <= 12 and signature.isascii()):
        return False
    age = int(_now().timestamp()) - int(issued)
    if not 0 <= age <= KNOWN_DEVICE_DAYS * 86400:
        return False
    return hmac.compare_digest(signature, _device_signature(email, int(issued)))


def lock_account(db: Session, key: str) -> None:
    """Serialise sign-ins for one account until the transaction ends."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :key)"),
            # The first 32 bits of the hash, as a signed int4.
            {"namespace": _LOCK_NAMESPACE, "key": int(key[:8], 16) - (1 << 31)},
        )


def account_locked(db: Session, key: str, now: datetime | None = None) -> bool:
    """True when the account has too many failures since its last success."""
    now = now or _now()
    since = now - window()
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
