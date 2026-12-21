"""
Phase 3.8: approval and event guards on the SQLite test database.

The SQLite schema comes from Base.metadata.create_all, which installs
the triggers in app/models/audit_guards.py. Foreign keys are off in the
suite (as everywhere else in it), so nothing cascades: "the referenced
row has been deleted" is produced by deleting that row directly.
Cascade behaviour is tested on PostgreSQL (test_audit_integrity_postgres).
Only synthetic data is used.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.audit_guards import SQLITE_TRIGGERS
from app.models.job_application import JobApplication
from app.models.job_application_approval import JobApplicationApproval
from app.models.job_application_event import JobApplicationEvent
from app.models.user import User


APPROVALS = JobApplicationApproval.__table__
EVENTS = JobApplicationEvent.__table__


@pytest.fixture
def audit(test_db):
    """One user, one application, one approval, one event; returns their ids."""

    user = User(email="actor@example.com", hashed_password="not-a-real-hash", is_active=True, is_verified=True)
    test_db.add(user)
    test_db.flush()
    application = JobApplication(
        candidate_id=1,
        cv_document_id=1,
        job_description_id=1,
        status="approved",
        cv_snapshot={},
        job_snapshot={},
        job_snapshot_hash="0" * 64,
    )
    test_db.add(application)
    test_db.flush()
    approval = JobApplicationApproval(
        application_id=application.id,
        actor_user_id=user.id,
        application_id_snapshot=application.id,
        actor_user_id_snapshot=user.id,
        content_version=1,
        approved_content={"cover_letter": "Synthetic"},
        content_hash="a" * 64,
    )
    event = JobApplicationEvent(
        application_id=application.id,
        actor_user_id=user.id,
        application_id_snapshot=application.id,
        actor_user_id_snapshot=user.id,
        event_type="approved",
        previous_status="draft",
        new_status="approved",
        details={"n": 1},
    )
    test_db.add_all([approval, event])
    test_db.commit()
    return {"db": test_db, "user": user.id, "application": application.id, "approval": approval.id, "event": event.id}


def refused(db, sql, **params):
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text(sql), params)
    db.rollback()


def allowed(db, sql, **params):
    db.execute(text(sql), params)
    db.commit()


def row(db, table, row_id):
    return db.execute(text(f"SELECT * FROM {table} WHERE id = :i"), {"i": row_id}).mappings().one()


def other_value(column, current):
    python_type = column.type.python_type if not column.name.endswith("_content") else dict
    if column.name in ("approved_content", "details"):
        return '{"tampered": true}'
    if python_type is int:
        return (current or 0) + 1000
    if python_type is datetime:
        return "2000-01-01 00:00:00.000000"
    return "tampered"


# --- AC-9: every column is protected ---------------------------------------------


@pytest.mark.parametrize("column", [c.name for c in APPROVALS.columns])
def test_update_of_each_approval_column_is_refused(audit, column):
    db = audit["db"]
    before = dict(row(db, "job_application_approvals", audit["approval"]))
    value = other_value(APPROVALS.columns[column], before[column])
    refused(db, f"UPDATE job_application_approvals SET {column} = :v WHERE id = :i", v=value, i=audit["approval"])
    assert dict(row(db, "job_application_approvals", audit["approval"])) == before


@pytest.mark.parametrize("column", [c.name for c in EVENTS.columns])
def test_update_of_each_event_column_is_refused(audit, column):
    db = audit["db"]
    before = dict(row(db, "job_application_events", audit["event"]))
    value = other_value(EVENTS.columns[column], before[column])
    refused(db, f"UPDATE job_application_events SET {column} = :v WHERE id = :i", v=value, i=audit["event"])
    assert dict(row(db, "job_application_events", audit["event"])) == before


@pytest.mark.parametrize(
    "table, column",
    [
        ("job_application_approvals", "application_id"),
        ("job_application_approvals", "actor_user_id"),
        ("job_application_events", "application_id"),
        ("job_application_events", "actor_user_id"),
    ],
)
def test_nulling_a_reference_while_its_row_exists_is_refused(audit, table, column):
    db = audit["db"]
    row_id = audit["approval"] if table.endswith("approvals") else audit["event"]
    refused(db, f"UPDATE {table} SET {column} = NULL WHERE id = :i", i=row_id)


# --- AC-10: no-op updates ----------------------------------------------------------


def test_no_op_updates_are_refused(audit):
    db = audit["db"]
    refused(db, "UPDATE job_application_approvals SET content_hash = content_hash WHERE id = :i", i=audit["approval"])
    refused(db, "UPDATE job_application_events SET event_type = event_type WHERE id = :i", i=audit["event"])


# --- AC-11 / AC-12: deletes ----------------------------------------------------------


def test_deleting_an_approval_whose_application_exists_is_refused(audit):
    refused(audit["db"], "DELETE FROM job_application_approvals WHERE id = :i", i=audit["approval"])


def test_deleting_an_orphaned_approval_is_refused(audit):
    db = audit["db"]
    orphan = JobApplicationApproval(
        application_id=None,
        actor_user_id=None,
        application_id_snapshot=77,
        actor_user_id_snapshot=88,
        content_version=1,
        approved_content={"cover_letter": "Legacy"},
        content_hash="b" * 64,
    )
    db.add(orphan)
    db.commit()
    refused(db, "DELETE FROM job_application_approvals WHERE id = :i", i=orphan.id)
    refused(db, "UPDATE job_application_approvals SET content_version = 2 WHERE id = :i", i=orphan.id)
    assert row(db, "job_application_approvals", orphan.id)["content_hash"] == "b" * 64


def test_deleting_events_is_refused(audit):
    db = audit["db"]
    refused(db, "DELETE FROM job_application_events WHERE id = :i", i=audit["event"])
    refused(db, "DELETE FROM job_application_events")
    assert db.execute(text("SELECT count(*) FROM job_application_events")).scalar() == 1


def test_deleting_all_approvals_is_refused(audit):
    refused(audit["db"], "DELETE FROM job_application_approvals")


# --- AC-13 (D2): NULL-ing is permitted only once the referenced row is gone -------------


def test_application_reference_can_be_nulled_only_after_the_application_is_deleted(audit):
    db = audit["db"]
    refused(db, "UPDATE job_application_events SET application_id = NULL WHERE id = :i", i=audit["event"])

    allowed(db, "DELETE FROM job_applications WHERE id = :a", a=audit["application"])

    # NULL-ing together with any other change is still refused.
    refused(
        db, "UPDATE job_application_events SET application_id = NULL, event_type = 'x' WHERE id = :i", i=audit["event"]
    )
    # Pointing it somewhere else is refused.
    refused(db, "UPDATE job_application_events SET application_id = 999 WHERE id = :i", i=audit["event"])
    before = dict(row(db, "job_application_events", audit["event"]))
    allowed(db, "UPDATE job_application_events SET application_id = NULL WHERE id = :i", i=audit["event"])
    after = dict(row(db, "job_application_events", audit["event"]))
    assert after["application_id"] is None
    assert {k: v for k, v in after.items() if k != "application_id"} == {
        k: v for k, v in before.items() if k != "application_id"
    }

    # The approval may now be deleted (what the cascade does on PostgreSQL).
    allowed(db, "DELETE FROM job_application_approvals WHERE id = :i", i=audit["approval"])


def test_actor_reference_can_be_nulled_only_after_the_user_is_deleted(audit):
    db = audit["db"]
    refused(db, "UPDATE job_application_approvals SET actor_user_id = NULL WHERE id = :i", i=audit["approval"])
    refused(db, "UPDATE job_application_events SET actor_user_id = NULL WHERE id = :i", i=audit["event"])

    allowed(db, "DELETE FROM users WHERE id = :u", u=audit["user"])

    refused(
        db,
        "UPDATE job_application_approvals SET actor_user_id = NULL, content_version = 9 WHERE id = :i",
        i=audit["approval"],
    )
    allowed(db, "UPDATE job_application_approvals SET actor_user_id = NULL WHERE id = :i", i=audit["approval"])
    allowed(db, "UPDATE job_application_events SET actor_user_id = NULL WHERE id = :i", i=audit["event"])
    assert row(db, "job_application_approvals", audit["approval"])["actor_user_id"] is None
    assert row(db, "job_application_events", audit["event"])["actor_user_id"] is None
    # The approval still can't be deleted: its application exists.
    refused(db, "DELETE FROM job_application_approvals WHERE id = :i", i=audit["approval"])


def test_both_event_references_can_be_nulled_together_once_both_are_gone(audit):
    db = audit["db"]
    allowed(db, "DELETE FROM job_applications WHERE id = :a", a=audit["application"])
    allowed(db, "DELETE FROM users WHERE id = :u", u=audit["user"])
    allowed(
        db,
        "UPDATE job_application_events SET application_id = NULL, actor_user_id = NULL WHERE id = :i",
        i=audit["event"],
    )


# --- AC-15: the triggers cover every model column ----------------------------------------


def test_stored_triggers_cover_every_model_column(test_db):
    stored = dict(test_db.execute(text("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")).all())
    assert set(SQLITE_TRIGGERS) <= set(stored)

    for trigger, table, nullable in (
        ("guard_approvals_update", APPROVALS, {"actor_user_id"}),
        ("guard_events_update", EVENTS, {"application_id", "actor_user_id"}),
    ):
        sql = stored[trigger]
        for column in table.columns:
            if column.name in nullable:
                assert f"OLD.{column.name} IS NOT NULL AND NEW.{column.name} IS NULL" in sql
            else:
                assert f"NEW.{column.name} IS OLD.{column.name}" in sql, (trigger, column.name)
