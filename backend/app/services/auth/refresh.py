"""
Refresh-token sessions (families), Phase 3.7.

A family is one sign-in session. Every refresh token belongs to one
family and records its parent. States:

* active:     the confirmed current token (at most one per family);
* pending:    issued in a refresh response, not yet presented;
* rotated:    a former active token whose child was confirmed;
* superseded: a pending token whose sibling was confirmed first.

Presenting a rotated or superseded token is reuse and revokes the
family. A pending token becomes active the first time it is presented.
An active token presented again gets another distinct pending sibling
while its oldest pending child is younger than the repeat window (W),
up to REFRESH_MAX_PENDING (K) of them; past W it is treated as reuse.

Transactions: the public operations (start_session, refresh_session,
end_session) commit exactly once or roll back everything. The helpers
(_confirm, _revoke, _issue_child, revoke_user_sessions) only execute
statements and check row counts; they never commit or roll back.

Every family is locked (SELECT ... FOR UPDATE) before any of its
tokens is read for a decision or changed. A lock is never taken on a
family and then on the user row.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.demo_accounts import SESSION_LIFETIME as DEMO_SESSION_LIFETIME, is_demo_address
from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.services import audit
from app.services.auth.token import create_access_token


logger = logging.getLogger(__name__)

LOCK_NOT_AVAILABLE = "55P03"  # PostgreSQL SQLSTATE for a lock_timeout


class RefreshOutcome(NamedTuple):
    access_token: str
    # None when K pending children already exist: send no Set-Cookie,
    # the browser's current cookie stays valid.
    new_refresh_token: str | None
    refresh_expires_at: datetime | None


class RefreshRejected(Exception):
    """The refresh token can't be used: 401 and the cookie deleted."""

    def __init__(self, reason: str, log_fields: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.log_fields = log_fields or {}


class RefreshBusy(Exception):
    """The session lock wasn't obtained in time. Nothing was changed."""


class SessionStateError(Exception):
    """An unexpected state or row count: the operation was rolled back."""


class SessionCredentialsChanged(Exception):
    """
    At sign-in, the password, or the account's active or verified
    status, changed after the password was verified. No session created.
    """


class _Revoked(NamedTuple):
    reason: str
    log_fields: dict


def utc_now() -> datetime:
    """The clock used by this module (patched by tests)."""
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes despite timezone=True; they are UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def hash_refresh_token(token: str) -> str:
    """Return the SHA-256 hash of a refresh token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_raw_token() -> str:
    return secrets.token_urlsafe(64)


def _expect(expected: int, actual: int) -> None:
    if actual != expected:
        raise SessionStateError()


def _is_postgresql(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def _set_lock_timeout(db: Session) -> None:
    if _is_postgresql(db):
        milliseconds = int(settings.REFRESH_LOCK_TIMEOUT_SECONDS * 1000)
        db.execute(text(f"SET LOCAL lock_timeout = '{milliseconds}ms'"))


def _is_lock_timeout(exc: OperationalError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE


def _interval_bucket(token: RefreshToken, now: datetime) -> str:
    """How long ago the presented token was issued, coarsely."""
    seconds = (now - _aware(token.created_at)).total_seconds()
    for limit, label in ((120, "under_2m"), (3600, "under_1h"), (86400, "under_1d")):
        if seconds < limit:
            return label
    return "1d_or_more"


def _lock_family(db: Session, family_id: int) -> RefreshTokenFamily | None:
    return db.scalar(
        select(RefreshTokenFamily)
        .where(RefreshTokenFamily.id == family_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


# --- Statement helpers (never commit) --------------------------------------


def _insert_token(
    db: Session,
    family: RefreshTokenFamily,
    now: datetime,
    *,
    state: str,
    parent_id: int | None,
) -> tuple[str, RefreshToken]:
    raw = _new_raw_token()
    token = RefreshToken(
        user_id=family.user_id,
        family_id=family.id,
        parent_id=parent_id,
        state=state,
        # The service clock, not the database default: the repeat window
        # compares this with utc_now(), so both come from one clock.
        created_at=now,
        confirmed_at=now if state == "active" else None,
        token_hash=hash_refresh_token(raw),
        expires_at=min(
            now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            _aware(family.absolute_expires_at),
        ),
        is_revoked=False,
    )
    db.add(token)
    db.flush()
    return raw, token


def _create_family(
    db: Session, user_id: int, now: datetime, device_label: str | None = None, lifetime: timedelta | None = None
) -> tuple[RefreshTokenFamily, str]:
    family = RefreshTokenFamily(
        user_id=user_id,
        created_at=now,
        absolute_expires_at=now + (lifetime or timedelta(days=settings.REFRESH_FAMILY_MAX_DAYS)),
        device_label=device_label,
    )
    db.add(family)
    db.flush()
    raw, _ = _insert_token(db, family, now, state="active", parent_id=None)
    return family, raw


def _issue_child(
    db: Session, family: RefreshTokenFamily, parent: RefreshToken, now: datetime
) -> tuple[str, RefreshToken]:
    return _insert_token(db, family, now, state="pending", parent_id=parent.id)


def _confirm(db: Session, token: RefreshToken, now: datetime) -> None:
    """Pending token -> active; its parent -> rotated; siblings -> superseded."""
    siblings = db.scalar(
        select(func.count())
        .select_from(RefreshToken)
        .where(
            RefreshToken.parent_id == token.parent_id,
            RefreshToken.state == "pending",
            RefreshToken.id != token.id,
        )
    )
    # Parent first: the one-active-token-per-family index is checked on
    # every statement, so the child can only become active afterwards.
    _expect(
        1,
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.id == token.parent_id, RefreshToken.state == "active")
            .values(state="rotated", rotated_at=now, is_revoked=True)
            .execution_options(synchronize_session=False)
        ).rowcount,
    )
    _expect(
        1,
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.id == token.id, RefreshToken.state == "pending")
            .values(state="active", confirmed_at=now, is_revoked=False)
            .execution_options(synchronize_session=False)
        ).rowcount,
    )
    _expect(
        siblings,
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.parent_id == token.parent_id,
                RefreshToken.state == "pending",
                RefreshToken.id != token.id,
            )
            .values(state="superseded", superseded_at=now, is_revoked=True)
            .execution_options(synchronize_session=False)
        ).rowcount,
    )


def _pending_children(db: Session, parent_id: int) -> list:
    """
    (id, created_at) of the parent's pending children, oldest first.
    Scalar columns, never ORM objects: the values always come from this
    statement, not from a possibly stale object in the identity map.
    """
    return db.execute(
        select(RefreshToken.id, RefreshToken.created_at)
        .where(RefreshToken.parent_id == parent_id, RefreshToken.state == "pending")
        .order_by(RefreshToken.created_at, RefreshToken.id)
    ).all()


def _revoke_family_rows(db: Session, family_id: int, reason: str, now: datetime) -> None:
    """Revoke a locked, unrevoked family and every one of its tokens."""
    _expect(
        1,
        db.execute(
            update(RefreshTokenFamily)
            .where(RefreshTokenFamily.id == family_id, RefreshTokenFamily.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
            .execution_options(synchronize_session=False)
        ).rowcount,
    )
    # Tokens are only ever added to a family while its lock is held, and
    # the lock is held now, so this count can't change before the UPDATE.
    expected = db.scalar(select(func.count()).select_from(RefreshToken).where(RefreshToken.family_id == family_id))
    _expect(
        expected,
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id)
            .values(is_revoked=True)
            .execution_options(synchronize_session=False)
        ).rowcount,
    )


def _revoke(db: Session, family: RefreshTokenFamily, reason: str, token: RefreshToken, now: datetime) -> _Revoked:
    _revoke_family_rows(db, family.id, reason, now)
    return _Revoked(
        reason,
        {
            "user_id": family.user_id,
            "family_id": family.id,
            # Not "token_id": the log redactor blanks keys containing "token".
            "presented_id": token.id,
            "presented_state": token.state,
            "reason": reason,
            "interval_bucket": _interval_bucket(token, now),
        },
    )


def revoke_user_sessions(db: Session, user_id: int, reason: str) -> int:
    """
    Revoke all of a user's unrevoked families and their tokens.

    Families are locked in ascending id order. Statements only: the
    caller commits (the password reset commits once, with the password).
    Returns the number of families revoked.
    """
    now = utc_now()
    family_ids = db.scalars(
        select(RefreshTokenFamily.id)
        .where(RefreshTokenFamily.user_id == user_id, RefreshTokenFamily.revoked_at.is_(None))
        .order_by(RefreshTokenFamily.id)
        .with_for_update()
    ).all()
    for family_id in family_ids:
        _revoke_family_rows(db, family_id, reason, now)
    return len(family_ids)


# --- Operations (commit once) ---------------------------------------------


def start_session(db: Session, user_id: int, verified_hash: str, device_label: str | None = None) -> tuple[str, str]:
    """
    Create a sign-in session after verify_password succeeded against
    verified_hash. Returns (access token, raw refresh token).

    The user's credentials are re-read under FOR SHARE, as columns (never
    through the identity map, which may hold the User loaded before the
    password was verified). If the hash changed (a password reset
    committed meanwhile) or the account is no longer active and
    verified, nothing is created. Commits once.

    A demo account's session is short, however it was opened.
    """
    try:
        current = db.execute(
            select(User.hashed_password, User.is_active, User.is_verified, User.email)
            .where(User.id == user_id)
            .with_for_update(read=True)
        ).first()
        if (
            current is None
            or current.hashed_password != verified_hash
            or not current.is_active
            or not current.is_verified
        ):
            raise SessionCredentialsChanged()

        lifetime = DEMO_SESSION_LIFETIME if is_demo_address(current.email) else None
        family, raw = _create_family(db, user_id, utc_now(), device_label, lifetime)
        access = create_access_token(user_id, family.id)
        db.commit()
        return access, raw
    except Exception:
        db.rollback()
        raise


def refresh_session(db: Session, raw_token: str) -> RefreshOutcome:
    """The only place in the refresh path that commits or rolls back."""
    now = utc_now()
    try:
        decision = _decide(db, raw_token, now)
        db.commit()
    except RefreshRejected as exc:
        db.rollback()
        logger.info("Refresh rejected", extra={"reason": exc.reason, **exc.log_fields})
        raise
    except OperationalError as exc:
        db.rollback()
        if _is_lock_timeout(exc):
            logger.info("Refresh lock busy")
            raise RefreshBusy() from None
        raise
    except Exception:
        db.rollback()
        raise

    if isinstance(decision, _Revoked):
        # Committed above: the log never reports a rolled-back revocation.
        logger.warning("Refresh session revoked", extra=decision.log_fields)
        raise RefreshRejected(decision.reason)
    return decision


def _decide(db: Session, raw_token: str, now: datetime) -> RefreshOutcome | _Revoked:
    found = db.execute(
        select(RefreshToken.id, RefreshToken.family_id, RefreshToken.user_id).where(
            RefreshToken.token_hash == hash_refresh_token(raw_token)
        )
    ).first()
    if found is None:
        raise RefreshRejected("not_found")

    _set_lock_timeout(db)
    # Lock order: the user row before the family row, as everywhere.
    # FOR KEY SHARE is the lock the child token's foreign-key check
    # needs anyway; taking it first means a user deletion (FOR UPDATE)
    # either finishes before this refresh or waits for it, instead of
    # deadlocking with it. It doesn't conflict with a sign-in's FOR
    # SHARE or a password reset's FOR NO KEY UPDATE.
    if (
        db.execute(select(User.id).where(User.id == found.user_id).with_for_update(read=True, key_share=True)).first()
        is None
    ):
        raise RefreshRejected("session_gone")
    family = _lock_family(db, found.family_id)
    if family is None:
        # Deleted (account deletion cascaded) after the lookup.
        raise RefreshRejected("session_gone")
    # Re-read after the lock: every decision uses this read.
    token = db.get(RefreshToken, found.id, populate_existing=True)
    if token is None:
        raise RefreshRejected("session_gone")

    ids = {"user_id": family.user_id, "family_id": family.id}
    if family.revoked_at is not None or now >= _aware(family.absolute_expires_at):
        raise RefreshRejected("family_ended", ids)

    user = db.get(User, family.user_id, populate_existing=True)
    if user is None:
        raise RefreshRejected("session_gone", ids)
    if not user.is_active or not user.is_verified:
        return _revoke(db, family, "user_inactive", token, now)

    if now >= _aware(token.expires_at):
        raise RefreshRejected("idle_expired", ids)  # family NOT revoked (D8)

    if token.state in ("rotated", "superseded"):
        return _revoke(db, family, f"reuse_{token.state}", token, now)

    if token.state == "pending":
        _confirm(db, token, now)
    elif token.state != "active":
        raise SessionStateError()

    pending = _pending_children(db, token.id)
    if pending and (now - _aware(pending[0].created_at)).total_seconds() > settings.REFRESH_REPEAT_WINDOW_SECONDS:
        return _revoke(db, family, "reuse_stale_parent", token, now)

    family.last_used_at = now
    access = create_access_token(user.id, family.id)
    if len(pending) >= settings.REFRESH_MAX_PENDING:
        return RefreshOutcome(access, None, None)

    raw_child, child = _issue_child(db, family, token, now)
    return RefreshOutcome(access, raw_child, _aware(child.expires_at))


def end_session(db: Session, raw_token: str) -> bool:
    """
    Logout: revoke the presented token's family, whatever the token's
    state. Returns True if a family was revoked by this call. An unknown
    token, an already revoked family, or a family deleted meanwhile is
    not an error. Commits once.
    """
    try:
        found = db.execute(
            select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        ).first()
        if found is None:
            return False

        _set_lock_timeout(db)
        family = _lock_family(db, found.family_id)
        if family is None or family.revoked_at is not None:
            db.rollback()
            return False

        _revoke_family_rows(db, family.id, "logout", utc_now())
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


# --- The user's own list of signed-in devices ------------------------------


def list_active_sessions(db: Session, user_id: int) -> list[RefreshTokenFamily]:
    """The user's unrevoked, unexpired sessions, newest first."""
    now = utc_now()
    families = db.scalars(
        select(RefreshTokenFamily)
        .where(RefreshTokenFamily.user_id == user_id, RefreshTokenFamily.revoked_at.is_(None))
        .order_by(RefreshTokenFamily.created_at.desc(), RefreshTokenFamily.id.desc())
    ).all()
    return [family for family in families if now < _aware(family.absolute_expires_at)]


