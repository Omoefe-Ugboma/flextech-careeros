"""Per-user limits on billable AI requests (rolling 24 hours).

reserve() is called at each user-facing entry point, after the request
has passed its own checks and before the AI call. It records one
AIUsageEvent in the caller's transaction, so the reservation commits
together with the work it pays for (a CV record, a job, a generation
claim) or not at all. A refused request records nothing.

Concurrency: on PostgreSQL a transaction-scoped advisory lock per user
serialises reservations, so two simultaneous requests cannot both take
the last unit. It is independent of row locks, so it cannot form a
deadlock with them; it is released at the caller's commit or rollback.

Not limited here: crash-recovery reprocessing (the system's own retry),
and requests while AI is not configured (no billable call can happen).

The application-wide spending limit (integrations/ai_budget.py) covers
every AI request, recovery included. It is also checked here, so a
request it would refuse stores and counts nothing.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.demo_accounts import DemoViewOnly, is_demo_address
from app.core.errors import AppError
from app.integrations import ai_budget
from app.models.ai_usage_event import AI_USAGE_OPERATIONS, AIUsageEvent
from app.models.user import User

WINDOW = timedelta(hours=24)

# Advisory lock namespace: ASCII "AIUS". The second key is the user id.
_LOCK_NAMESPACE = 0x41495553

_LIMIT_SETTINGS = {
    "cv_extraction": "AI_DAILY_LIMIT_CV_EXTRACTION",
    "job_description_extraction": "AI_DAILY_LIMIT_JOB_DESCRIPTION_EXTRACTION",
    "application_generation": "AI_DAILY_LIMIT_APPLICATION_GENERATION",
    "interview_preparation": "AI_DAILY_LIMIT_INTERVIEW_PREPARATION",
    "document_embedding": "AI_DAILY_LIMIT_DOCUMENT_EMBEDDING",
    "document_question": "AI_DAILY_LIMIT_DOCUMENT_QUESTION",
}
assert set(_LIMIT_SETTINGS) == set(AI_USAGE_OPERATIONS)

_LABELS = {
    "cv_extraction": "CV uploads",
    "job_description_extraction": "job description extractions",
    "application_generation": "AI application drafts",
    "interview_preparation": "interview preparations",
    "document_embedding": "document indexing requests",
    "document_question": "questions about your documents",
}


class AIUsageLimitReached(AppError):
    def __init__(self, operation: str, limit: int, retry_after: timedelta):
        seconds = max(1, int(retry_after.total_seconds()) + 1)
        hours, minutes = divmod((seconds + 59) // 60, 60)
        wait = f"{hours} h {minutes} min" if hours else f"{minutes} min"
        super().__init__(
            f"You have reached the limit of {limit} {_LABELS[operation]} in 24 hours. "
            f"You can try again in about {wait}.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="ai_daily_limit_reached",
            headers={"Retry-After": str(seconds)},
        )


def limit_for(operation: str) -> int:
    return getattr(settings, _LIMIT_SETTINGS[operation])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they were written as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def usage_in_window(db: Session, user_id: int, operation: str, now: datetime | None = None) -> list[datetime]:
    since = (now or _now()) - WINDOW
    rows = db.scalars(
        select(AIUsageEvent.created_at)
        .where(
            AIUsageEvent.user_id == user_id,
            AIUsageEvent.operation == operation,
            AIUsageEvent.created_at > since,
        )
        .order_by(AIUsageEvent.created_at)
    ).all()
    return [_as_utc(row) for row in rows]


def reserve(db: Session, user_id: int, operation: str) -> None:
    """Record one billable request, or raise AIUsageLimitReached,
    AIBudgetReached or DemoViewOnly.

    Adds the event to the caller's transaction without committing. On
    refusal the transaction is rolled back (releasing the lock) first.
    """

    if operation not in _LIMIT_SETTINGS:
        raise ValueError(f"unknown AI operation {operation!r}")
    if not settings.OPENAI_API_KEY:
        return
    # Some pages that only read, such as CV evidence, also use AI.
    if is_demo_address(db.scalar(select(User.email).where(User.id == user_id))):
        db.rollback()
        raise DemoViewOnly("AI features are switched off for demo accounts. Create your own account to try them.")

    try:
        ai_budget.ensure_available(db)
    except ai_budget.AIBudgetReached:
        db.rollback()
        raise

    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, :user_id)"),
            {"namespace": _LOCK_NAMESPACE, "user_id": user_id},
        )

    now = _now()
    limit = limit_for(operation)
    used = usage_in_window(db, user_id, operation, now)
    if len(used) >= limit:
        db.rollback()
        # The oldest use in the window frees the next unit (now, if the
        # operation is turned off with a limit of 0).
        oldest_to_expire = used[len(used) - limit] if limit and used else now - WINDOW
        raise AIUsageLimitReached(operation, limit, oldest_to_expire + WINDOW - now)

    db.add(AIUsageEvent(user_id=user_id, operation=operation, created_at=now))
    db.flush()


@dataclass(frozen=True)
class UsageItem:
    operation: str
    label: str
    used: int
    limit: int
    # When the next request is possible; None if one is possible now, or
    # the operation is turned off (limit 0).
    next_available_at: datetime | None


def summary(db: Session, user_id: int) -> list[UsageItem]:
    """The user's own use of each operation in the last 24 hours."""
    now = _now()
    items = []
    for operation in AI_USAGE_OPERATIONS:
        used = usage_in_window(db, user_id, operation, now)
        limit = limit_for(operation)
        waiting = limit > 0 and len(used) >= limit
        items.append(
            UsageItem(
                operation=operation,
                label=_LABELS[operation],
                used=len(used),
                limit=limit,
                next_available_at=used[len(used) - limit] + WINDOW if waiting else None,
            )
        )
    return items
