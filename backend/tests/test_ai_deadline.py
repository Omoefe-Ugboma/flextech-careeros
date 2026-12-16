"""
Per-operation timeouts, the single bounded retry and the overall
deadline for AI calls (app.integrations.openai_client).

Most tests control time with a fake clock so they run instantly; the
"slow response" tests use real time with a deadline of a fraction of a
second to prove the caller really stops waiting.
"""

import time

import httpx2
import openai
import pytest

from app.core import request_context
from app.core.config import settings
from app.integrations import openai_client
from app.integrations.openai_client import (
    AIDeadlineExceededError,
    call_with_deadline,
    classify_ai_failure,
    get_openai_client,
)


def provider_request():
    return httpx2.Request("POST", "https://api.openai.com/v1/responses")


def status_error(cls, status_code, headers=None):
    response = httpx2.Response(
        status_code, request=provider_request(), headers=headers or {}
    )
    return cls("provider error", response=response, body=None)


def timeout_error():
    return openai.APITimeoutError(request=provider_request())


class FakeClock:
    """Replaces the monotonic clock and sleep used by the retry loop."""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(openai_client, "_monotonic", fake.monotonic)
    monkeypatch.setattr(openai_client, "_sleep", fake.sleep)
    return fake


class ScriptedCall:
    """An attempt function that plays back a script of outcomes."""

    def __init__(self, *outcomes, clock=None, seconds_per_attempt=0.0):
        self.outcomes = list(outcomes)
        self.timeouts = []
        self.clock = clock
        self.seconds_per_attempt = seconds_per_attempt

    @property
    def attempts(self):
        return len(self.timeouts)

    def __call__(self, timeout):
        self.timeouts.append(timeout)

        if self.clock is not None:
            self.clock.now += self.seconds_per_attempt

        outcome = self.outcomes.pop(0)

        if isinstance(outcome, BaseException):
            raise outcome

        return outcome


# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------

def test_default_limits():
    assert settings.OPENAI_TIMEOUT_SECONDS == 60.0
    assert settings.OPENAI_CONNECT_TIMEOUT_SECONDS == 5.0
    assert settings.OPENAI_MAX_RETRIES == 1
    # 2 attempts x (5 s connect + 60 s) + at most 2 s waiting.
    assert settings.OPENAI_DEADLINE_SECONDS == 132.0


def test_client_has_operation_timeouts_and_no_sdk_retries(monkeypatch):
    get_openai_client.cache_clear()
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test-not-real")

    try:
        client = get_openai_client()

        assert client.max_retries == 0
        assert client.timeout.connect == 5.0
        assert client.timeout.read == 60.0
    finally:
        get_openai_client.cache_clear()


# ---------------------------------------------------------------------
# Success, retry and no-retry
# ---------------------------------------------------------------------

def test_success_needs_one_attempt(clock):
    call = ScriptedCall("ok")

    assert call_with_deadline(call, operation="test") == "ok"
    assert call.attempts == 1
    assert call.timeouts[0].read == 60.0
    assert call.timeouts[0].connect == 5.0
    assert clock.sleeps == []


def test_timeout_is_retried_once_then_succeeds(clock, log_capture):
    call = ScriptedCall(timeout_error(), "ok")

    assert call_with_deadline(call, operation="test") == "ok"

    assert call.attempts == 2
    assert len(clock.sleeps) == 1
    assert 0.375 <= clock.sleeps[0] <= 0.5

    [record] = log_capture.find("Retrying AI request")
    assert record["attempt"] == 2
    assert record["failure_reason"] == "provider_timeout"


def test_at_most_one_retry(clock):
    call = ScriptedCall(timeout_error(), timeout_error(), "never reached")

    with pytest.raises(openai.APITimeoutError):
        call_with_deadline(call, operation="test")

    assert call.attempts == 2


@pytest.mark.parametrize(
    "error",
    [
        status_error(openai.BadRequestError, 400),
        status_error(openai.AuthenticationError, 401),
        status_error(openai.PermissionDeniedError, 403),
        ValueError("not a provider error"),
    ],
)
def test_non_retryable_errors_fail_immediately(clock, error):
    call = ScriptedCall(error, "never reached")

    with pytest.raises(type(error)):
        call_with_deadline(call, operation="test")

    assert call.attempts == 1
    assert clock.sleeps == []


def test_server_errors_are_retried(clock):
    call = ScriptedCall(status_error(openai.InternalServerError, 503), "ok")

    assert call_with_deadline(call, operation="test") == "ok"
    assert call.attempts == 2


def test_short_retry_after_is_honoured(clock):
    error = status_error(openai.RateLimitError, 429, {"retry-after": "1.5"})
    call = ScriptedCall(error, "ok")

    assert call_with_deadline(call, operation="test") == "ok"
    assert clock.sleeps == [1.5]


def test_long_retry_after_fails_fast_instead_of_waiting(clock):
    # The SDK itself would wait up to 120 s here.
    error = status_error(openai.RateLimitError, 429, {"retry-after": "30"})
    call = ScriptedCall(error, "never reached")

    with pytest.raises(openai.RateLimitError) as raised:
        call_with_deadline(call, operation="test")

    assert call.attempts == 1
    assert clock.sleeps == []
    assert classify_ai_failure(raised.value) == "provider_rate_limited"


# ---------------------------------------------------------------------
# The overall deadline
# ---------------------------------------------------------------------