def revoke_own_session(db: Session, user_id: int, family_id: int) -> bool:
    """
    End one of the user's own sessions. False (nothing changed) if the
    session is not the user's, does not exist or is already revoked: the
    caller answers 404 in every case, so another user's session ids are
    not disclosed. Commits once.
    """
    try:
        _set_lock_timeout(db)
        if (
            db.execute(select(User.id).where(User.id == user_id).with_for_update(read=True, key_share=True)).first()
            is None
        ):
            db.rollback()
            return False
        family = _lock_family(db, family_id)
        if family is None or family.user_id != user_id or family.revoked_at is not None:
            db.rollback()
            return False
        _revoke_family_rows(db, family.id, "user_revoked", utc_now())
        audit.record(
            db,
            "user.sessions_revoked",
            actor_user_id=user_id,
            subject_user_id=user_id,
            details={"scope": "one", "session_id": family.id, "count": 1},
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


def revoke_other_sessions(db: Session, user_id: int, keep_family_id: int | None) -> int:
    """
    End every unrevoked session of the user except keep_family_id (the
    caller's own). Families are locked in ascending id order, like
    revoke_user_sessions. Returns how many were ended. Commits once.
    """
    try:
        _set_lock_timeout(db)
        now = utc_now()
        # Lock order: the user row before the family rows, as everywhere.
        if (
            db.execute(select(User.id).where(User.id == user_id).with_for_update(read=True, key_share=True)).first()
            is None
        ):
            db.rollback()
            return 0
        query = select(RefreshTokenFamily.id).where(
            RefreshTokenFamily.user_id == user_id, RefreshTokenFamily.revoked_at.is_(None)
        )
        if keep_family_id is not None:
            query = query.where(RefreshTokenFamily.id != keep_family_id)
        family_ids = db.scalars(query.order_by(RefreshTokenFamily.id).with_for_update()).all()
        for family_id in family_ids:
            _revoke_family_rows(db, family_id, "user_revoked", now)
        if family_ids:
            audit.record(
                db,
                "user.sessions_revoked",
                actor_user_id=user_id,
                subject_user_id=user_id,
                details={"scope": "others", "count": len(family_ids)},
            )
        db.commit()
        return len(family_ids)
    except Exception:
        db.rollback()
        raise
