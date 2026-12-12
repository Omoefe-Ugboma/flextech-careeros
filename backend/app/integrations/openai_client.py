"""
Lazily created OpenAI client.

The client is built the first time an AI feature needs it, not when
the application imports its modules. This lets the API start (and
serve every non-AI endpoint) without an OpenAI API key, and turns a
missing key into a clear ConfigurationError at the point of use.
"""

import contextvars
import logging
import random
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from typing import TypeVar

import httpx2
import openai
from openai import OpenAI
from pydantic import ValidationError

from app.core.cancellation import (
    ProcessingCancelledError,
    check_cancelled,
    current_cancel_event,
)
from app.core.config import ConfigurationError, settings


logger = logging.getLogger(__name__)

T = TypeVar("T")

MISSING_KEY_MESSAGE = (
    "AI features are not configured: OPENAI_API_KEY is not set."
)

# Retry wait policy (see call_with_deadline).
INITIAL_RETRY_DELAY_SECONDS = 0.5
MAX_RETRY_WAIT_SECONDS = 2.0
# Do not start a retry with less time than this left before the deadline.
MIN_ATTEMPT_SECONDS = 1.0
# How often background work waiting on an AI call checks for a stop
# request (see app.core.cancellation).
CANCEL_CHECK_SECONDS = 0.1

# Indirection so tests can control time without real waiting.
# perf_counter is monotonic and, unlike time.monotonic on Windows
# (~15.6 ms ticks), has sub-microsecond resolution.
_monotonic = time.perf_counter
_sleep = time.sleep


class AIDeadlineExceededError(TimeoutError):
    """The complete AI operation did not finish before its deadline."""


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

    # The SDK's own retries are disabled: call_with_deadline retries
    # instead, so every retry and wait fits inside one deadline. (The
    # SDK would otherwise honour a server Retry-After of up to 120 s.)
    return OpenAI(
        api_key=api_key,
        timeout=_operation_timeout(settings.OPENAI_TIMEOUT_SECONDS),
        max_retries=0,
    )


# ---------------------------------------------------------------------
# Time limits: per-operation timeouts and an overall deadline
# ---------------------------------------------------------------------
#
# Two different limits apply to every AI call:
#
# * Per-operation timeouts (httpx): connecting may take at most
#   OPENAI_CONNECT_TIMEOUT_SECONDS and each wait for data at most
#   OPENAI_TIMEOUT_SECONDS. These limit single network operations,
#   not the request as a whole: a server that keeps sending a little
#   data, retries and backoff waits can all add up to much more.
#
# * An overall deadline (OPENAI_DEADLINE_SECONDS): a wall-clock limit
#   for the complete operation, every attempt and wait included. The
#   caller never waits longer than this.


def _operation_timeout(seconds: float) -> httpx2.Timeout:
    return httpx2.Timeout(
        seconds,
        connect=min(settings.OPENAI_CONNECT_TIMEOUT_SECONDS, seconds),
    )


def _run_with_hard_limit(call: Callable[[], T], seconds: float) -> T:
    """
    Run a blocking call, but stop waiting for it after ``seconds``.

    A blocking socket read cannot be interrupted from another thread
    in Python, so the attempt runs in a short-lived helper thread and
    the caller waits for it with a timeout. If the limit is reached
    the caller raises AIDeadlineExceededError immediately; the helper
    thread is abandoned and ends on its own when its per-operation
    timeouts fire. Its result is discarded and it writes nothing (all
    database writes happen in the caller, after a successful return).

    Background work (crash recovery) runs with a cancellation event; it
    then waits in short slices and raises ProcessingCancelledError as
    soon as a stop is requested, abandoning the helper the same way.
    Request handling sets no event and simply waits.
    """

    outcome: dict = {}
    context = contextvars.copy_context()  # keeps the request ID in logs

    def target() -> None:
        try:
            outcome["result"] = context.run(call)
        except BaseException as exc:  # handed back to the caller
            outcome["error"] = exc

    worker = threading.Thread(target=target, name="openai-call", daemon=True)
    worker.start()

    cancel_event = current_cancel_event()

    if cancel_event is None:
        worker.join(seconds)
    else:
        # Real time, not _monotonic: this measures the join itself.
        end = time.perf_counter() + seconds

        while worker.is_alive():
            left = end - time.perf_counter()

            if left <= 0:
                break

            worker.join(min(CANCEL_CHECK_SECONDS, left))
            check_cancelled()

    if worker.is_alive():
        raise AIDeadlineExceededError(
            "The AI operation did not finish before its deadline."
        )

    if "error" in outcome:
        raise outcome["error"]

    return outcome["result"]


