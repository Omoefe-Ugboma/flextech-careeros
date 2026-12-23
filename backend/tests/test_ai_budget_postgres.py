"""The AI spending limit on PostgreSQL: simultaneous requests, several
processes and a crash (Phase 5). Nothing is sent to a provider."""

import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.integrations import ai_budget
from app.models.ai_spend_event import AISpendEvent

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

BACKEND = Path(__file__).resolve().parents[1]
MOST = 1750  # 10,000 tokens in, 1,000 out

# Reserves until refused, then dies without settling or closing anything.
SPEND_THEN_CRASH = """
import os
from app.integrations import ai_budget
sent = 0
try:
    while True:
        ai_budget.reserve("test", "gpt-6-luna", 10_000, 1_000)
        sent += 1
except ai_budget.AIBudgetReachedError:
    print(sent, flush=True)
    os._exit(1)
"""


def start_process(budget):
    env = {
        **os.environ,
        "APP_ENV": "test",
        "CAREEROS_IGNORE_ENV_FILE": "1",
        "DATABASE_URL": TEST_DATABASE_URL,
        "JWT_SECRET_KEY": "synthetic-signing-key-for-restart-tests-000000",
        "AI_DAILY_BUDGET_USD": budget,
        "PYTHONPATH": str(BACKEND),
    }
    return subprocess.Popen([sys.executable, "-c", SPEND_THEN_CRASH], cwd=BACKEND, env=env, stdout=subprocess.PIPE)


def test_simultaneous_requests_cannot_pass_the_limit(pg, monkeypatch):
    monkeypatch.setattr(ai_budget, "SessionLocal", pg)
    monkeypatch.setattr(settings, "AI_DAILY_BUDGET_USD", Decimal("0.0125"))  # room for 7
    barrier = threading.Barrier(15)

    def attempt(_):
        barrier.wait(60)
        try:
            return ai_budget.reserve("test", "gpt-6-luna", 10_000, 1_000)
        except ai_budget.AIBudgetReachedError:
            return None

    with ThreadPoolExecutor(15) as pool:
        results = list(pool.map(attempt, range(15)))
    assert len([row for row in results if row is not None]) == 7


def test_processes_share_the_limit_and_a_crash_does_not_reset_it(pg):
    processes = [start_process("0.0350") for _ in range(3)]  # room for 20
    sent = [int(process.communicate(timeout=90)[0]) for process in processes]
    assert sum(sent) == 20
    restarted = start_process("0.0350")
    assert int(restarted.communicate(timeout=90)[0]) == 0
    with pg() as db:
        count, total = db.execute(select(func.count(), func.sum(AISpendEvent.reserved_microusd))).one()
    assert (count, total) == (20, 20 * MOST)
