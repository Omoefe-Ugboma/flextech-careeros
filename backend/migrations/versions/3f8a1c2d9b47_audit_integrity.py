"""audit integrity: approval and event guards

Phase 3.8, approval and audit integrity (plan revision 5, section 6).

* job_application_approvals.application_id: ON DELETE CASCADE (was SET
  NULL). An application's approvals are deleted with it.
* job_applications.job_description_id: ON DELETE RESTRICT (was CASCADE).
  A job with applications can't be deleted.
* Row guards on job_application_approvals and job_application_events:
  direct UPDATE and DELETE are refused. The only changes allowed are
  the ones a deletion makes through the foreign keys, recognised by the
  referenced row being gone: deleting an approval whose application no
  longer exists, and setting application_id or actor_user_id to NULL
  once the referenced row no longer exists. Everything else in the row
  must be unchanged (whole-row comparison).
* Statement guards refuse TRUNCATE of both tables, including TRUNCATE
  ... CASCADE from any table that reaches them.

The guards hold against roles that neither own the tables nor are
superusers (docs/deployment-database-roles.md).

Legacy orphaned approvals (application_id already NULL) are never
deleted or rewritten. The migration locks the affected tables first,
takes a count and SHA-256 checksum of every orphan's columns
(approved_content included), and checks them again at the end; any
difference raises and the whole migration rolls back. Only the count
and checksum are logged, never row contents.

Locks: ACCESS EXCLUSIVE on job_descriptions, job_applications,
job_application_approvals and job_application_events, under a 5 s lock
timeout, held until the transaction ends. Every query on those tables
waits meanwhile: run in a maintenance window with the application and
recovery worker stopped.

PostgreSQL only. The SQLite test database gets equivalent triggers from
app/models/audit_guards.py.

Revision ID: 3f8a1c2d9b47
Revises: e7a99196dc73
Create Date: 2026-12-16 12:00:00.000000

"""

import logging
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "3f8a1c2d9b47"
down_revision: Union[str, Sequence[str], None] = "e7a99196dc73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.audit_integrity")

LOCK_TIMEOUT = "5s"
LOCKED_TABLES = (
    "job_descriptions",
    "job_applications",
    "job_application_approvals",
    "job_application_events",
)
SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")

# Every column of job_application_approvals, in checksum order
# (plan section 5). A test asserts this equals the model's columns.
CHECKSUM_COLUMNS = (
    "id",
    "application_id",
    "actor_user_id",
    "application_id_snapshot",
    "actor_user_id_snapshot",
    "content_version",
    "approved_content",
    "content_hash",
    "approved_at",
)

TRIGGERS = (
    ("guard_job_application_approvals", "job_application_approvals"),
    ("guard_job_application_events", "job_application_events"),
    ("guard_truncate_job_application_approvals", "job_application_approvals"),
    ("guard_truncate_job_application_events", "job_application_events"),
)
FUNCTIONS = (
    "guard_job_application_approvals",
    "guard_job_application_events",
    "refuse_audit_truncate",
)


class OrphanCheckFailed(RuntimeError):
    """The orphaned approvals changed during the migration."""


def _text_of(column: str) -> str:
    if column == "approved_at":
        return "to_char(a.approved_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US')"
    if column == "content_hash":
        return "a.content_hash"
    return f"a.{column}::text"


def _field(expression: str) -> str:
    # NULL -> 'N'; a value -> 'S' || <UTF-8 byte length> || ':' || <UTF-8 bytes>
    return (
        f"CASE WHEN {expression} IS NULL THEN '\\x4e'::bytea "
        f"ELSE '\\x53'::bytea || convert_to(octet_length(convert_to({expression}, 'UTF8'))::text || ':', 'UTF8') "
        f"|| convert_to({expression}, 'UTF8') END"
    )


def orphan_checksum_sql(schema: str) -> str:
    """The plan's section 5 query: count and length-prefixed SHA-256 of the orphans."""

    row = " || ".join(_field(_text_of(column)) for column in CHECKSUM_COLUMNS)
    return (
        "SELECT count(*) AS orphaned_approvals, "
        f"encode(sha256(coalesce(string_agg({row}, ''::bytea ORDER BY a.id), ''::bytea)), 'hex') "
        "AS checksum_sha256 "
        f"FROM {schema}.job_application_approvals AS a "
        "WHERE a.application_id IS NULL"
    )


def orphan_snapshot(connection, schema: str) -> tuple[int, str]:
    count, checksum = connection.execute(sa.text(orphan_checksum_sql(schema))).one()
    return int(count), checksum


