"""
Lazily created OpenAI client.

The client is built the first time an AI feature needs it, not when
the application imports its modules. This lets the API start (and
serve every non-AI endpoint) without an OpenAI API key, and turns a
missing key into a clear ConfigurationError at the point of use.
"""

import contextvars
import json
import logging
import random
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, TypeVar

import httpx2
import openai
from openai import OpenAI
from openai.lib._parsing._responses import type_to_text_format_param
from pydantic import ValidationError

from app.core import alerts
from app.core.cancellation import (
    ProcessingCancelledError,
    check_cancelled,
    current_cancel_event,
)
from app.core.config import AIConfigurationError, ConfigurationError, settings
from app.integrations import ai_budget


logger = logging.getLogger(__name__)

T = TypeVar("T")

MISSING_KEY_MESSAGE = "AI features are not configured: OPENAI_API_KEY is not set."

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
    """
    The complete AI operation did not finish before its deadline.

    If the caller gave up while an attempt was still running,
    ``attempt_finished`` is that attempt's event: it is set once the
    attempt's helper thread has actually returned (with a result or an
    error, both discarded). Until then the provider request may still
    be in progress: it was abandoned, not cancelled.
    """

    def __init__(
        self,
        message: str = "The AI operation did not finish before its deadline.",
        *,
        attempt_finished: threading.Event | None = None,
    ) -> None:
        super().__init__(message)
        self.attempt_finished = attempt_finished

    @property
    def still_running(self) -> bool:
        """Whether the abandoned attempt has not returned yet."""

        return self.attempt_finished is not None and not self.attempt_finished.is_set()


class InvalidAIResponseError(ValueError):
    """
    The AI provider answered, but not with usable structured output.

    Subclasses ValueError so existing callers that catch ValueError
    keep working.
    """


class AIOutputTruncatedError(InvalidAIResponseError):
    """
    Phase 4.1: the provider stopped because the output-token limit
    (max_output_tokens) was reached. An invalid response like any other,
    except that an application generation gives its allowance back.

    ``response`` is kept only so the attempt log can record the
    provider's usage; it is never logged or shown itself.
    """

    def __init__(self, message: str, *, response: Any = None) -> None:
        super().__init__(message)
        self.response = response


def is_output_truncated(exc: BaseException) -> bool:
    """True only for output cut off at the output-token limit."""

    return isinstance(exc, (AIOutputTruncatedError, openai.LengthFinishReasonError))


class AIBusyError(RuntimeError):
    """No provider slot became free in time (Phase 4.1): no request was sent."""

    def __init__(self) -> None:
        super().__init__("The AI service is busy. Try again shortly.")


class AIInputTooLargeError(ValueError):
    """The input exceeds a configured limit (Phase 4.1): no request was sent.

    ``limit`` is the name of the setting that refused it, never a value.
    """

    def __init__(self, limit: str) -> None:
        super().__init__(f"The input is too long to process ({limit}).")
        self.limit = limit


# ---------------------------------------------------------------------
# Concurrency limit (Phase 4.1)
# ---------------------------------------------------------------------
#
# At most OPENAI_MAX_CONCURRENT_CALLS provider requests are in flight in
# this process. A slot is taken before an attempt's helper thread
# starts and released by that thread when the request has really ended
# (returned or raised). A caller that stops waiting at its deadline
# does NOT release it, so an abandoned request keeps its slot until it
# ends and the number of real outstanding requests never exceeds the
# limit.

_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _call_slots() -> threading.BoundedSemaphore:
    global _slots

    with _slots_lock:
        size = settings.OPENAI_MAX_CONCURRENT_CALLS

        if _slots is None or _slots[0] != size:
            _slots = (size, threading.BoundedSemaphore(size))

        return _slots[1]


def reset_call_slots() -> None:
    """Start with a fresh set of slots (tests). Requests still holding a
    slot of the previous set release that set, not the new one."""

    global _slots

    with _slots_lock:
        _slots = None


# A slot reserved by reserved_call_slot() for this context's next
# attempt: [semaphore] until an attempt takes it, then [None].
_reserved_slot: contextvars.ContextVar[list | None] = contextvars.ContextVar("openai_reserved_slot", default=None)


