"""Show the application's AI spending against its limits. Read only.

    python -m scripts.ai_spend

Amounts are the application's own count, at or above OpenAI's.
Attempts with an unknown outcome are counted at the most they could cost.
"""

import sys

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.integrations import ai_budget
from app.models.ai_spend_event import AISpendEvent


def report(db) -> list[str]:
    lines = []
    day, month = ai_budget.periods(ai_budget._now())
    for period in (day, month):
        used = ai_budget.spent(db, period)
        share = f"{100 * used / period.limit:.0f}%" if period.limit else "AI is stopped"
        lines.append(
            f"This UTC {period.name}: ${used / ai_budget.MICRO:.4f} of ${period.limit / ai_budget.MICRO:.2f} ({share})"
        )
    counted = func.coalesce(AISpendEvent.actual_microusd, AISpendEvent.reserved_microusd)
    unknown = func.count() - func.count(AISpendEvent.actual_microusd)
    rows = db.execute(
        select(AISpendEvent.operation, AISpendEvent.model, func.count(), unknown, func.sum(counted))
        .where(AISpendEvent.created_at >= month.start)
        .group_by(AISpendEvent.operation, AISpendEvent.model)
        .order_by(func.sum(counted).desc())
    ).all()
    lines += [
        f"  {operation} ({model}): {count} attempts, ${amount / ai_budget.MICRO:.4f}, {unsettled} with unknown outcome"
        for operation, model, count, unsettled, amount in rows
    ]
    return lines


def main() -> int:
    with SessionLocal() as db:
        print("\n".join(report(db)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
