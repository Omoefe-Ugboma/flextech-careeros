from app.schemas.auth import CompanyRegister

from app.services.auth.password import holds_password_slot, release_password_slot
from app.services.auth.company_registration import (
    register_company as register_company_service,
    OrganizationEmailAlreadyRegisteredError,
)

import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.auth import AuthContext, get_auth_context, get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.demo_accounts import SESSION_LIFETIME as DEMO_SESSION_LIFETIME, is_demo_address
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import email_outbox
from app.services.organizations import notifications as organization_notices
from app.schemas.auth import (
    RegistrationAccepted,
    ChangePasswordRequest,
    DemoEntry,
    MyAccount,
    UserRegister,
    UserLogin,
    UserResponse,
    TokenResponse,
    EmailVerificationRequest,
    ResendVerificationRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    SessionsRevoked,
    SignedInSession,
)
from app.services.auth.devices import UNKNOWN as UNKNOWN_DEVICE, device_label
from app.services.auth.registration import (
    register_user,
    display_name,
    EmailAlreadyRegisteredError,
)
from app.services.auth.login import (
    authenticate_user,
    InvalidCredentialsError,
    InactiveAccountError,
    EmailNotVerifiedError,
    equalise_password_check,
)
from app.services.auth import (
    demo,
    login_throttle,
    privacy_notice,
    rate_limits,
    registration_invitations,
    registration_throttle,
    second_factor,
)
from app.services.auth.password_policy import password_problem
from app.services.auth import refresh as refresh_service
from app.services.auth.refresh import (
    RefreshBusy,
    RefreshRejected,
    SessionCredentialsChanged,
    SessionStateError,
    end_session,
    refresh_session,
    start_session,
)
from app.core.errors import (
    AppError,
    INTERNAL_ERROR_MESSAGE,
    build_error_body,
    code_for_status,
)
from app.services.auth.email_verification import (
    verify_email,
    resend_verification_token,
    InvalidVerificationTokenError,
    VerificationResendCooldownError,
)
from app.services.auth.password_reset import (
    CurrentPasswordIncorrectError,
    change_user_password,
    create_password_reset_token,
    reset_request_allowed,
    reset_user_password,
    InvalidPasswordResetTokenError,
)
from app.services.email import (
    send_registration_notice_email,
    send_verification_email,
    send_password_reset_email,
    EmailDeliveryError,
    log_email_delivery_failure,
)


logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)

REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"
REFRESH_INVALID_MESSAGE = "Refresh token is missing or invalid."


def _set_refresh_cookie(response: Response, raw_token: str, max_age: int) -> None:
    """The one place that sets the refresh cookie and its attributes."""
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=raw_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=max(max_age, 0),
        path=REFRESH_COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


def _error_clearing_cookie(request: Request, status_code: int, detail: str) -> JSONResponse:
    """An error response in the standard shape that also deletes the cookie."""
    response = JSONResponse(
        build_error_body(
            code_for_status(status_code),
            detail,
            getattr(request.state, "request_id", None),
        ),
        status_code=status_code,
    )
    _clear_refresh_cookie(response)
    return response


class RefreshBusyError(AppError):
    """The session was busy: the server did not process the refresh."""

    status_code = 503
    code = "refresh_busy"
    message = "Please try again."


REGISTRATION_ACCEPTED = (
    "Thank you. We have sent an email to the address you gave with the "
    "next step. If it does not arrive within a few minutes, check your "
    "spam folder."
)


def _email_status_for_duplicate(notice, logger_operation: str) -> bool:
    """Send the owner notice, if one is due, and say what a new
    registration would have said about its verification email."""
    if notice is None:
        # A notice went out recently (or this was a simultaneous
        # duplicate): send nothing, and answer as a new registration
        # would when delivery is working.
        return bool(settings.RESEND_API_KEY)
    try:
        send_registration_notice_email(
            recipient=notice.recipient,
            recipient_name=notice.recipient_name,
            kind=notice.kind,
            attempted_admin_email=notice.attempted_admin_email,
        )
        return True
    except EmailDeliveryError as exc:
        log_email_delivery_failure(logger, logger_operation, exc)
        return False


def _before_sending(db: Session) -> None:
    """The email provider may take many seconds: wait for it without the
    password turn or a database connection, which others need."""
    db.commit()
    release_password_slot()


