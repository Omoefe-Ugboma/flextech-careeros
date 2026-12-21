"""The consent history (candidate_access_audit_events) is append-only in
the database (migration e2b7d4a9c3f1): no DELETE, no TRUNCATE, no UPDATE
except the foreign-key cascade that nulls a reference to a deleted row.
Opt-in through TEST_DATABASE_URL. Synthetic data only."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from test_consent_history_postgres import seed
from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]


def attempt(engine, statement, **params):
    """Run one statement in a transaction that is always rolled back."""
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(text(statement), params)
        except DBAPIError as error:
            transaction.rollback()
            return error
        transaction.rollback()
    return None


def refused(engine, statement, **params):
    error = attempt(engine, statement, **params)
    assert error is not None, f"not refused: {statement}"
    assert "candidate_access_audit_events is append-only" in str(error.orig)


@pytest.fixture
def history(pg, pg_engine):
    owner_id, org_id, cand_id, staff_id = seed(pg, 2)
    with pg_engine.connect() as conn:
        event_id = conn.execute(text("SELECT min(id) FROM candidate_access_audit_events")).scalar()
    return {"owner": owner_id, "org": org_id, "cand": cand_id, "staff": staff_id, "event": event_id}


def test_guard_is_installed(pg_engine, pg):
    with pg_engine.connect() as conn:
        triggers = set(
            conn.execute(
                text(
                    "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal "
                    "AND tgrelid = 'candidate_access_audit_events'::regclass"
                )
            ).scalars()
        )
    assert triggers == {"guard_candidate_access_audit_events", "guard_truncate_candidate_access_audit_events"}


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM candidate_access_audit_events WHERE id = :event",
        "DELETE FROM candidate_access_audit_events",
        "UPDATE candidate_access_audit_events SET new_status = 'granted' WHERE id = :event",
        "UPDATE candidate_access_audit_events SET details = '{}'::jsonb WHERE id = :event",
        "UPDATE candidate_access_audit_events SET candidate_id_snapshot = NULL WHERE id = :event",
        "UPDATE candidate_access_audit_events SET occurred_at = now() WHERE id = :event",
        # Nulling a live reference is not a cascade.
        "UPDATE candidate_access_audit_events SET candidate_id = NULL WHERE id = :event",
        "UPDATE candidate_access_audit_events SET actor_user_id = NULL WHERE id = :event",
    ],
)
def test_history_cannot_be_changed_or_removed(pg_engine, history, statement):
    params = {"event": history["event"]} if ":event" in statement else {}
    refused(pg_engine, statement, **params)


def test_history_cannot_be_truncated(pg_engine, history):
    error = attempt(pg_engine, "TRUNCATE candidate_access_audit_events")
    assert error is not None and "is append-only" in str(error.orig)


def test_a_new_event_can_still_be_appended(pg_engine, history):
    statement = (
        "INSERT INTO candidate_access_audit_events "
        "(candidate_id, organization_id, actor_user_id, candidate_id_snapshot, organization_id_snapshot, "
        "actor_user_id_snapshot, event_type, new_status) "
        "VALUES (:cand, :org, :staff, :cand, :org, :staff, 'viewed_profile', 'granted')"
    )
    assert attempt(pg_engine, statement, cand=history["cand"], org=history["org"], staff=history["staff"]) is None


@pytest.mark.parametrize(
    "deleted, column",
    [
        ("DELETE FROM candidate_organization_access; DELETE FROM users WHERE id = :staff", "actor_user_id"),
        ("DELETE FROM candidate_organization_access; DELETE FROM organizations WHERE id = :org", "organization_id"),
    ],
)
def test_deleting_a_referenced_row_keeps_the_history_with_its_snapshots(pg_engine, history, deleted, column):
    """ON DELETE SET NULL still works; the snapshot ids stay."""
    with pg_engine.connect() as conn:
        transaction = conn.begin()
        for statement in deleted.split("; "):
            conn.execute(text(statement), {k: v for k, v in history.items() if f":{k}" in statement})
        rows = conn.execute(
            text(
                f"SELECT {column}, candidate_id_snapshot, organization_id_snapshot, actor_user_id_snapshot "
                "FROM candidate_access_audit_events ORDER BY id"
            )
        ).all()
        transaction.rollback()
    assert len(rows) == 2
    assert all(row[0] is None for row in rows)
    assert all(row[1:] == (history["cand"], history["org"], history["staff"]) for row in rows)


def test_deleting_the_candidate_keeps_the_history(pg_engine, history):
    with pg_engine.connect() as conn:
        transaction = conn.begin()
        conn.execute(text("DELETE FROM candidate_organization_access WHERE candidate_id = :c"), {"c": history["cand"]})
        conn.execute(text("DELETE FROM candidates WHERE id = :c"), {"c": history["cand"]})
        rows = conn.execute(text("SELECT candidate_id, candidate_id_snapshot FROM candidate_access_audit_events")).all()
        transaction.rollback()
    assert rows and all(row == (None, history["cand"]) for row in rows)
