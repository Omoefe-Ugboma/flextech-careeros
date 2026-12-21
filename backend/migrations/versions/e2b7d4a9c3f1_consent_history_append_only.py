"""consent history append-only guard

candidate_access_audit_events (the consent history) is append-only in the
application, but nothing in the database enforced it. This adds the same
kind of guard the job-application audit tables have (3f8a1c2d9b47):

* DELETE is refused.
* UPDATE is refused, except the foreign-key cascade: candidate_id,
  organization_id or actor_user_id set to NULL because the referenced
  row no longer exists (ON DELETE SET NULL). Every other column,
  including the *_snapshot ids, must stay as it was.
* TRUNCATE is refused (statement trigger, reusing refuse_audit_truncate()).

Like every trigger guard, it holds against a role that neither owns the
table nor is a superuser: see docs/deployment-database-roles.md.
PostgreSQL only; a no-op on SQLite. No row is changed. Downgrade drops
the triggers and the function.

Revision ID: e2b7d4a9c3f1
Revises: d6a2c9e4f817
Create Date: 2026-12-22 14:00:00.000000
"""

import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e2b7d4a9c3f1"
down_revision: Union[str, Sequence[str], None] = "d6a2c9e4f817"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _current_schema(connection) -> str:
    schema = connection.execute(sa.text("SELECT current_schema()")).scalar()
    if not schema or not SCHEMA_NAME.match(schema):
        raise RuntimeError("unexpected current schema name")
    return schema


def _guard(schema: str) -> str:
    return f"""
CREATE FUNCTION guard_candidate_access_audit_events() RETURNS trigger
LANGUAGE plpgsql SET search_path = {schema}, pg_temp AS $f$
DECLARE r candidate_access_audit_events; nulled boolean := false;
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'candidate_access_audit_events is append-only';
  END IF;
  r := NEW;
  IF OLD.candidate_id IS NOT NULL AND NEW.candidate_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM candidates WHERE id = OLD.candidate_id) THEN
    r.candidate_id := OLD.candidate_id; nulled := true;
  END IF;
  IF OLD.organization_id IS NOT NULL AND NEW.organization_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
    r.organization_id := OLD.organization_id; nulled := true;
  END IF;
  IF OLD.actor_user_id IS NOT NULL AND NEW.actor_user_id IS NULL
     AND NOT EXISTS (SELECT 1 FROM users WHERE id = OLD.actor_user_id) THEN
    r.actor_user_id := OLD.actor_user_id; nulled := true;
  END IF;
  IF nulled AND r::text = OLD::text THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'candidate_access_audit_events is append-only';
END
$f$"""


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        return
    schema = _current_schema(connection)
    op.execute("SET LOCAL lock_timeout = '5s'")
    connection.execute(sa.text(_guard(schema)))
    connection.execute(
        sa.text(
            "CREATE TRIGGER guard_candidate_access_audit_events BEFORE UPDATE OR DELETE "
            "ON candidate_access_audit_events FOR EACH ROW EXECUTE FUNCTION guard_candidate_access_audit_events()"
        )
    )
    connection.execute(
        sa.text(
            "CREATE TRIGGER guard_truncate_candidate_access_audit_events BEFORE TRUNCATE "
            "ON candidate_access_audit_events FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_truncate()"
        )
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TRIGGER IF EXISTS guard_truncate_candidate_access_audit_events ON candidate_access_audit_events")
    op.execute("DROP TRIGGER IF EXISTS guard_candidate_access_audit_events ON candidate_access_audit_events")
    op.execute("DROP FUNCTION IF EXISTS guard_candidate_access_audit_events()")