def _check_conditions(db: Session, data: UserRegister | CompanyRegister, email: str, kind: str) -> None:
    """Before today's share of registrations is touched, so nobody
    without an invitation can use it up."""
    if registration_invitations.required():
        registration_invitations.check(db, data.invitation_token, email, kind)
    privacy_notice.check(data.privacy_notice_version)


def _throttle_registration(request: Request, db: Session) -> str | None:
    """Count this public registration attempt, or refuse it (429).
    Returns the visitor's address, if known."""
    address = rate_limits.require_visitor(request)
    try:
        registration_throttle.check_and_record(db, login_throttle.client_key(request))
    except registration_throttle.RegistrationThrottled as throttled:
        logger.warning("Registration refused: rate limit reached")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please try again later.",
            headers={"Retry-After": str(throttled.retry_after_seconds)},
        )
    return address


@router.post(
    "/register",
    response_model=RegistrationAccepted,
    status_code=status.HTTP_201_CREATED,
)
@holds_password_slot
def register(
    user_data: UserRegister,
    request: Request,
    db: Session = Depends(get_db),
):
    """Public candidate registration. The answer is the same whether or
    not the address already has an account; if it has, nothing is
    created and the owner is told by email instead."""
    address = _throttle_registration(request, db)
    _refuse_demo_address(str(user_data.email))
    _check_conditions(db, user_data, str(user_data.email), "candidate")
    _refuse_weak_password(user_data.password, str(user_data.email))
    rate_limits.take_registration(db, address)

    try:
        user, verification_token = register_user(
            db,
            user_data,
        )
    except EmailAlreadyRegisteredError as duplicate:
        logger.info("Registration with an existing account's address: nothing created")
        _before_sending(db)
        sent = _email_status_for_duplicate(duplicate.notice, "duplicate_registration_notice")
        return RegistrationAccepted(message=REGISTRATION_ACCEPTED, verification_email_sent=sent)

    user_id, recipient, name = user.id, user.email, display_name(user)
    _before_sending(db)
    sent = False
    try:
        send_verification_email(
            recipient=recipient,
            recipient_name=name,
            verification_token=verification_token,
        )
        sent = True
    except EmailDeliveryError as exc:
        log_email_delivery_failure(
            logger,
            "candidate_verification",
            exc,
            user_id=user_id,
        )

    return RegistrationAccepted(message=REGISTRATION_ACCEPTED, verification_email_sent=sent)


@router.post(
    "/register/company",
    response_model=RegistrationAccepted,
    status_code=status.HTTP_201_CREATED,
)
@holds_password_slot
def register_company_endpoint(
    company_data: CompanyRegister,
    request: Request,
    db: Session = Depends(get_db),
):
    """Public organisation registration: creates the organisation
    (awaiting platform approval) and its first administrator (pending
    membership, email to verify). The answer is the same when the
    administrator or organisation email is already registered; nothing
    is created then, and that address's owner is told by email."""
    address = _throttle_registration(request, db)
    _refuse_demo_address(str(company_data.admin_email), str(company_data.company_email))
    _check_conditions(db, company_data, str(company_data.admin_email), "organisation")
    _refuse_weak_password(company_data.password, str(company_data.admin_email))
    rate_limits.take_registration(db, address)

    try:
        user, _, verification_token = register_company_service(
            db,
            company_data,
        )
    except (EmailAlreadyRegisteredError, OrganizationEmailAlreadyRegisteredError) as duplicate:
        logger.info("Organisation registration with an existing address: nothing created")
        _before_sending(db)
        sent = _email_status_for_duplicate(duplicate.notice, "duplicate_registration_notice")
        return RegistrationAccepted(message=REGISTRATION_ACCEPTED, verification_email_sent=sent)

    user_id, recipient, name = user.id, user.email, display_name(user)
    _before_sending(db)
    sent = False
    try:
        send_verification_email(
            recipient=recipient,
            recipient_name=name,
            verification_token=verification_token,
        )
        sent = True
    except EmailDeliveryError as exc:
        log_email_delivery_failure(
            logger,
            "company_admin_verification",
            exc,
            user_id=user_id,
        )

    return RegistrationAccepted(message=REGISTRATION_ACCEPTED, verification_email_sent=sent)


