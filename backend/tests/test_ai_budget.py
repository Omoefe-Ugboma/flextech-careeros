"""The application-wide AI spending limit (Phase 5). No request leaves
the machine: provider answers are stand-ins. Synthetic data only."""

import ast
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx2
import openai
import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from app.core import alerts
from app.core.cancellation import ProcessingCancelledError
from app.core.config import AIConfigurationError, Settings, settings
from app.integrations import ai_budget, openai_client
from app.integrations.ai_budget import AIBudgetReached, AIBudgetReachedError
from app.integrations.openai_client import (
    AIDeadlineExceededError,
    AIOutputTruncatedError,
    call_with_deadline,
    classify_ai_failure,
)
from app.models.ai_spend_event import AISpendEvent
from app.models.ai_usage_event import AIUsageEvent
from app.services import ai_usage
from scripts import ai_spend

LUNA = "gpt-6-luna"
BACKEND = Path(__file__).resolve().parents[1]
REAL_PRICES = dict(ai_budget.PRICES)  # read at import, before the tests' own list
REQUEST = httpx2.Request("POST", "https://provider.invalid/v1/responses")


@pytest.fixture
def raised(monkeypatch):
    conditions = []
    monkeypatch.setattr(alerts.monitor, "raise_alert", lambda condition, count=1: conditions.append(condition))
    return conditions


@pytest.fixture
def rows(spending_store):
    def read():
        with spending_store() as db:
            return db.scalars(select(AISpendEvent).order_by(AISpendEvent.id)).all()

    return read


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(openai_client, "_sleep", lambda seconds: None)


def budget(monkeypatch, daily, monthly="1000"):
    monkeypatch.setattr(settings, "AI_DAILY_BUDGET_USD", Decimal(daily))
    monkeypatch.setattr(settings, "AI_MONTHLY_BUDGET_USD", Decimal(monthly))


def answer(used_input=1000, used_output=200):
    return SimpleNamespace(usage=SimpleNamespace(input_tokens=used_input, output_tokens=used_output))


def call(result=None, *, sent=None, **options):
    def attempt(timeout):
        if sent is not None:
            sent.append(1)
        if isinstance(result, BaseException):
            raise result
        return result if result is not None else answer()

    sizes = {"max_input_tokens": 10_000, "max_output_tokens": 1_000, "model": LUNA, "operation": "test"}
    return call_with_deadline(attempt, **{**sizes, **options})


def http_error(kind, status, code=None):
    return kind("refused", response=httpx2.Response(status, request=REQUEST), body={"code": code} if code else None)


# 10,000 in at $0.125 and 1,000 out at $0.50 per million: $0.00175.
MOST = 1750


# --- Prices ---------------------------------------------------------------------------------


def test_every_default_model_has_a_price():
    fields = Settings.model_fields
    assert fields["OPENAI_MODEL"].default in REAL_PRICES and fields["OPENAI_EMBEDDING_MODEL"].default in REAL_PRICES


def test_a_model_without_a_price_is_never_called(monkeypatch, rows):
    monkeypatch.setattr(ai_budget, "PRICES", REAL_PRICES)
    sent = []
    for model in ("gpt-unknown", None):
        with pytest.raises(AIConfigurationError, match="No price is recorded"):
            call(sent=sent, model=model)
    assert sent == [] and rows() == []


def test_cost_is_rounded_up():
    assert ai_budget.cost(LUNA, 10_000, 1_000) == MOST
    assert ai_budget.cost(LUNA, 1, 0) == 1


@pytest.mark.parametrize("name", ["AI_DAILY_BUDGET_USD", "AI_MONTHLY_BUDGET_USD"])
def test_a_negative_or_absurd_budget_is_refused(name):
    for value in ("-1", "1000000", "unlimited"):
        with pytest.raises(ValidationError):
            Settings(**{name: value})


# --- Counting an attempt ----------------------------------------------------------------------


def test_the_most_is_recorded_before_the_request_and_the_real_cost_after(rows):
    during = []

    def attempt(timeout):
        during.extend((row.reserved_microusd, row.actual_microusd) for row in rows())
        return answer(1000, 200)

    call_with_deadline(attempt, operation="test", model=LUNA, max_input_tokens=10_000, max_output_tokens=1_000)
    assert during == [(MOST, None)]
    [row] = rows()
    assert (row.actual_microusd, row.input_tokens, row.output_tokens) == (225, 1000, 200)
    assert (row.operation, row.model) == ("test", LUNA)


