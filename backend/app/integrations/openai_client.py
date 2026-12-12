"""
Lazily created OpenAI client.

The client is built the first time an AI feature needs it, not when
the application imports its modules. This lets the API start (and
serve every non-AI endpoint) without an OpenAI API key, and turns a
missing key into a clear ConfigurationError at the point of use.
"""

import logging
from functools import lru_cache

import openai
from openai import OpenAI
from pydantic import ValidationError

from app.core.config import ConfigurationError, settings


MISSING_KEY_MESSAGE = (
    "AI features are not configured: OPENAI_API_KEY is not set."
)


class InvalidAIResponseError(ValueError):
    """
    The AI provider answered, but not with usable structured output.

    Subclasses ValueError so existing callers that catch ValueError
    keep working.
    """


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    """
    Return the shared OpenAI client, creating it on first use.

    The client is cached so its HTTP connection pool is reused.
    A failed attempt (missing key) is not cached, so setting the key
    later and calling again works.
    """

    api_key = settings.OPENAI_API_KEY

    if not api_key:
        raise ConfigurationError(MISSING_KEY_MESSAGE)

    return OpenAI(api_key=api_key)


# ---------------------------------------------------------------------
# Failure classification and logging
# ---------------------------------------------------------------------

# Reasons that describe the environment or the provider, not a bug in
# this code. They are logged as warnings without a traceback.
EXPECTED_FAILURE_REASONS = {
    "ai_not_configured",
    "provider_timeout",
    "provider_unreachable",
    "provider_rate_limited",
    "provider_auth_failed",
    "provider_error",
    "invalid_ai_response",
}


def classify_ai_failure(exc: BaseException) -> str:
    """Map an exception from an AI call to a stable failure reason."""

    # Order matters: more specific OpenAI errors subclass general ones.
    if isinstance(exc, ConfigurationError):
        return "ai_not_configured"
    if isinstance(exc, openai.APITimeoutError):
        return "provider_timeout"
    if isinstance(exc, openai.APIConnectionError):
        return "provider_unreachable"
    if isinstance(exc, openai.RateLimitError):
        return "provider_rate_limited"
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "provider_auth_failed"
    if isinstance(
        exc,
        (
            InvalidAIResponseError,
            ValidationError,
            openai.LengthFinishReasonError,
            openai.ContentFilterFinishReasonError,
        ),
    ):
        return "invalid_ai_response"
    if isinstance(exc, openai.OpenAIError):
        return "provider_error"

    return "unexpected_error"


def log_ai_failure(
    logger: logging.Logger,
    operation: str,
    exc: BaseException,
    **context,
) -> str:
    """
    Log why an AI operation failed and return the failure reason.

    Deliberately never logs ``str(exc)`` for provider or validation
    errors: provider messages and pydantic errors can echo the text
    that was sent or returned, which here is CV or job content.
    Instead it logs the exception type plus safe metadata (HTTP status,
    provider request ID, which fields failed validation).
    Unexpected errors get a full traceback, server-side only.
    """

    reason = classify_ai_failure(exc)

    fields = {
        "operation": operation,
        "failure_reason": reason,
        "error_type": type(exc).__name__,
        **context,
    }

    if isinstance(exc, openai.APIStatusError):
        fields["provider_status_code"] = exc.status_code
        fields["provider_request_id"] = getattr(exc, "request_id", None)

    if isinstance(exc, ValidationError):
        fields["validation_error_count"] = exc.error_count()
        fields["validation_error_fields"] = [
            ".".join(map(str, error["loc"])) for error in exc.errors()
        ]

    if reason == "ai_not_configured":
        # Safe: names the missing setting, never a value.
        fields["error"] = str(exc)

    if reason in EXPECTED_FAILURE_REASONS:
        logger.warning("AI extraction failed", extra=fields)
    else:
        logger.error("AI extraction failed", exc_info=exc, extra=fields)

    return reason
