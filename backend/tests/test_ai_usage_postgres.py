"""AI usage limits under real concurrency on PostgreSQL.

Simultaneous requests from one user cannot both take the last unit: the
per-user advisory lock serialises reservations. Opt-in through
TEST_DATABASE_URL with the safety-checked harness of the other
*_postgres tests; one session and connection per thread.
"""

import threading

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.ai_usage_event import AIUsageEvent
from app.models.user import User
from app.services import ai_usage

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

WAIT = 20


def make_user(factory, email) -> int:
    with factory() as db:
        user = User(email=email, hashed_password="not-a-real-hash", is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        return user.id


@pytest.mark.parametrize("contenders, limit", [(8, 3), (6, 1)])
def test_simultaneous_reservations_never_exceed_the_limit(pg, monkeypatch, contenders, limit):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_INTERVIEW_PREPARATION", limit)
    user_id = make_user(pg, f"pg-ai-usage-{contenders}-{limit}@example.com")
    other_user = make_user(pg, f"pg-ai-usage-other-{contenders}-{limit}@example.com")
    barrier = threading.Barrier(contenders + 1)
    outcomes, errors = [], []

    def reserve_for(uid):
        def run():
            try:
                with pg() as db:
                    barrier.wait(WAIT)
                    try:
                        ai_usage.reserve(db, uid, "interview_preparation")
                        db.commit()
                        outcomes.append((uid, "reserved"))
                    except ai_usage.AIUsageLimitReached:
                        outcomes.append((uid, "refused"))
            except BaseException as exc:  # reported to the test
                errors.append(exc)
        return run

    # One request from another user joins the race: never blocked or refused.
    threads = [threading.Thread(target=reserve_for(user_id)) for _ in range(contenders)]
    threads.append(threading.Thread(target=reserve_for(other_user)))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()

    assert errors == []
    mine = [o for uid, o in outcomes if uid == user_id]
    assert mine.count("reserved") == limit
    assert mine.count("refused") == contenders - limit
    assert [o for uid, o in outcomes if uid == other_user] == ["reserved"]
    with pg() as db:
        stored = db.scalar(
            select(func.count()).select_from(AIUsageEvent).where(AIUsageEvent.user_id == user_id)
        )
    assert stored == limit


def test_deleting_a_user_deletes_their_usage_rows(pg, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")
    user_id = make_user(pg, "pg-ai-usage-delete@example.com")
    with pg() as db:
        ai_usage.reserve(db, user_id, "cv_extraction")
        db.commit()
        db.delete(db.get(User, user_id))
        db.commit()
        assert db.scalar(select(func.count()).select_from(AIUsageEvent)) == 0