@contextmanager
def reserved_call_slot() -> Iterator[None]:
    """Take a concurrency slot now, for the next AI attempt made in this
    context (Phase 4.1).

    Lets a caller refuse with "busy" BEFORE it commits to anything (for
    example before a generation is counted). Raises AIBusyError if no
    slot is free within OPENAI_SLOT_WAIT_SECONDS. The first attempt in
    the block uses the slot and its helper thread releases it when the
    request ends; if no attempt is made, the slot is released on exit.
    """

    slot = _call_slots()

    if not _acquire_slot(slot, settings.OPENAI_SLOT_WAIT_SECONDS):
        raise AIBusyError()

    holder = [slot]
    token = _reserved_slot.set(holder)

    try:
        yield
    finally:
        _reserved_slot.reset(token)

        if holder[0] is not None:
            holder[0].release()


def _acquire_slot(slot: threading.BoundedSemaphore, seconds: float) -> bool:
    cancel_event = current_cancel_event()

    if cancel_event is None:
        return slot.acquire(timeout=max(seconds, 0.0))

    end = time.perf_counter() + seconds

    while True:
        check_cancelled()
        left = end - time.perf_counter()

        if slot.acquire(timeout=max(min(CANCEL_CHECK_SECONDS, left), 0.0)):
            return True

        if left <= 0:
            return False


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
        raise AIConfigurationError(MISSING_KEY_MESSAGE)

    if settings.AI_PROVIDER == "fake":
        # Browser acceptance tests only (settings refuse it outside
        # APP_ENV=test). Deterministic, offline, never billed.
        from app.integrations.fake_ai import FakeOpenAI

        return FakeOpenAI()  # type: ignore[return-value]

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


def _run_with_hard_limit(
    call: Callable[[], T],
    seconds: float,
    slot: threading.BoundedSemaphore | None = None,
) -> T:
    """
    Run a blocking call, but stop waiting for it after ``seconds``.

    A blocking socket read cannot be interrupted from another thread
    in Python, so the attempt runs in a short-lived helper thread and
    the caller waits for it with a timeout. If the limit is reached
    the caller raises AIDeadlineExceededError immediately. The helper
    thread is abandoned, NOT cancelled: its provider request may go on
    and it ends only when the HTTP client returns or raises. The
    per-operation timeouts do not bound that: the read timeout applies
    to each socket read, so a response that keeps arriving a little at
    a time can last much longer. The error carries the attempt's
    ``attempt_finished`` event so a caller that must not overlap
    provider requests can wait for the real end. The helper's result
    is discarded and it writes nothing (all database writes happen in
    the caller or its waiter).

    Background work (crash recovery) runs with a cancellation event; it
    then waits in short slices and raises ProcessingCancelledError as
    soon as a stop is requested, abandoning the helper the same way.
    Request handling sets no event and simply waits.

    ``slot``, if given, is a concurrency slot the caller has acquired;
    the helper thread releases it when the call has really ended, so a
    caller that stops waiting never frees it early (Phase 4.1).
    """

    outcome: dict = {}
    finished = threading.Event()
    context = contextvars.copy_context()  # keeps the request ID in logs

    def target() -> None:
        try:
            outcome["result"] = context.run(call)
        except BaseException as exc:  # handed back to the caller
            outcome["error"] = exc
        finally:
            if slot is not None:
                slot.release()
            finished.set()

    worker = threading.Thread(target=target, name="openai-call", daemon=True)

    try:
        worker.start()
    except BaseException:
        if slot is not None:
            slot.release()
        raise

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

    if not finished.is_set():
        raise AIDeadlineExceededError(attempt_finished=finished)

    if "error" in outcome:
        raise outcome["error"]

    return outcome["result"]


def _is_quota_exhausted(exc: BaseException) -> bool:
    """A 429 that reports exhausted quota or billing, not a rate limit:
    retrying cannot succeed and may be billed (Phase 4.1)."""

    if not isinstance(exc, openai.APIStatusError) or exc.status_code != 429:
        return False

    code = getattr(exc, "code", None)

    # e.g. insufficient_quota, project_spend_limit_exceeded,
    # credit_balance_exhausted.
    return isinstance(code, str) and any(
        word in code.lower() for word in ("quota", "billing", "spend_limit", "credit_balance")
    )


def _never_processed(exc: BaseException) -> bool:
    """The provider clearly did no work: the connection was never made,
    or the request was refused at the door. Anything else may be billed."""

    if isinstance(exc, openai.APIConnectionError):
        return isinstance(exc.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout))

    return isinstance(exc, openai.APIStatusError) and exc.status_code in (401, 403, 429)


