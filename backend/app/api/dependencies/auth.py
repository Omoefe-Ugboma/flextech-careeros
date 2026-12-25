from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.demo_accounts import READING, DemoViewOnly
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.services.auth.token import decode_access_token


bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    user: User
    # The sign-in session (refresh-token family) the access token belongs
    # to. None only for tokens minted without one (tests, and tokens
    # issued before sessions were bound, which expire within minutes).
    session_id: int | None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def get_auth_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthContext:
    """
    Validate the access token and return its user and session.

    A token bound to a session is refused once that session is revoked
    (sign-out, password reset or change, "sign out other devices",
    account deletion) or has passed its absolute expiry, or if it
    belongs to another user.

    Every signed-in request passes through here, so this is also where
    demo accounts are kept to reading.
    """

    unauthorized_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized_error

    try:
        payload = decode_access_token(credentials.credentials)

        user_id = int(payload["sub"])
        raw_sid = payload.get("sid")
        session_id = None if raw_sid is None else int(raw_sid)

    except (InvalidTokenError, KeyError, ValueError, TypeError):
        raise unauthorized_error

    user = db.scalar(select(User).where(User.id == user_id))

    if user is None or not user.is_active:
        raise unauthorized_error

    if session_id is not None:
        family = db.execute(
            select(
                RefreshTokenFamily.user_id,
                RefreshTokenFamily.revoked_at,
                RefreshTokenFamily.absolute_expires_at,
            ).where(RefreshTokenFamily.id == session_id)
        ).first()
        if (
            family is None
            or family.user_id != user.id
            or family.revoked_at is not None
            or datetime.now(timezone.utc) >= _aware(family.absolute_expires_at)
        ):
            raise unauthorized_error

    if user.is_demo and request.method not in READING:
        raise DemoViewOnly()

    return AuthContext(user=user, session_id=session_id)


def get_current_user(context: AuthContext = Depends(get_auth_context)) -> User:
    """
    Retrieve the currently authenticated user from a valid access token.
    """

    return context.user
