"""Rate limits for public endpoints and the daily email shares (Phase 5).

Design: docs/phase-5/02-visitor-address-and-rate-limits.md. Counts live
in ``rate_limit_events``, so they survive restarts and are shared by
every process. ``take`` checks and records under one advisory lock per
counter, so simultaneous requests cannot pass a limit.

Limits per visitor work only when CLIENT_IP_HEADER is set. Limits per
account and for everyone together always work.
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.core import alerts
from app.core.client_ip import AddressRefused, network_of, visitor_address
from app.core.config import settings
from app.core.database import get_db
from app.models.rate_limit_event import RateLimitEvent
from app.services.auth import login_throttle

logger = logging.getLogger(__name__)

# "RATE": separates these advisory locks from the others.
_LOCK_NAMESPACE = 0x52415445
RETENTION = timedelta(days=2)
EVERYONE = "all"
# An IPv6 /48 holds 65,536 /64s, so changing /64 must not reset the count.
_IPV6_SITE_FACTOR = 4

VERIFICATION_EMAILS = "verification_email"
RESET_EMAILS = "reset_email"


class RateLimited(Exception):
    def __init__(self, scope: str, key: str, retry_after_seconds: int):
        super().__init__("Rate limit reached.")
        self.scope = scope
        self.for_everyone = key == EVERYONE
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class Limit:
    scope: str
    key: str
    maximum: int
    # A sliding window; None counts the current UTC calendar day, which
    # is how Resend counts its daily allowance.
    window: timedelta | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_key(limit: Limit) -> int:
    digest = hashlib.sha256(f"{limit.scope}:{limit.key}".encode()).digest()
    return int.from_bytes(digest[:4], "big", signed=True)


def _check(db: Session, limit: Limit, now: datetime) -> None:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    counted = select(RateLimitEvent.created_at).where(
        RateLimitEvent.scope == limit.scope, RateLimitEvent.key == limit.key
    )
    if limit.window is None:
        counted = counted.where(RateLimitEvent.created_at >= midnight)
    else:
        counted = counted.where(RateLimitEvent.created_at > now - limit.window)
    recent = db.scalars(counted.order_by(RateLimitEvent.created_at.desc()).limit(limit.maximum)).all()
    if len(recent) < limit.maximum:
        return
    if limit.window is None:
        allowed_again = midnight + timedelta(days=1)
    else:
        oldest = recent[-1] if recent[-1].tzinfo else recent[-1].replace(tzinfo=timezone.utc)
        allowed_again = oldest + limit.window
    raise RateLimited(limit.scope, limit.key, max(1, int((allowed_again - now).total_seconds()) + 1))


def take(db: Session, limits: list[Limit], now: datetime | None = None, *, commit: bool = True) -> list[int]:
    """Count one action against every limit, or raise RateLimited and
    count it against none. Returns the new rows' ids, for give_back.

    With commit=False the rows join the caller's transaction, which must
    commit, or roll back on RateLimited."""
    if not limits:
        return []
    now = now or _now()
    try:
        if db.get_bind().dialect.name == "postgresql":
            # Always in the same order, so two requests cannot deadlock.
            for key in sorted({_lock_key(limit) for limit in limits}):
                db.execute(
                    text("SELECT pg_advisory_xact_lock(:namespace, :key)"), {"namespace": _LOCK_NAMESPACE, "key": key}
                )
        for limit in limits:
            _check(db, limit, now)
        # Old rows, a batch at a time, skipping any another request is deleting.
        expired = (
            select(RateLimitEvent.id)
            .where(RateLimitEvent.created_at < now - RETENTION)
            .limit(500)
            .with_for_update(skip_locked=True)
        )
        give_back(db, list(db.scalars(expired)))
        rows = [RateLimitEvent(scope=limit.scope, key=limit.key, created_at=now) for limit in limits]
        db.add_all(rows)
        db.flush()
        ids = [row.id for row in rows]
        if commit:
            db.commit()
        return ids
    except Exception:
        if commit:
            db.rollback()
        raise


def give_back(db: Session, ids: list[int]) -> None:
    """Uncount an action, in the caller's transaction."""
    if ids:
        db.execute(delete(RateLimitEvent).where(RateLimitEvent.id.in_(ids)))