@router.post(
    "/verify-email",
    response_model=UserResponse,
    dependencies=[Depends(rate_limits.limit_link_use)],
)
def verify_user_email(
    verification_data: EmailVerificationRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    notices: list[int] = []

    def enqueue_awaiting_review(user: User) -> None:
        # A company administrator whose organisation awaits review is told so.
        organization_id = db.scalar(
            select(OrganizationMembership.organization_id)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.role == "company_admin",
                OrganizationMembership.membership_status == "pending",
                Organization.is_active.is_(True),
                Organization.is_verified.is_(False),
            )
            .limit(1)
        )
        if organization_id is not None:
            notices.extend(organization_notices.enqueue(db, organization_id, "under_review", only_user_id=user.id))

    try:
        user = verify_email(db, verification_data.token, before_commit=enqueue_awaiting_review)
    except InvalidVerificationTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid or expired.",
        )

    if notices:
        background.add_task(email_outbox.deliver, db, notices)

    return user


# Resending a verification and asking for a password reset do all their
# work after the response has been sent. The answer then takes the same
# time whether or not the address has an account, so it reveals nothing.
# (The request's session stays open until its background tasks end.)


def _resend_verification(db: Session, email: str) -> None:
    if is_demo_address(email):
        return
    try:
        verification_token = resend_verification_token(
            db,
            email,
            before_change=lambda: rate_limits.take_account_email(db, rate_limits.VERIFICATION_EMAILS, email),
        )
        if verification_token is None:
            return
        send_verification_email(
            recipient=email.lower(),
            recipient_name=email.split("@")[0],
            verification_token=verification_token,
        )
    except VerificationResendCooldownError:
        pass
    except rate_limits.RateLimited as limited:
        logger.warning(
            "Verification email not sent: daily limit",
            extra={"scope": limited.scope, "for_everyone": limited.for_everyone},
        )
    except EmailDeliveryError as exc:
        log_email_delivery_failure(logger, "resend_verification", exc)
    except Exception as exc:  # noqa: BLE001 (the response has already been sent)
        db.rollback()
        logger.exception("Verification resend failed", extra={"error_type": type(exc).__name__})


@router.post(
    "/resend-verification",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limits.limit_email_requests)],
)
def resend_user_verification(
    request_data: ResendVerificationRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    background.add_task(_resend_verification, db, str(request_data.email))
    return {"message": ("If an eligible account exists, verification instructions will be sent.")}


# The same answer whether or not the account exists, and whether or
# not an email was sent (unknown, inactive or throttled).
FORGOT_PASSWORD_RESPONSE = {
    "message": "If an account exists with that email, password reset instructions will be sent."
}


def _send_password_reset(db: Session, email: str) -> None:
    if is_demo_address(email):
        return
    try:
        user = db.scalar(select(User).where(User.email == email))
        if user is None or not user.is_active:
            return
        user_id, recipient, name = user.id, user.email, display_name(user)
        if not reset_request_allowed(db, user_id):
            db.rollback()
            logger.info("Password reset request throttled", extra={"user_id": user_id})
            return
        try:
            rate_limits.take_account_email(db, rate_limits.RESET_EMAILS, recipient)
        except rate_limits.RateLimited as limited:
            db.rollback()
            logger.warning(
                "Password reset email not sent: daily limit",
                extra={"user_id": user_id, "scope": limited.scope, "for_everyone": limited.for_everyone},
            )
            return
        reset_token = create_password_reset_token(db, user_id)
        db.commit()
        try:
            send_password_reset_email(recipient=recipient, recipient_name=name, reset_token=reset_token)
        except EmailDeliveryError as exc:
            log_email_delivery_failure(logger, "password_reset", exc, user_id=user_id)
    except Exception as exc:  # noqa: BLE001 (the response has already been sent)
        db.rollback()
        logger.exception("Password reset request failed", extra={"error_type": type(exc).__name__})


@router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limits.limit_email_requests)],
)
def forgot_password(
    request_data: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    background.add_task(_send_password_reset, db, str(request_data.email).lower())
    return dict(FORGOT_PASSWORD_RESPONSE)


@router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limits.limit_link_use)],
)
@holds_password_slot
def reset_password(
    request_data: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    _refuse_weak_password(request_data.new_password)

    try:
        reset_user_password(
            db,
            raw_token=request_data.token,
            new_password=request_data.new_password,
        )

        return {"message": "Your password has been reset successfully."}

    except InvalidPasswordResetTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset link is invalid or expired.",
        )