def _is_retryable(exc: BaseException) -> bool:
    if _is_quota_exhausted(exc):
        return False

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
    max_retries: int | None = None,
    model: str | None = None,
    max_input_tokens: int | None = None,
    max_output_tokens: int | None = None,
) -> T:
    """
    Run one AI operation within an overall deadline.

    ``call`` performs a single attempt and receives the timeout to use
    for it. Policy:

    * At most 1 + ``max_retries`` attempts (default OPENAI_MAX_RETRIES).
      Candidate-requested generation passes its own, lower limit
      (OPENAI_GENERATION_MAX_RETRIES), because every attempt may be
      billed.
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
    * Phase 4.1: each attempt first takes a concurrency slot, waiting at
      most OPENAI_SLOT_WAIT_SECONDS (and never past the deadline);
      without one it raises AIBusyError before any request. Quota and
      billing 429s are never retried. Every attempt logs one
      allowlisted line (log_ai_attempt).
    * Phase 5: each attempt then reserves the most it can cost
      (ai_budget.py; ``max_input_tokens`` and ``max_output_tokens`` are
      upper bounds) or raises AIBudgetReachedError before any request.
      The reported usage replaces the reservation afterwards; an attempt
      with an unknown outcome keeps it.
    """

    if max_retries is None:
        max_retries = settings.OPENAI_MAX_RETRIES

    deadline_seconds = settings.OPENAI_DEADLINE_SECONDS
    deadline = _monotonic() + deadline_seconds
    attempt = 0

    while True:
        check_cancelled()
        attempt += 1
        remaining = deadline - _monotonic()

        if remaining <= 0:
            raise AIDeadlineExceededError("The AI operation did not finish before its deadline.")

        reserved = _reserved_slot.get()
        wait_started = _monotonic()

        if reserved is not None and reserved[0] is not None:
            # Taken in advance by reserved_call_slot(): this attempt owns it.
            slot, reserved[0] = reserved[0], None

        elif not _acquire_slot(
            slot := _call_slots(),
            min(settings.OPENAI_SLOT_WAIT_SECONDS, remaining),
        ):
            busy = AIBusyError()
            log_ai_attempt(
                operation,
                model,
                attempt,
                None,
                exc=busy,
                slot_wait_ms=_elapsed_ms(wait_started),
            )
            raise busy

        slot_wait_ms = _elapsed_ms(wait_started)

        try:
            spend = ai_budget.reserve(operation, model, max_input_tokens, max_output_tokens)
        except BaseException as exc:
            slot.release()
            log_ai_attempt(operation, model, attempt, None, exc=exc, slot_wait_ms=slot_wait_ms)
            raise

        remaining = deadline - _monotonic()

        if remaining <= 0:
            slot.release()
            ai_budget.settle(spend, model, 0, 0)  # nothing was sent
            raise AIDeadlineExceededError("The AI operation did not finish before its deadline.")

        timeout = _operation_timeout(min(settings.OPENAI_TIMEOUT_SECONDS, remaining))
        started = _monotonic()

        try:
            result = _run_with_hard_limit(lambda: call(timeout), remaining, slot)  # noqa: B023 (runs in this iteration)

        except (AIDeadlineExceededError, ProcessingCancelledError) as exc:
            log_ai_attempt(
                operation,
                model,
                attempt,
                started,
                exc=exc,
                slot_wait_ms=slot_wait_ms,
            )
            raise

        except Exception as exc:
            log_ai_attempt(
                operation,
                model,
                attempt,
                started,
                exc=exc,
                slot_wait_ms=slot_wait_ms,
            )
            ai_budget.settle(spend, model, *((0, 0) if _never_processed(exc) else reported_usage(None, exc)))

            if attempt > max_retries or not _is_retryable(exc):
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

        else:
            log_ai_attempt(
                operation,
                model,
                attempt,
                started,
                response=result,
                slot_wait_ms=slot_wait_ms,
            )
            ai_budget.settle(spend, model, *reported_usage(result))
            return result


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
    "provider_quota_exhausted",
    "provider_auth_failed",
    "ai_busy",
    "ai_budget_reached",
    "input_too_large",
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
    if isinstance(exc, AIBusyError):
        return "ai_busy"
    if isinstance(exc, ai_budget.AIBudgetReachedError):
        return "ai_budget_reached"
    if isinstance(exc, AIInputTooLargeError):
        return "input_too_large"
    if _is_quota_exhausted(exc):
        return "provider_quota_exhausted"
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
        fields["provider_request_id"] = _safe_str(getattr(exc, "request_id", None))
        fields["provider_error_code"] = _safe_str(getattr(exc, "code", None))

    if isinstance(exc, ValidationError):
        fields["validation_error_count"] = exc.error_count()
        fields["validation_error_fields"] = [".".join(map(str, error["loc"])) for error in exc.errors()]

    if isinstance(exc, AIInputTooLargeError):
        fields["limit"] = exc.limit

    if reason == "ai_not_configured":
        # Safe: names the missing setting, never a value.
        fields["error"] = str(exc)
        _report_attempt(reason)  # refused before any attempt was made

    if reason == "deadline_exceeded":
        fields["deadline_seconds"] = settings.OPENAI_DEADLINE_SECONDS

    if reason in EXPECTED_FAILURE_REASONS:
        logger.warning("AI extraction failed", extra=fields)
    else:
        # Phase 4.1: frames only (file, line, function), never the
        # message or a full traceback, which could quote content.
        fields["traceback_frames"] = traceback_frames(exc)
        logger.error("AI extraction failed", extra=fields)

    return reason