def lookup_foreign_key(connection, schema: str, table: str, column: str, referred: str) -> str:
    """The name of the single foreign key on ``table.column``; raises unless exactly one."""

    matches = [
        fk["name"]
        for fk in sa.inspect(connection).get_foreign_keys(table, schema=schema)
        if fk["constrained_columns"] == [column] and fk["referred_table"] == referred
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected exactly one foreign key on {table}.{column}, found {len(matches)}")
    return matches[0]


def _require_postgresql(connection) -> None:
    if connection.dialect.name != "postgresql":
        raise RuntimeError("the audit integrity migration supports PostgreSQL only")


def _current_schema(connection) -> str:
    schema = connection.execute(sa.text("SELECT current_schema()")).scalar()
    if not schema or not SCHEMA_NAME.match(schema):
        raise RuntimeError("unexpected current schema name")
    return schema


def _approvals_guard(schema: str) -> str:
    return f"""
CREATE FUNCTION guard_job_application_approvals() RETURNS trigger
LANGUAGE plpgsql SET search_path = {schema}, pg_temp AS $f$
DECLARE r job_application_approvals;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.application_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM job_applications WHERE id = OLD.application_id) THEN
      RETURN OLD;
    END IF;
    RAISE EXCEPTION 'job_application_approvals is append-only';
  END IF;
  r := NEW;
  IF OLD.actor_user_id IS NOT NULL AND NEW.actor_user_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.actor_user_id) THEN
    r.actor_user_id := OLD.actor_user_id;
    IF r::text = OLD::text THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION 'job_application_approvals is append-only';
END
$f$"""


def _events_guard(schema: str) -> str:
    return f"""
CREATE FUNCTION guard_job_application_events() RETURNS trigger
LANGUAGE plpgsql SET search_path = {schema}, pg_temp AS $f$
DECLARE r job_application_events; nulled boolean := false;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'job_application_events is append-only';
  END IF;
  r := NEW;
  IF OLD.application_id IS NOT NULL AND NEW.application_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM job_applications WHERE id = OLD.application_id) THEN
    r.application_id := OLD.application_id; nulled := true;
  END IF;
  IF OLD.actor_user_id IS NOT NULL AND NEW.actor_user_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.actor_user_id) THEN
    r.actor_user_id := OLD.actor_user_id; nulled := true;
  END IF;
  IF nulled AND r::text = OLD::text THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'job_application_events is append-only';
END
$f$"""


def _truncate_guard(schema: str) -> str:
    return f"""
CREATE FUNCTION refuse_audit_truncate() RETURNS trigger
LANGUAGE plpgsql SET search_path = {schema}, pg_temp AS $f$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END
$f$"""


def upgrade() -> None:
    connection = op.get_bind()
    _require_postgresql(connection)
    schema = _current_schema(connection)

    # Lock before reading anything, so the orphan baseline can't change
    # before the post-check (held until the transaction ends).
    connection.execute(sa.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    connection.execute(
        sa.text("LOCK TABLE " + ", ".join(f"{schema}.{table}" for table in LOCKED_TABLES) + " IN ACCESS EXCLUSIVE MODE")
    )

    before = orphan_snapshot(connection, schema)
    logger.info("orphaned approvals before: count=%d checksum=%s", *before)

    approvals_fk = lookup_foreign_key(
        connection, schema, "job_application_approvals", "application_id", "job_applications"
    )
    applications_fk = lookup_foreign_key(
        connection, schema, "job_applications", "job_description_id", "job_descriptions"
    )

    op.drop_constraint(approvals_fk, "job_application_approvals", type_="foreignkey")
    op.create_foreign_key(
        approvals_fk,
        "job_application_approvals",
        "job_applications",
        ["application_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(applications_fk, "job_applications", type_="foreignkey")
    op.create_foreign_key(
        applications_fk,
        "job_applications",
        "job_descriptions",
        ["job_description_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    connection.execute(sa.text(_approvals_guard(schema)))
    connection.execute(
        sa.text(
            "CREATE TRIGGER guard_job_application_approvals BEFORE UPDATE OR DELETE "
            "ON job_application_approvals FOR EACH ROW EXECUTE FUNCTION guard_job_application_approvals()"
        )
    )
    connection.execute(sa.text(_events_guard(schema)))
    connection.execute(
        sa.text(
            "CREATE TRIGGER guard_job_application_events BEFORE UPDATE OR DELETE "
            "ON job_application_events FOR EACH ROW EXECUTE FUNCTION guard_job_application_events()"
        )
    )
    connection.execute(sa.text(_truncate_guard(schema)))
    for trigger, table in TRIGGERS[2:]:
        connection.execute(
            sa.text(
                f"CREATE TRIGGER {trigger} BEFORE TRUNCATE ON {table} "
                "FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_truncate()"
            )
        )

    after = orphan_snapshot(connection, schema)
    logger.info("orphaned approvals after: count=%d checksum=%s", *after)
    if after != before:
        raise OrphanCheckFailed(
            "orphaned approval check failed: "
            f"count before={before[0]} after={after[0]}; "
            f"checksum before={before[1]} after={after[1]}"
        )


def downgrade() -> None:
    connection = op.get_bind()
    _require_postgresql(connection)
    schema = _current_schema(connection)

    for trigger, table in TRIGGERS:
        connection.execute(sa.text(f"DROP TRIGGER IF EXISTS {trigger} ON {table}"))
    for function in FUNCTIONS:
        connection.execute(sa.text(f"DROP FUNCTION IF EXISTS {function}()"))

    applications_fk = lookup_foreign_key(
        connection, schema, "job_applications", "job_description_id", "job_descriptions"
    )
    op.drop_constraint(applications_fk, "job_applications", type_="foreignkey")
    op.create_foreign_key(
        applications_fk,
        "job_applications",
        "job_descriptions",
        ["job_description_id"],
        ["id"],
        ondelete="CASCADE",
    )
    approvals_fk = lookup_foreign_key(
        connection, schema, "job_application_approvals", "application_id", "job_applications"
    )
    op.drop_constraint(approvals_fk, "job_application_approvals", type_="foreignkey")
    op.create_foreign_key(
        approvals_fk,
        "job_application_approvals",
        "job_applications",
        ["application_id"],
        ["id"],
        ondelete="SET NULL",
    )
