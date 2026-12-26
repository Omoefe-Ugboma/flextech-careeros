"""Controlled, audited provisioning of platform administrators.

The only way to grant or remove the platform_admin role: there is no API
endpoint and no registration path. Each change needs a reason and the
operator's name, an explicit confirmation, and is written to the
append-only audit trail in the same transaction as the role change.

Rules:
* the account must already exist, be active and have a verified email;
* granting is refused if the account already has the role;
* removing is refused for the last remaining platform administrator.

Run with the environment's own DATABASE_URL (operators only). Creating a
production platform administrator needs the product owner's approval
first.
"""

import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.demo_accounts import is_demo_address
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit

ROLE = "platform_admin"


class ProvisioningRefused(Exception):
    pass


def _clean(value: str, label: str, minimum: int) -> str:
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
        raise ProvisioningRefused(f"The {label} contains special characters.")
    cleaned = " ".join(value.split())
    if len(cleaned) < minimum or len(cleaned) > 200:
        raise ProvisioningRefused(f"Give a {label} of {minimum} to 200 characters.")
    return cleaned


def _eligible_user(db: Session, email: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    if user is None:
        raise ProvisioningRefused("No account exists with that email.")
    if not user.is_active:
        raise ProvisioningRefused("This account is suspended or inactive.")
    if not user.is_verified:
        raise ProvisioningRefused("The account's email must be verified first.")
    return user


def _role(db: Session, user: User) -> UserRole | None:
    return db.scalar(select(UserRole).where(UserRole.user_id == user.id, UserRole.role == ROLE))


def grant(db: Session, email: str, reason: str, operator: str) -> User:
    """Grant the role and record it. The caller commits."""
    reason = _clean(reason, "reason", 10)
    operator = _clean(operator, "operator name", 2)
    if is_demo_address(email):
        raise ProvisioningRefused("A demo account cannot be a platform administrator.")
    user = _eligible_user(db, email)
    if _role(db, user) is not None:
        raise ProvisioningRefused("This account is already a platform administrator.")
    db.add(UserRole(user_id=user.id, role=ROLE))
    audit.record(
        db,
        "platform_admin.granted",
        subject_user_id=user.id,
        details={"reason": reason, "operator": operator, "via": "provisioning_script"},
    )
    return user


def revoke(db: Session, email: str, reason: str, operator: str) -> User:
    """Remove the role and record it. The caller commits."""
    reason = _clean(reason, "reason", 10)
    operator = _clean(operator, "operator name", 2)
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    if user is None:
        raise ProvisioningRefused("No account exists with that email.")
    role = _role(db, user)
    if role is None:
        raise ProvisioningRefused("This account is not a platform administrator.")
    # Lock every platform-admin role row so two removals cannot both see
    # "another administrator remains".
    holders = db.scalars(select(UserRole.id).where(UserRole.role == ROLE).with_for_update()).all()
    if len(holders) <= 1:
        raise ProvisioningRefused("This is the last platform administrator; grant the role to someone else first.")
    db.delete(role)
    audit.record(
        db,
        "platform_admin.revoked",
        subject_user_id=user.id,
        details={"reason": reason, "operator": operator, "via": "provisioning_script"},
    )
    return user


def count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(UserRole).where(UserRole.role == ROLE)) or 0


def run(action, argv=None, session_factory=None, confirm_input=input, verb=None, done=None) -> int:
    """Command-line entry shared by the grant and revoke scripts, and
    reset_second_factor.py (its own ``verb`` and ``done`` wording)."""
    import argparse

    verb = verb or f"{'grant' if action is grant else 'remove'} platform administrator access"
    done = done or f"platform administrator access {'granted to' if action is grant else 'removed from'}"
    parser = argparse.ArgumentParser(description=f"{verb[0].upper()}{verb[1:]} (audited).")
    parser.add_argument("email", help="Email address of the existing, verified account.")
    parser.add_argument("--reason", required=True, help="Why (stored in the audit trail).")
    parser.add_argument("--operator", required=True, help="Who is running this (stored in the audit trail).")
    parser.add_argument("--yes", action="store_true", help="Skip the typed confirmation (for runbooks).")
    args = parser.parse_args(argv)

    if not args.yes:
        answer = confirm_input(f"Type the email address again to {verb}: ")
        if answer.strip().lower() != args.email.strip().lower():
            print("Not confirmed. Nothing was changed.")
            return 1

    if session_factory is None:
        from app.core.database import SessionLocal as session_factory

    with session_factory() as db:
        try:
            user = action(db, args.email, args.reason, args.operator)
            db.commit()
        except ProvisioningRefused as refused:
            db.rollback()
            print(f"Refused: {refused} Nothing was changed.")
            return 1
        except Exception:
            db.rollback()
            print("Database error. Nothing was changed.")
            return 1
        print(
            f"Done: {done} user {user.id}. Platform administrators now: {count(db)}. The change is in the audit trail."
        )
        return 0