def test_retry_gets_only_the_time_left(clock):
    # The first attempt uses 100 s of the 132 s budget and times out.
    call = ScriptedCall(
        timeout_error(), "ok", clock=clock, seconds_per_attempt=100.0
    )

    assert call_with_deadline(call, operation="test") == "ok"

    second = call.timeouts[1]
    left = 132.0 - 100.0 - clock.sleeps[0]

    assert second.read == pytest.approx(left)
    assert second.read < 60.0
    assert second.connect == 5.0


def test_no_retry_when_the_deadline_is_nearly_used(clock):
    # 131.5 s used: not enough left for a meaningful second attempt.
    call = ScriptedCall(
        timeout_error(), "never reached", clock=clock, seconds_per_attempt=131.5
    )

    with pytest.raises(openai.APITimeoutError):
        call_with_deadline(call, operation="test")

    assert call.attempts == 1
    assert clock.sleeps == []


def test_slow_response_is_abandoned_at_the_deadline(monkeypatch):
    # Real time: the provider "hangs" for 5 s, the deadline is 0.3 s.
    monkeypatch.setattr(settings, "OPENAI_DEADLINE_SECONDS", 0.3)

    def hanging_call(timeout):
        time.sleep(5)
        return "too late"

    started = time.perf_counter()

    with pytest.raises(AIDeadlineExceededError) as raised:
        call_with_deadline(hanging_call, operation="test")

    elapsed = time.perf_counter() - started

    assert 0.3 <= elapsed < 1.0
    assert classify_ai_failure(raised.value) == "deadline_exceeded"


def test_retry_cannot_run_past_the_deadline(monkeypatch):
    # Real time: attempt 1 times out at once, attempt 2 hangs. The
    # whole operation still ends at the 0.5 s deadline.
    monkeypatch.setattr(settings, "OPENAI_DEADLINE_SECONDS", 0.5)
    monkeypatch.setattr(openai_client, "MIN_ATTEMPT_SECONDS", 0.05)
    monkeypatch.setattr(openai_client, "INITIAL_RETRY_DELAY_SECONDS", 0.01)

    attempts = []

    def call(timeout):
        attempts.append(timeout)

        if len(attempts) == 1:
            raise timeout_error()

        time.sleep(5)
        return "too late"

    started = time.perf_counter()

    with pytest.raises(AIDeadlineExceededError):
        call_with_deadline(call, operation="test")

    elapsed = time.perf_counter() - started

    assert len(attempts) == 2
    assert 0.5 <= elapsed < 1.2
    # The retry was given only what was left of the budget.
    assert attempts[1].read < 0.5


def test_attempt_keeps_the_request_id_for_logging():
    token = request_context._request_id.set("trace-deadline")

    try:
        seen = call_with_deadline(
            lambda timeout: request_context.get_request_id(),
            operation="test",
        )
    finally:
        request_context._request_id.reset(token)

    assert seen == "trace-deadline"


def test_deadline_failure_is_logged_with_the_deadline(log_capture):
    import logging

    openai_client.log_ai_failure(
        logging.getLogger("app.test"),
        "cv_extraction",
        AIDeadlineExceededError("late"),
    )

    [record] = log_capture.find("AI extraction failed")
    assert record["failure_reason"] == "deadline_exceeded"
    assert record["level"] == "WARNING"
    assert record["deadline_seconds"] == 132.0


# ---------------------------------------------------------------------
# Retry limits per operation (Phase 3.9): a candidate's generation is
# not retried by default; extraction keeps OPENAI_MAX_RETRIES.
# ---------------------------------------------------------------------

class CountingClient:
    """A stand-in OpenAI client whose every call fails retryably."""

    def __init__(self):
        self.calls = 0
        outer = self

        class Responses:
            def parse(self, **kwargs):
                outer.calls += 1
                raise timeout_error()

        self.responses = Responses()


def test_generation_retry_default_is_zero():
    assert settings.OPENAI_GENERATION_MAX_RETRIES == 0


def test_explicit_retry_limit_overrides_the_default(clock):
    call = ScriptedCall(timeout_error(), "never reached")

    with pytest.raises(openai.APITimeoutError):
        call_with_deadline(call, operation="test", max_retries=0)

    assert call.attempts == 1
    assert clock.sleeps == []


def test_candidate_generation_makes_one_provider_call_by_default(clock, monkeypatch):
    from app.services.job_application import ai_generator

    client = CountingClient()
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: client)

    with pytest.raises(openai.APITimeoutError):
        ai_generator.generate_application_content({"cv": {}}, {"job_title": "Synthetic"})

    assert client.calls == 1


def test_candidate_generation_retry_can_be_enabled_explicitly(clock, monkeypatch):
    from app.services.job_application import ai_generator

    client = CountingClient()
    monkeypatch.setattr(ai_generator, "get_openai_client", lambda: client)
    monkeypatch.setattr(settings, "OPENAI_GENERATION_MAX_RETRIES", 1)

    with pytest.raises(openai.APITimeoutError):
        ai_generator.generate_application_content({"cv": {}}, {"job_title": "Synthetic"})

    assert client.calls == 2


@pytest.mark.parametrize("module, function, argument", [
    ("app.services.cv.ai_extractor", "extract_candidate_information", "Synthetic CV text."),
    ("app.services.job_description.ai_extractor", "extract_job_requirements", "Synthetic job."),
])
def test_extraction_keeps_its_retry(clock, monkeypatch, module, function, argument):
    import importlib

    extractor = importlib.import_module(module)
    client = CountingClient()
    monkeypatch.setattr(extractor, "get_openai_client", lambda: client)
    assert settings.OPENAI_MAX_RETRIES == 1

    with pytest.raises(openai.APITimeoutError):
        getattr(extractor, function)(argument)

    assert client.calls == 2
