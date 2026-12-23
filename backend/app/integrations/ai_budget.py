"""Spending limits on AI for the whole application (Phase 5).

Design: docs/phase-5/03-ai-spending-controls.md. ``call_with_deadline``
(openai_client.py) reserves the most an attempt could cost before
sending it, and settles it to the real cost afterwards. Reservations use
their own short transaction: money already spent must stay recorded when
the caller rolls back.

If a reservation cannot be recorded, or the model has no price here, no
request is sent. An attempt whose outcome is unknown keeps its full
reservation.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import alerts
from app.core.config import AIConfigurationError, settings
from app.core.database import SessionLocal
from app.core.errors import AppError
from app.models.ai_spend_event import AISpendEvent

logger = logging.getLogger(__name__)

# "AIBU": separates this advisory lock from the others.
_LOCK_NAMESPACE = 0x41494255
WARNING_SHARE = Decimal("0.8")
MICRO = 1_000_000

# US dollars per million tokens (input, output), from
# developers.openai.com/api/docs/pricing on 2026-12-23. Input is the
# cache-write price where that is higher. Check before adding a model.
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-6-luna": (Decimal("0.125"), Decimal("0.50")),
    "text-embedding-3-small": (Decimal("0.02"), Decimal(0)),
    "text-embedding-3-large": (Decimal("0.13"), Decimal(0)),
}


class AIBudgetReachedError(RuntimeError):
    """The spending limit refused this attempt: no request was sent."""

    def __init__(self, retry_after_seconds: int):
        super().__init__("The application's AI spending limit has been reached.")
        self.retry_after_seconds = retry_after_seconds


class AIBudgetReached(AppError):
    """The same, for a user's request refused before it began."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_budget_reached"

    def __init__(self, retry_after_seconds: int):
        when = "tomorrow" if retry_after_seconds <= 86400 else "next month"
        super().__init__(
            f"AI features have reached their limit for now. Nothing was started. Please try again {when}.",
            headers={"Retry-After": str(retry_after_seconds)},
        )


@dataclass(frozen=True)
class Period:
    name: str
    start: datetime
    end: datetime
    limit: int  # micro-dollars


def _now() -> datetime:
    return datetime.now(timezone.utc)


def periods(now: datetime) -> tuple[Period, Period]:
    """The current UTC day and month, with their limits."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    next_month = (month + timedelta(days=32)).replace(day=1)
    return (
        Period("day", day, day + timedelta(days=1), int(settings.AI_DAILY_BUDGET_USD * MICRO)),
        Period("month", month, next_month, int(settings.AI_MONTHLY_BUDGET_USD * MICRO)),
    )


def cost(model: str | None, input_tokens: int, output_tokens: int) -> int:
    """Micro-dollars, rounded up. Dollars per million tokens is the same
    number as micro-dollars per token."""
    price = PRICES.get(model or "")
    if price is None:
        raise AIConfigurationError(f"No price is recorded for the AI model {model!r}, so it cannot be used.")
    exact = price[0] * input_tokens + price[1] * output_tokens
    return int(exact.to_integral_value(rounding="ROUND_CEILING"))


def spent(db: Session, period: Period) -> int:
    counted = func.coalesce(AISpendEvent.actual_microusd, AISpendEvent.reserved_microusd)
    return int(
        db.scalar(
            select(func.coalesce(func.sum(counted), 0)).where(
                AISpendEvent.created_at >= period.start, AISpendEvent.created_at < period.end
            )
        )
    )


def _refusal(db: Session, amount: int, now: datetime) -> int | None:
    """Seconds until ``amount`` could be spent, or None if it can be now."""
    waits = [
        int((period.end - now).total_seconds()) + 1
        for period in periods(now)
        if spent(db, period) + amount > period.limit
    ]
    if not waits:
        return None
    alerts.monitor.raise_alert("ai_budget_reached")
    return max(waits)


def ensure_available(db: Session) -> None:
    """Refuse a user's request before it starts, when not even one more
    request of the largest size fits. The caller's session is used, read
    only; ``reserve`` still decides."""
    models = [model for model in (settings.extraction_model, settings.generation_model) if model in PRICES]
    if not models:
        return  # the call itself reports the configuration problem
    largest = max(cost(model, settings.OPENAI_MAX_INPUT_TOKENS, _largest_output()) for model in models)
    wait = _refusal(db, largest, _now())
    if wait is not None:
        logger.warning("AI request refused: spending limit")
        raise AIBudgetReached(wait)


def _largest_output() -> int:
    return max(settings.OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS, settings.OPENAI_GENERATION_MAX_OUTPUT_TOKENS)


def reserve(
    operation: str, model: str | None, max_input_tokens: int | None = None, max_output_tokens: int | None = None
) -> int:
    """Record the most one attempt can cost and return the row's id, or
    raise AIBudgetReachedError. Unknown sizes count as the largest."""
    amount = cost(
        model,
        settings.OPENAI_MAX_INPUT_TOKENS if max_input_tokens is None else max_input_tokens,
        _largest_output() if max_output_tokens is None else max_output_tokens,
    )
    with SessionLocal() as db:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:namespace, 0)"), {"namespace": _LOCK_NAMESPACE})
        now = _now()
        wait = _refusal(db, amount, now)
        if wait is not None:
            raise AIBudgetReachedError(wait)
        row = AISpendEvent(created_at=now, operation=operation, model=model or "unnamed", reserved_microusd=amount)
        db.add(row)
        db.flush()
        row_id = row.id
        close_to_limit = any(
            spent(db, period) - amount < period.limit * WARNING_SHARE <= spent(db, period) for period in periods(now)
        )
        db.commit()
    if close_to_limit:
        alerts.monitor.raise_alert("ai_budget_warning")
    return row_id


def settle(row_id: int, model: str | None, input_tokens: int | None, output_tokens: int | None) -> None:
    """Replace a reservation with the real cost. Never raises: the answer
    has arrived, and an unsettled row counts the most, which is safe."""
    if input_tokens is None or output_tokens is None or input_tokens < 0 or output_tokens < 0:
        return
    try:
        with SessionLocal() as db:
            row = db.get(AISpendEvent, row_id)
            if row is not None:
                row.actual_microusd = cost(model, input_tokens, output_tokens)
                row.input_tokens, row.output_tokens = input_tokens, output_tokens
                db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("AI spending could not be settled", extra={"error_type": type(exc).__name__})