def _refuse_demo_address(*emails: str) -> None:
    """Decided by the address alone, so it does not say whether an
    account exists."""
    if any(is_demo_address(email) for email in emails):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This address is reserved for the demonstration. Please use your own email address.",
        )


def _refuse_weak_password(password: str, email: str | None = None) -> None:
    """400 with a message the forms show, for a new password that is
    common or based on the email (services/auth/password_policy.py)."""
    problem = password_problem(password, email)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)


def _invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post(
    "/login",
    response_model=TokenResponse,
)
@holds_password_slot
def login(
    login_data: UserLogin,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    # Brute-force protection (see services/auth/login_throttle.py).
    account = login_throttle.account_key(str(login_data.email))
    address = rate_limits.require_visitor(request)
    client = login_throttle.client_key(request)
    known_device = login_throttle.is_known_device(
        request.cookies.get(login_throttle.KNOWN_DEVICE_COOKIE), str(login_data.email)
    )

    # Counted as a failure until the password proves right.
    counted: list[int] = []
    if not known_device:
        try:
            counted = rate_limits.take(
                db,
                rate_limits.visitor_limits(
                    address, "sign_in_failure", settings.LOGIN_MAX_CLIENT_FAILURES, login_throttle.window()
                ),
                login_throttle.now(),
            )
        except rate_limits.RateLimited as limited:
            raise rate_limits.too_many(limited, "Too many sign-in attempts. Please wait a few minutes and try again.")

    login_throttle.lock_account(db, account)

    if login_throttle.account_locked(db, account):
        # Same work and same answer as a wrong password: the lock
        # reveals neither the account nor whether the password was right.
        equalise_password_check(login_data.password)
        login_throttle.record(db, account, client, "locked")
        db.commit()
        logger.info("Sign-in refused: account temporarily locked")
        raise _invalid_credentials()

    try:
        authenticated = authenticate_user(
            db,
            login_data,
        )
    except InvalidCredentialsError:
        login_throttle.record(db, account, client, "failure")
        db.commit()
        if login_throttle.account_locked(db, account):
            logger.warning("Account temporarily locked after repeated failed sign-ins")
        raise _invalid_credentials()
    except InactiveAccountError:
        # The password was right: earlier failures stop counting.
        rate_limits.give_back(db, counted)
        login_throttle.record(db, account, client, "success")
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive.",
        )
    except EmailNotVerifiedError:
        rate_limits.give_back(db, counted)
        login_throttle.record(db, account, client, "success")
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before logging in.",
        )

    rate_limits.give_back(db, counted)
    login_throttle.record(db, account, client, "success")

    try:
        # Re-checks the password hash under a shared lock on the user
        # row, then creates the session; commits once (the attempt
        # record above included).
        access_token, refresh_token = start_session(
            db,
            authenticated.user.id,
            authenticated.verified_hash,
            device_label(request.headers.get("user-agent")),
        )
    except SessionCredentialsChanged:
        # A password changed after it was verified gets the same answer
        # as a wrong password.
        raise _invalid_credentials()

    _set_refresh_cookie(
        response,
        refresh_token,
        int(DEMO_SESSION_LIFETIME.total_seconds())
        if is_demo_address(str(login_data.email))
        else settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )
    response.set_cookie(
        key=login_throttle.KNOWN_DEVICE_COOKIE,
        value=login_throttle.known_device_value(str(login_data.email)),
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=login_throttle.KNOWN_DEVICE_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
    )

    return TokenResponse(
        access_token=access_token,
    )


