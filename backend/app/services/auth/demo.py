"""Opening the demo without a password (docs/demo/demo-access-design.md)."""

from datetime import timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import release_controls
from app.core.config import settings
from app.core.demo_accounts import ENTRIES_PER_DAY, ENTRIES_PER_VISITOR_PER_HOUR, PERSONAS, Persona
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth import rate_limits
from app.services.auth.refresh import start_session

SCOPE = "demo_entry"


class DemoUnavailable(Exception):
    """Switched off, not one of the personas, or not a safe account to open."""


def personas() -> tuple[Persona, ...]:
    """The people a visitor can choose; none unless the demo is switched on."""
    enabled = settings.DEMO_LOGIN_ENABLED and settings.DATA_MODE == release_controls.DEMO
    return PERSONAS if enabled else ()


def open_session(db: Session, persona_id: str, request: Request, device: str | None) -> tuple[str, str]:
    """(access token, refresh token) of a short, view-only session.
    Raises DemoUnavailable or rate_limits.RateLimited."""
    persona = next((p for p in personas() if p.id == persona_id), None)
    if persona is None:
        raise DemoUnavailable()
    limits = rate_limits.visitor_limits(
        rate_limits.require_visitor(request), SCOPE, ENTRIES_PER_VISITOR_PER_HOUR, timedelta(hours=1)
    )
    limits.append(rate_limits.Limit(SCOPE, rate_limits.EVERYONE, ENTRIES_PER_DAY, timedelta(days=1)))
    rate_limits.take(db, limits)

    user = db.scalar(select(User).where(User.email == persona.email))
    if user is None or not user.is_demo:
        raise DemoUnavailable()
    if db.scalar(select(UserRole.id).where(UserRole.user_id == user.id, UserRole.role == "platform_admin")):
        raise DemoUnavailable()
    # Refuses an inactive or unverified account.
    return start_session(db, user.id, user.hashed_password, device)