def used_today(db: Session, scope: str) -> int:
    midnight = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(
        select(func.count())
        .select_from(RateLimitEvent)
        .where(RateLimitEvent.scope == scope, RateLimitEvent.key == EVERYONE, RateLimitEvent.created_at >= midnight)
    )


# --- Visitors ---------------------------------------------------------------------------


def require_visitor(request: Request) -> str | None:
    """The visitor's address, None when no trusted header is configured,
    or 400 when the header cannot be trusted."""
    try:
        return visitor_address(request)
    except AddressRefused as refused:
        logger.warning("Client address header refused", extra={"reason": refused.reason})
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your connection could not be verified. Please try again.",
        )


def visitor_limits(address: str | None, scope: str, maximum: int, window: timedelta | None) -> list[Limit]:
    if address is None:
        return []
    limits = [Limit(scope, login_throttle.network_key(network_of(address)), maximum, window)]
    if ":" in address:
        site = login_throttle.network_key(network_of(address, 48))
        limits.append(Limit(scope, site, maximum * _IPV6_SITE_FACTOR, window))
    return limits


def too_many(limited: RateLimited, detail: str) -> HTTPException:
    logger.warning("Rate limit reached", extra={"scope": limited.scope, "for_everyone": limited.for_everyone})
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=detail,
        headers={"Retry-After": str(limited.retry_after_seconds)},
    )


def _hourly(request: Request, db: Session, scope: str, maximum: int) -> None:
    try:
        take(db, visitor_limits(require_visitor(request), scope, maximum, timedelta(hours=1)))
    except RateLimited as limited:
        raise too_many(limited, "Too many requests from your network. Please try again later.")


def limit_email_requests(request: Request, db: Session = Depends(get_db)) -> None:
    """Asking for a reset or verification email. Every request counts,
    whether or not the address has an account."""
    _hourly(request, db, "email_request", settings.EMAIL_REQUEST_MAX_PER_CLIENT)


def limit_link_use(request: Request, db: Session = Depends(get_db)) -> None:
    """Presenting a token from an email: verification, reset, invitation."""
    _hourly(request, db, "link_use", settings.LINK_USE_MAX_PER_CLIENT)


# --- Daily email shares ------------------------------------------------------------------


def _alert_if_shared(limited: RateLimited) -> None:
    if limited.for_everyone:
        alerts.monitor.raise_alert("email_share_used")


def take_registration(db: Session, address: str | None) -> None:
    """One registration of today's share, or 429. Taken before anything
    is created: an account that cannot be emailed cannot be verified."""
    limits = visitor_limits(address, "registration_day", settings.REGISTRATION_MAX_PER_CLIENT_PER_DAY, None)
    limits.append(Limit(VERIFICATION_EMAILS, EVERYONE, settings.VERIFICATION_EMAILS_PER_DAY))
    try:
        take(db, limits)
    except RateLimited as limited:
        _alert_if_shared(limited)
        raise too_many(limited, "Registration has reached its limit for today. Please try again tomorrow.")


def take_account_email(db: Session, scope: str, email: str) -> None:
    """One email to an existing account, in the caller's transaction.
    Raises RateLimited; the caller must not tell the visitor, since only
    existing accounts get this far."""
    shared = settings.RESET_EMAILS_PER_DAY if scope == RESET_EMAILS else settings.VERIFICATION_EMAILS_PER_DAY
    limits = [
        Limit(f"{scope}_account", login_throttle.account_key(email), settings.ACCOUNT_EMAILS_PER_DAY),
        Limit(scope, EVERYONE, shared),
    ]
    try:
        take(db, limits, commit=False)
    except RateLimited as limited:
        _alert_if_shared(limited)
        raise
