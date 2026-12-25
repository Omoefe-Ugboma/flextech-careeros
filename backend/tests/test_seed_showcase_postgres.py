"""scripts/seed_showcase.py on PostgreSQL: the real foreign keys and the
append-only triggers, through seed, repeat, reset and seed again."""

import pytest
from sqlalchemy import text

from scripts import seed_showcase
from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]
HISTORY = ("job_application_events", "candidate_access_audit_events", "audit_events")


def test_seed_and_reset(pg, pg_engine, monkeypatch, tmp_path, capsys):  # noqa: F811
    monkeypatch.setattr("app.core.database.SessionLocal", pg)
    monkeypatch.chdir(tmp_path)

    def run(*args):
        return seed_showcase.main([*args, "--synthetic-data-only"])

    def history():
        with pg_engine.connect() as conn:
            return [conn.execute(text(f"SELECT count(*) FROM {name}")).scalar() for name in HISTORY]

    before = history()
    assert run("seed") == 0 and run("check") == 0
    seeded = history()
    assert run("seed") == 0
    assert "nothing changed" in capsys.readouterr().out and history() == seeded

    assert run("reset", "--execute") == 0
    with pg() as db:
        assert not any(seed_showcase.actual_counts(db).values())
    # The history stays, with its links cleared.
    assert history() == seeded and all(now > then for now, then in zip(seeded, before, strict=True))
    assert run("seed") == 0 and run("check") == 0
    assert run("reset", "--execute") == 0