@pytest.mark.parametrize(
    "error",
    [
        openai.APITimeoutError(request=REQUEST),
        openai.APIConnectionError(request=REQUEST),
        http_error(openai.InternalServerError, 500),
        http_error(openai.BadRequestError, 400),
        ValueError("unusable answer"),
        AIDeadlineExceededError(),
        ProcessingCancelledError(),
    ],
    ids=lambda error: type(error).__name__,
)
def test_an_unknown_outcome_keeps_the_full_amount(rows, error):
    with pytest.raises(type(error)):
        call(error, max_retries=0)
    [row] = rows()
    assert row.actual_microusd is None and row.reserved_microusd == MOST


def test_only_requests_never_processed_cost_nothing(rows):
    never_connected = openai.APIConnectionError(request=REQUEST)
    never_connected.__cause__ = httpx2.ConnectError("refused")
    errors = [
        never_connected,
        http_error(openai.AuthenticationError, 401),
        http_error(openai.PermissionDeniedError, 403),
        http_error(openai.RateLimitError, 429),
    ]
    for error in errors:
        with pytest.raises(type(error)):
            call(error, max_retries=0)
    assert [row.actual_microusd for row in rows()] == [0] * len(errors)


def test_every_retry_is_counted(rows):
    with pytest.raises(openai.InternalServerError):
        call(http_error(openai.InternalServerError, 500), max_retries=2)
    assert [row.reserved_microusd for row in rows()] == [MOST] * 3


def test_a_truncated_answer_costs_what_was_reported(rows):
    with pytest.raises(AIOutputTruncatedError):
        call(AIOutputTruncatedError("cut", response=answer(1000, 1000)))
    assert rows()[0].actual_microusd == 625


@pytest.mark.parametrize(
    "usage",
    [None, SimpleNamespace(), SimpleNamespace(input_tokens=5), SimpleNamespace(input_tokens=-5, output_tokens=0)],
)
def test_missing_or_strange_usage_keeps_the_full_amount(rows, usage):
    call(SimpleNamespace(usage=usage))
    assert rows()[0].actual_microusd is None


def test_embeddings_are_settled_from_their_total(rows):
    usage = SimpleNamespace(prompt_tokens=1000, total_tokens=1000)
    call(SimpleNamespace(usage=usage), model="text-embedding-3-small", max_output_tokens=0)
    assert (rows()[0].actual_microusd, rows()[0].output_tokens) == (20, 0)


# --- The limit ---------------------------------------------------------------------------------


def test_requests_stop_at_the_daily_limit_and_no_slot_is_lost(monkeypatch, raised):
    monkeypatch.setattr(settings, "OPENAI_MAX_CONCURRENT_CALLS", 1)
    budget(monkeypatch, "0.004")
    sent = []
    unknown = SimpleNamespace(usage=None)
    call(unknown, sent=sent), call(unknown, sent=sent)
    for _ in range(3):  # each would block on a lost slot
        with pytest.raises(AIBudgetReachedError) as refused:
            call(unknown, sent=sent)
    assert len(sent) == 2 and "ai_budget_reached" in raised
    assert classify_ai_failure(refused.value) == "ai_budget_reached"
    assert 0 < refused.value.retry_after_seconds <= 86401


def test_a_retry_that_does_not_fit_is_not_sent(monkeypatch, raised):
    budget(monkeypatch, "0.002")
    sent = []
    with pytest.raises(AIBudgetReachedError):
        call(http_error(openai.InternalServerError, 500), sent=sent, max_retries=5)
    assert len(sent) == 1


def test_settling_frees_what_was_not_used(monkeypatch):
    budget(monkeypatch, "0.004")
    for _ in range(9):  # $0.000225 each; at the most, only two would fit
        call(answer())


def test_zero_stops_all_ai(monkeypatch, raised):
    budget(monkeypatch, "0")
    sent = []
    with pytest.raises(AIBudgetReachedError):
        call(sent=sent)
    assert sent == []