def _is_retryable(exc: BaseException) -> bool:
    # APITimeoutError is a subclass of APIConnectionError.
    if isinstance(exc, openai.APIConnectionError):
        return True

    if isinstance(exc, openai.APIStatusError):
        return exc.status_code in (408, 429) or exc.status_code >= 500

    return False


def _retry_after_seconds(exc: BaseException) -> float | None:
    """The provider's requested wait, if it sent one we can read."""

    response = getattr(exc, "response", None)

    if response is None:
        return None

    headers = response.headers

    for header, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        value = headers.get(header)

        if value is None:
            continue

        try:
            return float(value) * scale
        except ValueError:
            return None  # an HTTP date; fall back to our own backoff

    return None


def call_with_deadline(
    call: Callable[[httpx2.Timeout], T],
    *,
    operation: str,
) -> T:
    """
    Run one AI operation within an overall deadline.

    ``call`` performs a single attempt and receives the timeout to use
    for it. Policy:

    * At most 1 + OPENAI_MAX_RETRIES attempts.
    * Each attempt's per-operation timeouts are clamped to the time
      left, and the caller stops waiting at the deadline in any case.
    * Only timeouts, connection errors, 408, 429 and 5xx are retried.
    * The wait before a retry is the provider's Retry-After if it is at
      most MAX_RETRY_WAIT_SECONDS, otherwise our own ~0.5 s backoff.
      A longer Retry-After is not waited for: the original error is
      raised at once (reported as provider_rate_limited).
    * A retry is only started if at least MIN_ATTEMPT_SECONDS would be
      left after the wait; otherwise the original error is raised.
    * If the deadline passes during an attempt, AIDeadlineExceededError
      is raised (reported as deadline_exceeded).
    """

    deadline_seconds = settings.OPENAI_DEADLINE_SECONDS
    deadline = _monotonic() + deadline_seconds
    attempt = 0

    while True:
        check_cancelled()
        attempt += 1
        remaining = deadline - _monotonic()

        if remaining <= 0:
            raise AIDeadlineExceededError(
                "The AI operation did not finish before its deadline."
            )

        timeout = _operation_timeout(
            min(settings.OPENAI_TIMEOUT_SECONDS, remaining)
        )

        try:
            return _run_with_hard_limit(lambda: call(timeout), remaining)

        except (AIDeadlineExceededError, ProcessingCancelledError):
            raise

        except Exception as exc:
            if attempt > settings.OPENAI_MAX_RETRIES or not _is_retryable(exc):
                raise

            retry_after = _retry_after_seconds(exc)

            if retry_after is not None and retry_after > MAX_RETRY_WAIT_SECONDS:
                # Waiting would blow the time budget: fail fast.
                raise

            if retry_after is not None:
                wait = max(retry_after, 0.0)
            else:
                wait = INITIAL_RETRY_DELAY_SECONDS * (1 - 0.25 * random.random())

            remaining = deadline - _monotonic()

            if remaining - wait < MIN_ATTEMPT_SECONDS:
                raise

            logger.info(
                "Retrying AI request",
                extra={
                    "operation": operation,
                    "attempt": attempt + 1,
                    "failure_reason": classify_ai_failure(exc),
                    "error_type": type(exc).__name__,
                    "wait_seconds": round(wait, 3),
                },
            )

            cancel_event = current_cancel_event()

            if cancel_event is None:
                _sleep(wait)
            elif cancel_event.wait(wait):
                check_cancelled()


# ---------------------------------------------------------------------
# Failure classification and logging
# ---------------------------------------------------------------------

# Reasons that describe the environment or the provider, not a bug in
# this code. They are logged as warnings without a traceback.
EXPECTED_FAILURE_REASONS = {
    "ai_not_configured",
    "deadline_exceeded",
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
    if isinstance(exc, AIDeadlineExceededError):
        return "deadline_exceeded"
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

    if reason == "deadline_exceeded":
        fields["deadline_seconds"] = settings.OPENAI_DEADLINE_SECONDS

    if reason in EXPECTED_FAILURE_REASONS:
        logger.warning("AI extraction failed", extra=fields)
    else:
        logger.error("AI extraction failed", exc_info=exc, extra=fields)

    return reason
