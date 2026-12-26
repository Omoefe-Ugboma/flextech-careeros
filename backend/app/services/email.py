import logging
import time
import uuid
from urllib.parse import urlencode

import resend
import resend.exceptions
from app.core import alerts
from app.core.config import settings
from app.core.demo_accounts import is_demo_address


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered."""


class EmailNotConfiguredError(EmailDeliveryError):
    """Raised when email delivery is disabled (RESEND_API_KEY not set)."""


def build_verification_url(token: str) -> str:
    query = urlencode({"token": token})

    return f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?{query}"


def build_password_reset_url(token: str) -> str:
    query = urlencode({"token": token})

    return f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?{query}"


def send_password_reset_email(
    recipient: str,
    recipient_name: str,
    reset_token: str,
) -> None:
    from app.services.email_templates import (
        password_reset_email_template,
    )

    reset_url = build_password_reset_url(reset_token)

    html_content = password_reset_email_template(
        recipient_name=recipient_name,
        reset_url=reset_url,
    )

    send_email(
        recipient=recipient,
        subject="Reset your FlexTech CareerOS password",
        html_content=html_content,
    )


def send_verification_email(
    recipient: str,
    recipient_name: str,
    verification_token: str,
) -> None:
    from app.services.email_templates import (
        verification_email_template,
    )

    verification_url = build_verification_url(verification_token)

    html_content = verification_email_template(
        recipient_name=recipient_name,
        verification_url=verification_url,
    )

    send_email(
        recipient=recipient,
        subject="Verify your FlexTech CareerOS account",
        html_content=html_content,
    )


def send_registration_notice_email(
    recipient: str,
    recipient_name: str,
    kind: str,
    attempted_admin_email: str | None = None,
) -> None:
    """Tell an address's owner that someone tried to register it again.
    Its only links are to the sign-in and forgot-password pages; the
    organisation notice has none. No token is included."""
    from app.services.email_templates import registration_notice_email_template

    base = settings.FRONTEND_URL.rstrip("/")
    html_content = registration_notice_email_template(
        recipient_name=recipient_name,
        kind=kind,
        sign_in_url=f"{base}/login",
        reset_url=f"{base}/forgot-password",
        attempted_admin_email=attempted_admin_email,
    )
    subject = (
        "Someone tried to register your organisation on FlexTech CareerOS"
        if kind == "organization"
        else "Someone tried to create a FlexTech CareerOS account with your email"
    )
    send_email(recipient=recipient, subject=subject, html_content=html_content)


def build_invitation_url(token: str) -> str:
    query = urlencode({"token": token})
    return f"{settings.FRONTEND_URL.rstrip('/')}/invitations/accept?{query}"


def send_invitation_email(
    recipient: str,
    organization_name: str,
    inviter_name: str,
    invitation_token: str,
    expires_at,
) -> None:
    from app.services.email_templates import invitation_email_template

    html_content = invitation_email_template(
        organization_name=organization_name,
        inviter_name=inviter_name,
        accept_url=build_invitation_url(invitation_token),
        expires_text=expires_at.strftime("%d %B %Y at %H:%M UTC"),
    )
    send_email(
        recipient=recipient,
        subject=f"You have been invited to join {organization_name} on FlexTech CareerOS",
        html_content=html_content,
    )


def send_registration_invitation_email(recipient: str, kind: str, token: str, expires_at) -> None:
    from app.services.email_templates import registration_invitation_email_template

    base = settings.FRONTEND_URL.rstrip("/")
    html_content = registration_invitation_email_template(
        kind=kind,
        register_url=f"{base}/register/{kind}?{urlencode({'invitation': token})}",
        expires_text=expires_at.strftime("%d %B %Y at %H:%M UTC"),
    )
    send_email(recipient=recipient, subject="Your invitation to FlexTech CareerOS", html_content=html_content)


def _write_to_sink(recipient: str, subject: str, html_content: str) -> None:
    import json
    import time
    import uuid
    from pathlib import Path

    directory = Path(settings.EMAIL_SINK_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    message = {"to": recipient, "subject": subject, "html": html_content, "sent_at": time.time()}
    name = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.json"
    (directory / name).write_text(json.dumps(message), encoding="utf-8")


def send_email(
    recipient: str,
    subject: str,
    html_content: str,
    idempotency_key: str | None = None,
) -> None:
    if is_demo_address(recipient):
        # Nobody can receive it: it would only bounce and use up the allowance.
        _logger.info("Email to a demo address not sent")
        return

    if settings.EMAIL_SINK_DIR:
        # Browser acceptance tests only (settings refuse it outside
        # APP_ENV=test): the suite reads links from these files.
        _write_to_sink(recipient, subject, html_content)
        return

    if not settings.RESEND_API_KEY:
        if settings.APP_ENV == "production":
            alerts.monitor.raise_alert("email_refused", detail="not_configured")
        raise EmailNotConfiguredError("Email delivery is not configured.")

    resend.api_key = settings.RESEND_API_KEY
    _ensure_http_client()
    # One key for every attempt: the provider sends the message at most
    # once, so a retry after a lost response cannot duplicate it.
    options = {"idempotency_key": idempotency_key or f"careeros-{uuid.uuid4()}"}
    params = {
        "from": settings.EMAIL_FROM,
        "to": [recipient],
        "subject": subject,
        "html": html_content,
    }
    deadline = time.monotonic() + settings.EMAIL_SEND_DEADLINE_SECONDS
    attempts = settings.EMAIL_SEND_ATTEMPTS

    for attempt in range(1, attempts + 1):
        try:
            resend.Emails.send(params, options)
            alerts.monitor.worked("email_refused")
            alerts.monitor.worked("email_failing")
            return
        except Exception as exc:
            delay = settings.EMAIL_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1))
            retry = (
                attempt < attempts
                and _is_transient(exc)
                and time.monotonic() + delay + settings.EMAIL_TIMEOUT_SECONDS <= deadline
            )
            if not retry:
                _report(exc)
                raise EmailDeliveryError("The email provider could not send the message.") from exc
            # Safe metadata only: never the exception message (it can
            # echo addresses or request details).
            _logger.warning(
                "Email delivery attempt failed; retrying",
                extra={"attempt": attempt, "error_type": type(exc).__name__, "provider_status_code": _status(exc)},
            )
            _sleep(delay)


# Permanent provider errors: retrying cannot help.
_PERMANENT = (
    resend.exceptions.ValidationError,
    resend.exceptions.InvalidApiKeyError,
    resend.exceptions.MissingApiKeyError,
    resend.exceptions.MissingRequiredFieldsError,
)
_logger = logging.getLogger(__name__)
_sleep = time.sleep
_http_client_timeout: int | None = None


def _status(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int) or (isinstance(code, str) and code.isdigit()):
        return int(code)
    return None


def _is_transient(exc: Exception) -> bool:
    """Short-term rate limits, provider 5xx errors and network failures."""
    if isinstance(exc, _PERMANENT):
        return False
    if isinstance(exc, resend.exceptions.RateLimitError):
        # Daily or monthly quota exhaustion is not cured by waiting seconds.
        return getattr(exc, "error_type", None) == "rate_limit_exceeded"
    status = _status(exc)
    if isinstance(exc, resend.exceptions.ResendError):
        return status is not None and status >= 500
    return True  # not a provider answer: a connection error or timeout


def _report(exc: Exception) -> None:
    """Refused for every recipient, or only this message this time?"""
    if isinstance(exc, (resend.exceptions.InvalidApiKeyError, resend.exceptions.MissingApiKeyError)):
        alerts.monitor.raise_alert("email_refused", detail="api_key")
    elif isinstance(exc, resend.exceptions.RateLimitError) and not _is_transient(exc):
        alerts.monitor.raise_alert("email_refused", detail="quota")
    else:
        alerts.monitor.failed("email_failing")


def _ensure_http_client() -> None:
    """Bound each attempt (the SDK default is 30 seconds)."""
    global _http_client_timeout
    if _http_client_timeout != settings.EMAIL_TIMEOUT_SECONDS:
        from resend.http_client_requests import RequestsClient

        resend.default_http_client = RequestsClient(timeout=settings.EMAIL_TIMEOUT_SECONDS)
        _http_client_timeout = settings.EMAIL_TIMEOUT_SECONDS


def log_email_delivery_failure(
    logger: logging.Logger,
    operation: str,
    exc: EmailDeliveryError,
    **context,
) -> str:
    """
    Log why an email could not be delivered and return the reason.

    Never logs a traceback or any exception message: the provider's
    error (kept as ``exc.__cause__``) can echo recipient addresses or
    request details. Only safe metadata is logged: the operation, a
    stable failure reason, the provider exception's class name and,
    when the provider supplies one, its HTTP status code. Callers pass
    identifiers such as ``user_id`` as context, never email addresses.

    Email not being configured is expected in local development, so it
    is a warning; a real provider failure is an error.
    """

    if isinstance(exc, EmailNotConfiguredError):
        reason = "email_not_configured"
    else:
        reason = "provider_error"

    cause = exc.__cause__

    fields = {
        "operation": operation,
        "failure_reason": reason,
        "error_type": type(cause if cause is not None else exc).__name__,
        **context,
    }

    status_code = getattr(cause, "code", None)

    if isinstance(status_code, int) or (isinstance(status_code, str) and status_code.isdigit()):
        fields["provider_status_code"] = int(status_code)

    level = logging.WARNING if reason == "email_not_configured" else logging.ERROR

    logger.log(level, "Email delivery failed", extra=fields)

    return reason
