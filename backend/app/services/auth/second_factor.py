"""A second factor for platform administrators: an authenticator app
(TOTP, RFC 6238: SHA-1, 6 digits, 30 seconds) and one-time recovery codes.

* The authenticator secret is HMAC-SHA256(SECOND_FACTOR_KEY, user id and
  salt); only the salt is stored. Reading the database gives no codes.
* A correct code marks the sign-in session. From confirmation on, a
  session of that account can do nothing before that (api/dependencies/
  auth.py), so a stolen password alone is not enough.
* A code works once, one step early or late is accepted, and attempts
  are limited per account, across sessions and addresses.
* Lost app and recovery codes: scripts/reset_second_factor.py, run by
  someone with server access.
"""

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.second_factor import SecondFactorRecoveryCode, UserSecondFactor
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit
from app.services.auth import rate_limits

STEP_SECONDS = 30
DIGITS = 6
RECOVERY_CODES = 10
SCOPE = "second_factor"
ISSUER = "FlexTech CareerOS"
# Three steps are valid at once, so 30 guesses a day find a code with a
# chance of about 1 in 11,000.
ATTEMPTS_PER_WINDOW = 10
ATTEMPTS_PER_DAY = 30
WINDOW = timedelta(minutes=15)


class SecondFactorRequired(AppError):
    """Signed in, but this session has not entered its code yet."""

    status_code = 403
    code = "second_factor_required"
    message = "Enter the code from your authenticator app to continue."


class SecondFactorSetupRequired(AppError):
    status_code = 403
    code = "second_factor_setup_required"
    message = "Set up two-step sign-in in Settings before using platform administration."


class SecondFactorUnavailable(AppError):
    status_code = 503
    code = "second_factor_unavailable"
    message = "Two-step sign-in is not configured on this server."


class CodeRefused(AppError):
    status_code = 400
    code = "second_factor_code_refused"
    message = "That code is not correct, or was already used. Wait for the next code and try again."


class NotAllowed(AppError):
    status_code = 409
    code = "second_factor_not_allowed"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Codes -------------------------------------------------------------------


def secret_for(user_id: int, salt: str) -> bytes:
    """20 bytes, the length RFC 4226 recommends."""
    if settings.SECOND_FACTOR_KEY is None:
        raise SecondFactorUnavailable()
    message = f"careeros-totp:{user_id}:{salt}".encode()
    return hmac.new(settings.SECOND_FACTOR_KEY.encode(), message, hashlib.sha256).digest()[:20]


