import logging
from urllib.parse import urlencode
import resend
from app.core.config import settings

class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered."""

class EmailNotConfiguredError(EmailDeliveryError):
    """Raised when email delivery is disabled (RESEND_API_KEY not set)."""

def build_verification_url(token: str) -> str:
    query = urlencode({"token": token})

    return (
        f"{settings.FRONTEND_URL.rstrip('/')}"
        f"/verify-email?{query}"
    )

def build_password_reset_url(token: str) -> str:
    query = urlencode({"token": token})

    return (
        f"{settings.FRONTEND_URL.rstrip('/')}"
        f"/reset-password?{query}"
    )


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

    verification_url = build_verification_url(
        verification_token
    )

    html_content = verification_email_template(
        recipient_name=recipient_name,
        verification_url=verification_url,
    )

    send_email(
        recipient=recipient,
        subject="Verify your FlexTech CareerOS account",
        html_content=html_content,
    )

def send_email(
    recipient: str,
    subject: str,
    html_content: str,
) -> None:
    if not settings.RESEND_API_KEY:
        raise EmailNotConfiguredError(
            "Email delivery is not configured."
        )

    try:
        resend.api_key = settings.RESEND_API_KEY

        resend.Emails.send(
            {
                "from": settings.EMAIL_FROM,
                "to": [recipient],
                "subject": subject,
                "html": html_content,
            }
        )

    except Exception as exc:
        raise EmailDeliveryError(
            "The email provider could not send the message."
        ) from exc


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

    if isinstance(status_code, int) or (
        isinstance(status_code, str) and status_code.isdigit()
    ):
        fields["provider_status_code"] = int(status_code)

    level = (
        logging.WARNING
        if reason == "email_not_configured"
        else logging.ERROR
    )

    logger.log(level, "Email delivery failed", extra=fields)

    return reason