@router.post(
    "/demo",
    response_model=TokenResponse,
)
def explore_demo(
    entry: DemoEntry,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Open one of the fixed demo people, view-only and without a
    password. Answers 404 unless the demo is switched on."""
    try:
        access_token, refresh_token = demo.open_session(
            db, entry.persona, request, device_label(request.headers.get("user-agent"))
        )
    except rate_limits.RateLimited as limited:
        raise rate_limits.too_many(limited, "The demo has been opened many times. Please try again later.")
    except (demo.DemoUnavailable, SessionCredentialsChanged):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The demo is not available right now.",
        )
    logger.info("Demo session opened", extra={"persona": entry.persona})
    _set_refresh_cookie(response, refresh_token, int(DEMO_SESSION_LIFETIME.total_seconds()))
    return TokenResponse(access_token=access_token)


@router.get(
    "/me",
    response_model=MyAccount,
)
def get_my_profile(
    context: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    account = MyAccount.model_validate(context.user)
    account.second_factor_due = not context.second_factor_passed and second_factor.is_on(db, context.user)
    account.privacy_notice_due = privacy_notice.is_due(context.user)
    return account


@router.post(
    "/refresh",
    response_model=TokenResponse,
)
def refresh_access_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_refresh_token = request.cookies.get(REFRESH_COOKIE)

    if not raw_refresh_token:
        return _error_clearing_cookie(request, 401, REFRESH_INVALID_MESSAGE)

    try:
        outcome = refresh_session(db, raw_refresh_token)

    except RefreshRejected:
        # Every refusal looks the same; the reason is only logged.
        return _error_clearing_cookie(request, 401, REFRESH_INVALID_MESSAGE)

    except RefreshBusy:
        # Definitive: nothing was changed. The cookie is kept.
        raise RefreshBusyError(headers={"Retry-After": "1"})

    except SessionStateError:
        # Rolled back: nothing was confirmed, revoked or issued.
        logger.error("Refresh failed", extra={"error_type": "SessionStateError"})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not refresh the session.",
        )

    if outcome.new_refresh_token is not None:
        max_age = int((outcome.refresh_expires_at - refresh_service.utc_now()).total_seconds())
        _set_refresh_cookie(response, outcome.new_refresh_token, max_age)

    return TokenResponse(
        access_token=outcome.access_token,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_refresh_token = request.cookies.get(REFRESH_COOKIE)

    if raw_refresh_token:
        try:
            # Revokes the whole session, whatever the token's state.
            end_session(db, raw_refresh_token)
        except Exception as exc:
            # Rolled back. The cookie is still deleted.
            logger.error("Logout failed", extra={"error_type": type(exc).__name__})
            return _error_clearing_cookie(request, 500, INTERNAL_ERROR_MESSAGE)

    _clear_refresh_cookie(response)

    response.status_code = status.HTTP_204_NO_CONTENT

    return response


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
)
@holds_password_slot
def change_password(
    request_data: ChangePasswordRequest,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change the password and end every session, this one included:
    the refresh cookie is cleared and the user signs in again."""

    if request_data.new_password == request_data.current_password:
        raise HTTPException(
            status_code=422,
            detail="Choose a new password that differs from the current one.",
        )

    _refuse_weak_password(request_data.new_password, current_user.email)

    try:
        change_user_password(
            db,
            current_user.id,
            request_data.current_password,
            request_data.new_password,
        )
    except CurrentPasswordIncorrectError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your current password is incorrect.",
        )

    _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


# --- Signed-in devices ------------------------------------------------------


@router.get(
    "/sessions",
    response_model=list[SignedInSession],
)
def list_my_sessions(
    db: Session = Depends(get_db),
    context: AuthContext = Depends(get_auth_context),
):
    """The caller's active sign-in sessions, newest first. Only the
    caller's own sessions are ever listed."""

    return [
        SignedInSession(
            id=family.id,
            device_label=family.device_label or UNKNOWN_DEVICE,
            created_at=family.created_at,
            last_used_at=family.last_used_at,
            expires_at=family.absolute_expires_at,
            current=family.id == context.session_id,
        )
        for family in refresh_service.list_active_sessions(db, context.user.id)
        # Demo accounts are shared: a visitor sees only their own session.
        if not context.user.is_demo or family.id == context.session_id
    ]


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_my_session(
    session_id: int,
    response: Response,
    db: Session = Depends(get_db),
    context: AuthContext = Depends(get_auth_context),
):
    """Sign out one of the caller's own sessions. Another user's session,
    an unknown id and an already ended session all answer 404."""

    if not refresh_service.revoke_own_session(db, context.user.id, session_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    if session_id == context.session_id:
        _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/sessions/revoke-others",
    response_model=SessionsRevoked,
)
def revoke_my_other_sessions(
    db: Session = Depends(get_db),
    context: AuthContext = Depends(get_auth_context),
):
    """Sign out every other device; this session stays signed in."""

    if context.session_id is None:
        # Without a bound session there is no "this device" to keep.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sign in again before signing out other devices.",
        )
    return SessionsRevoked(revoked=refresh_service.revoke_other_sessions(db, context.user.id, context.session_id))