def code_at(secret: bytes, step: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def step_of(now: datetime) -> int:
    return int(now.timestamp()) // STEP_SECONDS


def _matching_step(secret: bytes, code: str, now: datetime) -> int | None:
    current = step_of(now)
    found = None
    for step in (current - 1, current, current + 1):  # always all three
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            found = step
    return found


def _recovery_hash(user_id: int, code: str) -> str:
    # The codes carry 80 random bits, so a fast hash is enough.
    return hashlib.sha256(f"{user_id}:{code}".encode()).hexdigest()


# --- State -------------------------------------------------------------------


def _is_admin(db: Session, user: User) -> bool:
    found = select(UserRole.id).where(UserRole.user_id == user.id, UserRole.role == "platform_admin")
    return db.scalar(found) is not None and not user.is_demo


def confirmed(user_id):
    """A condition for queries: this user has a second factor in force."""
    return (
        select(UserSecondFactor.user_id)
        .where(UserSecondFactor.user_id == user_id, UserSecondFactor.confirmed_at.is_not(None))
        .exists()
    )


def is_on(db: Session, user: User) -> bool:
    return bool(db.scalar(select(confirmed(user.id))))


def state(db: Session, user: User) -> dict:
    factor = db.get(UserSecondFactor, user.id)
    enabled = factor is not None and factor.confirmed_at is not None
    left = db.scalar(
        select(func.count())
        .select_from(SecondFactorRecoveryCode)
        .where(SecondFactorRecoveryCode.user_id == user.id, SecondFactorRecoveryCode.used_at.is_(None))
    )
    return {
        "enabled": enabled,
        "available": settings.SECOND_FACTOR_KEY is not None and _is_admin(db, user),
        "required": settings.ADMIN_SECOND_FACTOR_REQUIRED and _is_admin(db, user),
        "recovery_codes_left": left if enabled else 0,
    }


# --- Checking a code ---------------------------------------------------------


def _count_attempt(db: Session, user: User) -> list[int]:
    """Committed before the code is looked at, so a refusal always counts."""
    key = str(user.id)
    limits = [
        rate_limits.Limit(SCOPE, key, ATTEMPTS_PER_WINDOW, WINDOW),
        rate_limits.Limit(f"{SCOPE}_day", key, ATTEMPTS_PER_DAY, timedelta(days=1)),
    ]
    try:
        return rate_limits.take(db, limits)
    except rate_limits.RateLimited as limited:
        raise rate_limits.too_many(limited, "Too many codes were tried. Please wait and try again.")


def _accept(db: Session, user: User, raw: str, *, recovery: bool) -> bool:
    """Whether ``raw`` is right, using it up. Returns True for a recovery
    code. Statements only. Raises CodeRefused."""
    code = "".join(ch for ch in raw.upper() if ch.isalnum())
    now = _now()
    if len(code) == DIGITS and code.isascii() and code.isdigit():
        factor = db.get(UserSecondFactor, user.id)
        step = _matching_step(secret_for(user.id, factor.salt), code, now) if factor else None
        if step is not None:
            # One conditional UPDATE: of two uses of one code, one wins.
            used = db.execute(
                update(UserSecondFactor)
                .where(
                    UserSecondFactor.user_id == user.id,
                    UserSecondFactor.salt == factor.salt,
                    or_(UserSecondFactor.last_used_step.is_(None), UserSecondFactor.last_used_step < step),
                )
                .values(last_used_step=step)
                .execution_options(synchronize_session=False)
            )
            if used.rowcount == 1:
                return False
    elif recovery:
        used = db.execute(
            update(SecondFactorRecoveryCode)
            .where(
                SecondFactorRecoveryCode.user_id == user.id,
                SecondFactorRecoveryCode.code_hash == _recovery_hash(user.id, code),
                SecondFactorRecoveryCode.used_at.is_(None),
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )
        if used.rowcount == 1:
            audit.record(
                db, "user.second_factor_recovery_used", actor_user_id=user.id, subject_user_id=user.id, now=now
            )
            return True
    raise CodeRefused()


def _mark_session(db: Session, user: User, session_id: int | None) -> None:
    marked = db.execute(
        update(RefreshTokenFamily)
        .where(
            RefreshTokenFamily.id == session_id,
            RefreshTokenFamily.user_id == user.id,
            RefreshTokenFamily.revoked_at.is_(None),
        )
        .values(second_factor_at=_now())
        .execution_options(synchronize_session=False)
    )
    if marked.rowcount != 1:
        raise NotAllowed("Sign in again, then enter your code.")


def _new_recovery_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(SecondFactorRecoveryCode).where(SecondFactorRecoveryCode.user_id == user.id))
    codes = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    db.add_all(SecondFactorRecoveryCode(user_id=user.id, code_hash=_recovery_hash(user.id, code)) for code in codes)
    return ["-".join(code[i : i + 4] for i in range(0, 16, 4)) for code in codes]


# --- Operations (each commits once) ------------------------------------------


def begin_setup(db: Session, user: User) -> dict:
    """A new secret, not in force until confirm(). The caller has checked
    the password. Shown once; asking again replaces it."""
    if settings.SECOND_FACTOR_KEY is None:
        raise SecondFactorUnavailable()
    if not _is_admin(db, user):
        raise NotAllowed("Two-step sign-in is for platform administrators.")
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    factor = db.get(UserSecondFactor, user.id, populate_existing=True)
    if factor is not None and factor.confirmed_at is not None:
        db.rollback()
        raise NotAllowed("Two-step sign-in is already on.")
    if factor is None:
        factor = UserSecondFactor(user_id=user.id, salt="")
        db.add(factor)
    factor.salt = secrets.token_hex(16)
    factor.created_at = _now()
    factor.last_used_step = None
    key = base64.b32encode(secret_for(user.id, factor.salt)).decode()
    label = quote(f"{ISSUER}:{user.email}")
    db.commit()
    return {"key": key, "uri": f"otpauth://totp/{label}?{urlencode({'secret': key, 'issuer': ISSUER})}"}


def confirm(db: Session, user: User, session_id: int | None, code: str) -> list[str]:
    """Turn it on with the app's first code. Returns the recovery codes,
    shown once. Other sessions must enter a code from now on."""
    counted = _count_attempt(db, user)
    try:
        db.scalar(select(User.id).where(User.id == user.id).with_for_update())
        factor = db.get(UserSecondFactor, user.id, populate_existing=True)
        if factor is None or factor.confirmed_at is not None:
            raise NotAllowed("Start setting up two-step sign-in again.")
        _accept(db, user, code, recovery=False)
        _mark_session(db, user, session_id)
        db.execute(
            update(UserSecondFactor)
            .where(UserSecondFactor.user_id == user.id)
            .values(confirmed_at=_now())
            .execution_options(synchronize_session=False)
        )
        codes = _new_recovery_codes(db, user)
        audit.record(db, "user.second_factor_enabled", actor_user_id=user.id, subject_user_id=user.id)
        rate_limits.give_back(db, counted)
        db.commit()
        return codes
    except Exception:
        db.rollback()
        raise


def verify(db: Session, user: User, session_id: int | None, code: str) -> None:
    counted = _count_attempt(db, user)
    try:
        if not is_on(db, user):
            raise NotAllowed("Two-step sign-in is not on for this account.")
        _accept(db, user, code, recovery=True)
        _mark_session(db, user, session_id)
        rate_limits.give_back(db, counted)
        db.commit()
    except Exception:
        db.rollback()
        raise


def renew_recovery_codes(db: Session, user: User, code: str) -> list[str]:
    counted = _count_attempt(db, user)
    try:
        _accept(db, user, code, recovery=False)
        codes = _new_recovery_codes(db, user)
        rate_limits.give_back(db, counted)
        db.commit()
        return codes
    except Exception:
        db.rollback()
        raise


def _remove(db: Session, user_id: int) -> bool:
    db.execute(delete(SecondFactorRecoveryCode).where(SecondFactorRecoveryCode.user_id == user_id))
    return db.execute(delete(UserSecondFactor).where(UserSecondFactor.user_id == user_id)).rowcount == 1


def disable(db: Session, user: User, code: str) -> None:
    """The caller has checked the password."""
    if settings.ADMIN_SECOND_FACTOR_REQUIRED and _is_admin(db, user):
        raise NotAllowed("Platform administrators must keep two-step sign-in on.")
    counted = _count_attempt(db, user)
    try:
        _accept(db, user, code, recovery=True)
        _remove(db, user.id)
        audit.record(db, "user.second_factor_disabled", actor_user_id=user.id, subject_user_id=user.id)
        rate_limits.give_back(db, counted)
        db.commit()
    except Exception:
        db.rollback()
        raise


def reset_by_operator(db: Session, user: User, operator: str, reason: str) -> bool:
    """For a lost app and lost recovery codes. Signs the account out
    everywhere. Commits. False if there was nothing to reset."""
    from app.services.auth.refresh import revoke_user_sessions

    if not _remove(db, user.id):
        db.rollback()
        return False
    revoke_user_sessions(db, user.id, "logout")
    audit.record(
        db, "user.second_factor_reset", subject_user_id=user.id, details={"operator": operator, "reason": reason}
    )
    db.commit()
    return True