# ---------------------------------------------------------------------
# Per-attempt usage logging and the shared call helper (Phase 4.1)
# ---------------------------------------------------------------------

# The only fields an attempt log line may carry. Never: str(exc),
# repr(exc), provider messages or bodies, the response, the request
# input, the prompt, the schema, headers or the key.
ATTEMPT_LOG_FIELDS = frozenset(
    {
        "operation",
        "model",
        "attempt",
        "outcome",
        "duration_ms",
        # Usage counts: named without "token", which the log formatter
        # redacts as a possible secret.
        "usage_input",
        "usage_output",
        "usage_cached_input",
        "usage_reasoning",
        "response_id",
        "provider_request_id",
        "provider_status_code",
        "provider_error_code",
        "error_type",
        "validation_error_fields",
        "slot_wait_ms",
        "limit",
    }
)


def _safe_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _safe_str(value: Any, limit: int = 128) -> str | None:
    return value[:limit] if isinstance(value, str) else None


def _elapsed_ms(started: float | None) -> int | None:
    if started is None:
        return None

    return round((_monotonic() - started) * 1000)


def traceback_frames(exc: BaseException) -> list[str]:
    """``file:line:function`` for each frame; no message, no locals."""

    return [
        f"{frame.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{frame.lineno}:{frame.name}"
        for frame in traceback.extract_tb(exc.__traceback__)
    ]


def _first_attr(obj: Any, *names: str) -> Any:
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return None


def _billed_response(response: Any, exc: BaseException | None) -> Any:
    """The response whose usage applies. A truncated one is billed too:
    it is kept on AIOutputTruncatedError, or is the completion carried
    by the SDK's LengthFinishReasonError."""

    if response is None and exc is not None and is_output_truncated(exc):
        return getattr(exc, "response", None) or getattr(exc, "completion", None)
    return response


def reported_usage(response: Any, exc: BaseException | None = None) -> tuple[int | None, int | None]:
    """Input and output tokens the provider reported, None if it did not.
    Embeddings report no output: that is 0, not unknown."""

    usage = getattr(_billed_response(response, exc), "usage", None)
    used_input = _safe_int(_first_attr(usage, "input_tokens", "prompt_tokens"))
    used_output = _safe_int(_first_attr(usage, "output_tokens", "completion_tokens"))
    if used_output is None and used_input is not None and used_input == _safe_int(getattr(usage, "total_tokens", None)):
        used_output = 0
    return used_input, used_output


def log_ai_attempt(
    operation: str,
    model: str | None,
    attempt: int,
    started: float | None,
    *,
    response: Any = None,
    exc: BaseException | None = None,
    slot_wait_ms: int | None = None,
) -> None:
    """One allowlisted line per provider attempt, success or failure."""

    fields: dict[str, Any] = {
        "operation": operation,
        "model": model,
        "attempt": attempt,
        "outcome": "success" if exc is None else classify_ai_failure(exc),
        "duration_ms": _elapsed_ms(started),
        "slot_wait_ms": slot_wait_ms,
    }

    # Only the allowlisted numbers and ids below are read from it.
    response = _billed_response(response, exc)

    if response is not None:
        usage = getattr(response, "usage", None)
        # Responses API names first; Chat Completions names (on a
        # LengthFinishReasonError's completion) as the fallback.
        input_details = _first_attr(usage, "input_tokens_details", "prompt_tokens_details")
        output_details = _first_attr(usage, "output_tokens_details", "completion_tokens_details")
        fields.update(
            usage_input=_safe_int(_first_attr(usage, "input_tokens", "prompt_tokens")),
            usage_output=_safe_int(_first_attr(usage, "output_tokens", "completion_tokens")),
            usage_cached_input=_safe_int(getattr(input_details, "cached_tokens", None)),
            usage_reasoning=_safe_int(getattr(output_details, "reasoning_tokens", None)),
            response_id=_safe_str(getattr(response, "id", None)),
            provider_request_id=_safe_str(getattr(response, "_request_id", None)),
        )

    if exc is not None:
        fields["error_type"] = type(exc).__name__

        if isinstance(exc, openai.APIStatusError):
            fields["provider_status_code"] = _safe_int(exc.status_code)
            fields["provider_request_id"] = _safe_str(getattr(exc, "request_id", None))
            fields["provider_error_code"] = _safe_str(getattr(exc, "code", None))

        if isinstance(exc, ValidationError):
            fields["validation_error_fields"] = [".".join(map(str, error["loc"])) for error in exc.errors()]

        if isinstance(exc, AIInputTooLargeError):
            fields["limit"] = exc.limit

    logger.info("AI request", extra=fields)
    _report_attempt(fields["outcome"])


