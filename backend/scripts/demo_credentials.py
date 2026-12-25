"""Close or issue the credentials of demo accounts. For the operator only.

    python -m scripts.demo_credentials close            (shows what would change)
    python -m scripts.demo_credentials close --execute
    python -m scripts.demo_credentials issue <address>

``close`` gives every demo account its own new random password, which is
never shown or stored, and signs out its sessions. Nobody can then sign
in to it with a password; visitors use "Explore the demo". One account
is different: demo.candidate@example.com gets the current DEMO_PASSWORD,
because the release checks sign in with it. Without DEMO_PASSWORD it is
closed too.

``issue`` gives one demo account a new random password and shows it once,
on a terminal only. The account stays view-only. Close it afterwards.

Only accounts recognised by core/demo_accounts.py are ever touched.
"""

from __future__ import annotations

import os
import secrets
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

RELEASE_CHECK_ACCOUNT = "demo.candidate@example.com"
MIN_PASSWORD_LENGTH = 12


def new_password() -> str:
    """256 random bits."""
    return secrets.token_urlsafe(32)


def unknown_password_hash() -> str:
    """The hash of a password that nobody has seen or will see."""
    from app.services.auth.password import hash_password

    return hash_password(new_password())


def demo_users(db: Session) -> list:
    from app.core.demo_accounts import DOMAIN, OLDER_ADDRESSES
    from app.models.user import User

    found = db.scalars(
        select(User).where(User.email.like(f"%{DOMAIN}") | User.email.in_(OLDER_ADDRESSES)).order_by(User.id)
    )
    return [user for user in found if user.is_demo]


def _set(db: Session, user, password_hash: str) -> int:
    from app.services.auth.refresh import revoke_user_sessions

    # The user row before its sessions, as everywhere.
    db.refresh(user, with_for_update={"key_share": True})
    user.hashed_password = password_hash
    return revoke_user_sessions(db, user.id, "password_reset")


def close(db: Session, *, execute: bool, release_check_password: str) -> int:
    from app.services.auth.password import hash_password

    users = demo_users(db)
    print(f"Demo accounts found: {len(users)}")
    if not execute:
        print("Nothing was changed. Add --execute to give each its own unknown password.")
        return 0
    keep = len(release_check_password) >= MIN_PASSWORD_LENGTH
    ended = 0
    for user in users:
        kept = keep and user.email == RELEASE_CHECK_ACCOUNT
        ended += _set(db, user, hash_password(release_check_password) if kept else unknown_password_hash())
        if kept:
            print(f"{RELEASE_CHECK_ACCOUNT} now has the current DEMO_PASSWORD, for the release checks.")
    db.commit()
    print(f"Done. Every demo account has a new password. Sessions ended: {ended}.")
    return 0


def issue(db: Session, email: str) -> int:
    from app.models.user import User
    from app.services.auth.password import hash_password

    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not user.is_demo:
        print("That is not a demo account. Nothing was changed.")
        return 1
    password = new_password()
    _set(db, user, hash_password(password))
    db.commit()
    print(f"New password for {user.email}, shown once: {password}")
    print("The account is view-only. Run close --execute when it is no longer needed.")
    return 0


def main(argv: list[str]) -> int:
    from app.core.database import SessionLocal

    if argv in (["close"], ["close", "--execute"]):
        with SessionLocal() as db:
            return close(db, execute="--execute" in argv, release_check_password=os.environ.get("DEMO_PASSWORD", ""))
    if len(argv) == 2 and argv[0] == "issue":
        if not sys.stdout.isatty():
            print("Refusing to run: a password would be written to a file or log. Use a terminal.")
            return 2
        with SessionLocal() as db:
            return issue(db, argv[1])
    print("Usage: python -m scripts.demo_credentials close [--execute] | issue <address>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