def test_the_monthly_limit_holds_across_days_and_ends_with_the_month(monkeypatch, raised, spending_store):
    budget(monkeypatch, "0.002", "0.004")
    clock = {"now": datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(ai_budget, "_now", lambda: clock["now"])
    unknown = SimpleNamespace(usage=None)
    call(unknown)
    with pytest.raises(AIBudgetReachedError) as refused:
        call(unknown)
    assert refused.value.retry_after_seconds == 12 * 3600 + 1
    clock["now"] += timedelta(days=1)
    call(unknown)
    clock["now"] += timedelta(days=1)  # the 31st: the day is free, the month is not
    with pytest.raises(AIBudgetReachedError):
        call(unknown)
    clock["now"] += timedelta(days=1)  # 1 January
    call(unknown)


def test_a_warning_is_raised_once_when_passing_80_percent(monkeypatch, raised):
    budget(monkeypatch, "0.01")
    for _ in range(5):
        call(SimpleNamespace(usage=None))
    assert raised == ["ai_budget_warning"]


def test_nothing_is_sent_when_the_count_cannot_be_recorded(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_MAX_CONCURRENT_CALLS", 1)

    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(ai_budget, "SessionLocal", broken)
    sent = []
    for _ in range(2):  # the slot is given back each time
        with pytest.raises(RuntimeError, match="database down"):
            call(sent=sent)
    assert sent == []


def test_an_answer_is_not_lost_when_settling_fails(monkeypatch, spending_store, log_capture):
    good = ai_budget.SessionLocal

    def attempt(timeout):
        def broken():
            raise RuntimeError("private detail")

        monkeypatch.setattr(ai_budget, "SessionLocal", broken)
        return answer()

    result = call_with_deadline(attempt, operation="test", model=LUNA)
    monkeypatch.setattr(ai_budget, "SessionLocal", good)
    assert result.usage.input_tokens == 1000
    assert log_capture.find("AI spending could not be settled") and "private detail" not in log_capture.text


# --- No way around it -----------------------------------------------------------------------------


def test_the_provider_is_reached_only_through_the_counted_call():
    """A provider request outside a function handed to call_with_deadline
    would not be counted. New ones fail here."""
    found = set()
    for path in (BACKEND / "app").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if isinstance(owner, ast.Attribute) and owner.attr in (
                    "responses",
                    "embeddings",
                    "completions",
                    "images",
                    "audio",
                    "files",
                    "batches",
                ):
                    found.add((path.name, f"{owner.attr}.{node.func.attr}"))
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("OpenAI", "AsyncOpenAI"):
                found.add((path.name, "client"))
    assert found == {
        ("openai_client.py", "client"),
        ("openai_client.py", "responses.parse"),
        ("embeddings.py", "embeddings.create"),
    }


@pytest.mark.parametrize(
    "code",
    [
        "insufficient_quota",
        "project_spend_limit_exceeded",
        "organization_spend_limit_exceeded",
        "credit_balance_exhausted",
    ],
)
def test_openais_own_limit_is_recognised_and_not_retried(code):
    sent = []
    with pytest.raises(openai.RateLimitError) as limited:
        call(http_error(openai.RateLimitError, 429, code), sent=sent, max_retries=3)
    assert len(sent) == 1 and classify_ai_failure(limited.value) == "provider_quota_exhausted"


# --- What users and operators see -----------------------------------------------------------------


def test_a_user_is_refused_before_anything_is_counted(monkeypatch, test_db, raised):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    budget(monkeypatch, "0")
    test_db.execute(text("SELECT 1"))
    with pytest.raises(AIBudgetReached) as refused:
        ai_usage.reserve(test_db, 1, "cv_extraction")
    assert refused.value.status_code == 503 and refused.value.code == "ai_budget_reached"
    assert "Nothing was started" in refused.value.message and int(refused.value.headers["Retry-After"]) > 0
    assert test_db.scalars(select(AIUsageEvent)).all() == []


def test_the_message_names_tomorrow_or_next_month():
    assert "tomorrow" in AIBudgetReached(3600).message and "next month" in AIBudgetReached(10 * 86400).message


def test_the_operator_report(monkeypatch, spending_store):
    budget(monkeypatch, "0.50", "4")
    call(answer(), operation="cv_extraction")
    call(SimpleNamespace(usage=None), operation="document_question")
    with spending_store() as db:
        lines = ai_spend.report(db)
    assert lines[0].startswith("This UTC day: $0.0020 of $0.50") and lines[1].startswith(
        "This UTC month: $0.0020 of $4.00"
    )
    assert "document_question (gpt-6-luna): 1 attempts, $0.0018, 1 with unknown outcome" in lines[2]
    assert "cv_extraction (gpt-6-luna): 1 attempts, $0.0002, 0 with unknown outcome" in lines[3]