# Every request will be refused until someone acts.
_REFUSED = {"provider_auth_failed", "provider_quota_exhausted", "ai_not_configured"}
# Normal limits of ours (the spending limit has its own alert).
_NOT_A_FAILURE = {"ai_busy", "ai_budget_reached", "input_too_large"}


def _report_attempt(outcome: str) -> None:
    if outcome == "success":
        alerts.monitor.worked("ai_refused")
        alerts.monitor.worked("ai_failing")
    elif outcome in _REFUSED:
        alerts.monitor.raise_alert("ai_refused", detail=outcome)
    elif outcome not in _NOT_A_FAILURE:
        alerts.monitor.failed("ai_failing", detail=outcome)


def request_body(
    model: str,
    messages: Any,
    text_format: type,
    max_output_tokens: int,
    operation: str,
) -> dict[str, Any]:
    """The Responses API request body as parse_structured sends it,
    including the strict structured-output format the SDK derives from
    ``text_format`` (its own conversion, so name and schema match)."""

    return {
        "model": model,
        "input": messages,
        "text": {"format": type_to_text_format_param(text_format)},
        "store": False,
        "max_output_tokens": max_output_tokens,
        "metadata": {"operation": operation},
    }


def request_size_bytes(body: dict[str, Any]) -> int:
    """UTF-8 length of the complete serialised request: an upper bound
    on its input tokens, because a token always covers at least one
    byte. ``json.dumps`` defaults (spaces after separators) make it at
    least as long as the SDK's own serialisation."""

    return len(json.dumps(body, ensure_ascii=False).encode("utf-8"))


def parse_structured(
    client: Any,
    *,
    operation: str,
    model: str,
    messages: list[dict[str, str]],
    text_format: type,
    max_output_tokens: int,
    empty_message: str,
    max_retries: int | None = None,
    input_limits: tuple[tuple[int, int, str], ...] = (),
) -> Any:
    """
    The one way this application calls the model (Phase 4.1).

    * Refuses before any request: each ``(size, limit, setting)`` in
      ``input_limits`` with size > limit, and a request whose byte size
      exceeds OPENAI_MAX_INPUT_TOKENS (AIInputTooLargeError).
    * Sends ``store=False``, ``max_output_tokens`` and only the
      operation name as metadata; never a user identifier.
    * A response that is incomplete or has no parsed output is an
      InvalidAIResponseError inside the attempt, so nothing partial is
      ever returned (and it is not retried).
    """

    body = request_body(model, messages, text_format, max_output_tokens, operation)
    limits = input_limits + ((request_size_bytes(body), settings.OPENAI_MAX_INPUT_TOKENS, "OPENAI_MAX_INPUT_TOKENS"),)

    for size, limit, setting in limits:
        if size > limit:
            refused = AIInputTooLargeError(setting)
            log_ai_attempt(operation, model, 0, None, exc=refused)
            raise refused

    def attempt(timeout):
        response = client.responses.parse(
            model=model,
            input=messages,
            text_format=text_format,
            timeout=timeout,
            store=False,
            max_output_tokens=max_output_tokens,
            metadata={"operation": operation},
        )

        if (
            getattr(response, "status", None) == "incomplete"
            and getattr(getattr(response, "incomplete_details", None), "reason", None) == "max_output_tokens"
        ):
            raise AIOutputTruncatedError(empty_message, response=response)

        if getattr(response, "status", None) == "incomplete" or getattr(response, "output_parsed", None) is None:
            raise InvalidAIResponseError(empty_message)

        return response

    response = call_with_deadline(
        attempt,
        operation=operation,
        max_retries=max_retries,
        model=model,
        max_input_tokens=request_size_bytes(body),
        max_output_tokens=max_output_tokens,
    )

    return response.output_parsed
