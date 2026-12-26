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
from app.services.auth import privacy_notice, second_factor
from app.services.auth.token import decode_access_token


bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    user: User
    # The sign-in session (refresh-token family) the access token belongs
    # to. None only for tokens minted without one (tests, and tokens
    # issued before sessions were bound, which expire within minutes).
    session_id: int | None
    # This session has passed the account's second factor.
    second_factor_passed: bool = False


# What a session may reach before it has entered its second-factor code.
BEFORE_SECOND_FACTOR = ("/api/v1/auth/me", "/api/v1/auth/second-factor", "/api/v1/auth/second-factor/verify")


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
    demo accounts are kept to reading, sessions wait for their second
    factor, and a changed privacy notice must be accepted before
    anything is changed.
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

    passed = False
    if session_id is None:
        waiting = db.scalar(select(second_factor.confirmed(user.id)))
    else:
        family = db.execute(
            select(
                RefreshTokenFamily.second_factor_at,
                second_factor.confirmed(user.id).label("has_second_factor"),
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
        passed = family.second_factor_at is not None and family.has_second_factor
        waiting = family.has_second_factor and not passed

    if waiting and request.url.path not in BEFORE_SECOND_FACTOR:
        raise second_factor.SecondFactorRequired()

    if request.method not in READING:
        if user.is_demo:
            raise DemoViewOnly()
        if privacy_notice.is_due(user) and not request.url.path.startswith(privacy_notice.ALLOWED_BEFORE_ACCEPTING):
            raise privacy_notice.PrivacyNoticeDue()

    return AuthContext(user=user, session_id=session_id, second_factor_passed=passed)


def get_current_user(context: AuthContext = Depends(get_auth_context)) -> User:
    """
    Retrieve the currently authenticated user from a valid access token.
    """

    return context.user
