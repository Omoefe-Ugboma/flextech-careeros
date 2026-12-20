"""
SQLite audit guards for job_application_approvals and job_application_events.

Phase 3.8. On PostgreSQL the guards are created by migration
3f8a1c2d9b47 (row triggers with a whole-row comparison, plus TRUNCATE
triggers). SQLite is used only by the test suite, whose schema comes
from ``Base.metadata.create_all``; these listeners add equivalent
triggers to it, with the same rules:

* an approval may be deleted only when its application no longer
  exists (the cascade of deleting the application); every other delete
  is refused, including approvals whose application_id is already NULL;
* an event is never deleted;
* an update is refused unless it only sets a reference (an approval's
  actor_user_id, an event's application_id and/or actor_user_id) from a
  value to NULL after the referenced row has been deleted, with every
  other column unchanged.

SQLite has no whole-row comparison, so the "every other column
unchanged" list is generated from the table's columns when the trigger
DDL is built; a test checks that every model column appears in it.
SQLite has no TRUNCATE; ``DELETE FROM t`` fires the row triggers.
"""

from sqlalchemy import DDL, event

from app.models.audit_event import AuditEvent
from app.models.job_application_approval import JobApplicationApproval
from app.models.job_application_event import JobApplicationEvent


APPROVALS = JobApplicationApproval.__table__
EVENTS = JobApplicationEvent.__table__


def _unchanged(table, except_columns):
    return " AND ".join(
        f"NEW.{column.name} IS OLD.{column.name}"
        for column in table.columns
        if column.name not in except_columns
    )


def _nulled_after_delete(column, referenced_table):
    return (
        f"(OLD.{column} IS NOT NULL AND NEW.{column} IS NULL "
        f"AND NOT EXISTS (SELECT 1 FROM {referenced_table} WHERE id = OLD.{column}))"
    )


def _refuse(table_name):
    return f"BEGIN SELECT RAISE(ABORT, '{table_name} is append-only'); END"


APPROVALS_DELETE = (
    "CREATE TRIGGER guard_approvals_delete BEFORE DELETE ON job_application_approvals "
    "WHEN OLD.application_id IS NULL "
    "OR EXISTS (SELECT 1 FROM job_applications WHERE id = OLD.application_id) "
    + _refuse("job_application_approvals")
)

APPROVALS_UPDATE = (
    "CREATE TRIGGER guard_approvals_update BEFORE UPDATE ON job_application_approvals "
    "WHEN NOT ("
    + _nulled_after_delete("actor_user_id", "users")
    + " AND " + _unchanged(APPROVALS, {"actor_user_id"})
    + ") "
    + _refuse("job_application_approvals")
)

EVENTS_DELETE = (
    "CREATE TRIGGER guard_events_delete BEFORE DELETE ON job_application_events "
    + _refuse("job_application_events")
)

EVENTS_UPDATE = (
    "CREATE TRIGGER guard_events_update BEFORE UPDATE ON job_application_events "
    "WHEN NOT ("
    "(" + _nulled_after_delete("application_id", "job_applications")
    + " OR NEW.application_id IS OLD.application_id)"
    " AND (" + _nulled_after_delete("actor_user_id", "users")
    + " OR NEW.actor_user_id IS OLD.actor_user_id)"
    " AND NOT (NEW.application_id IS OLD.application_id AND NEW.actor_user_id IS OLD.actor_user_id)"
    " AND " + _unchanged(EVENTS, {"application_id", "actor_user_id"})
    + ") "
    + _refuse("job_application_events")
)

SQLITE_TRIGGERS = {
    "guard_approvals_delete": APPROVALS_DELETE,
    "guard_approvals_update": APPROVALS_UPDATE,
    "guard_events_delete": EVENTS_DELETE,
    "guard_events_update": EVENTS_UPDATE,
}

for _table, _statements in (
    (APPROVALS, (APPROVALS_DELETE, APPROVALS_UPDATE)),
    (EVENTS, (EVENTS_DELETE, EVENTS_UPDATE)),
):
    for _statement in _statements:
        event.listen(_table, "after_create", DDL(_statement).execute_if(dialect="sqlite"))


# Phase 4: audit_events is strictly append-only (no reference columns
# to clear, so no update is ever allowed).
AUDIT_EVENTS = AuditEvent.__table__
AUDIT_EVENTS_DELETE = (
    "CREATE TRIGGER guard_audit_events_delete BEFORE DELETE ON audit_events "
    + _refuse("audit_events")
)
AUDIT_EVENTS_UPDATE = (
    "CREATE TRIGGER guard_audit_events_update BEFORE UPDATE ON audit_events "
    + _refuse("audit_events")
)
SQLITE_TRIGGERS["guard_audit_events_delete"] = AUDIT_EVENTS_DELETE
SQLITE_TRIGGERS["guard_audit_events_update"] = AUDIT_EVENTS_UPDATE
for _statement in (AUDIT_EVENTS_DELETE, AUDIT_EVENTS_UPDATE):
    event.listen(AUDIT_EVENTS, "after_create", DDL(_statement).execute_if(dialect="sqlite"))
