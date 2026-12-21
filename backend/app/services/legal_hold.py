"""Legal holds: a platform administrator pauses erasure of an account.

Placing and releasing a hold are audited (with the stated reason, which
only platform administrators can read). The account-deletion purge
skips an account while it is held. Nothing else changes for the user,
who is not told (disclosure is a legal decision, not this code's).
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.legal_hold import LegalHold
from app.models.user import User
from app.services import audit


class HoldNotFound(Exception):
    pass


class HoldConflict(Exception):
    pass


def active_hold(db: Session, user_id: int) -> LegalHold | None:
    return db.scalar(select(LegalHold).where(LegalHold.user_id == user_id, LegalHold.released_at.is_(None)))


def is_held(db: Session, user_id: int) -> bool:
    return active_hold(db, user_id) is not None


def place_hold(db: Session, user_id: int, actor: User, reason: str) -> LegalHold:
    """Statements only; the caller commits. The user row is locked so two
    administrators placing a hold at once cannot both succeed."""
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HoldNotFound()
    if user.id == actor.id:
        raise HoldConflict("You cannot place a legal hold on your own account.")
    if active_hold(db, user.id) is not None:
        raise HoldConflict("This account already has an active legal hold.")
    hold = LegalHold(
        user_id=user.id,
        user_id_snapshot=user.id,
        reason=reason,
        placed_by_user_id=actor.id,
        placed_at=datetime.now(timezone.utc),
    )
    db.add(hold)
    try:
        db.flush()
    except IntegrityError:
        # The one-active-hold index: another hold won a race.
        raise HoldConflict("This account already has an active legal hold.") from None
    audit.record(
        db,
        "user.legal_hold_placed",
        actor_user_id=actor.id,
        subject_user_id=user.id,
        details={"hold_id": hold.id, "reason": reason},
    )
    return hold


def release_hold(db: Session, user_id: int, actor: User, reason: str) -> LegalHold:
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HoldNotFound()
    hold = active_hold(db, user.id)
    if hold is None:
        raise HoldConflict("This account has no active legal hold.")
    hold.released_at = datetime.now(timezone.utc)
    hold.released_by_user_id = actor.id
    hold.release_reason = reason
    audit.record(
        db,
        "user.legal_hold_released",
        actor_user_id=actor.id,
        subject_user_id=user.id,
        details={"hold_id": hold.id, "reason": reason},
    )
    return hold


def describe(hold: LegalHold | None) -> dict | None:
    if hold is None:
        return None
    return {
        "id": hold.id,
        "reason": hold.reason,
        "placed_at": hold.placed_at,
        "placed_by_user_id": hold.placed_by_user_id,
    }
