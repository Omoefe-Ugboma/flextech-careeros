"""recruiter invitations and the platform audit trail

Additive only: two new tables, one new trigger function and three new
triggers on the new audit table. No existing table, column, row or
trigger is changed.

* organization_invitations: one invitation for one address to join one
  organisation as a recruiter. Only the SHA-256 hash of the token is
  stored (unique). A partial unique index allows at most one open (not
  accepted, not revoked) invitation per organisation and address; check
  constraints limit the role to 'recruiter' and forbid an invitation
  being both accepted and revoked.
* audit_events: the append-only platform audit trail. Plain integer
  ids (no foreign keys) so the record outlives the rows it refers to.
  A row trigger refuses every UPDATE and DELETE; a statement trigger
  refuses TRUNCATE, using the existing refuse_audit_truncate() function
  from revision 3f8a1c2d9b47.

Downgrade drops both tables, and with them any audit events: it exists
for isolated test databases and must never be run on production.

Revision ID: 8b4e2f6a9c17
Revises: 7a2d4c9e1f63
"""

import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "8b4e2f6a9c17"
down_revision: Union[str, Sequence[str], None] = "7a2d4c9e1f63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
OPEN = "accepted_at IS NULL AND revoked_at IS NULL"


def _current_schema(connection) -> str:
    schema = connection.execute(sa.text("SELECT current_schema()")).scalar()
    if not schema or not SCHEMA_NAME.match(schema):
        raise RuntimeError("unexpected current schema name")
    return schema


def _refuse_change_function(schema: str) -> str:
    return f"""
CREATE FUNCTION refuse_audit_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = {schema}, pg_temp AS $f$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END
$f$"""


def upgrade() -> None:
    op.create_table(
        "organization_invitations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by_user_id", sa.Integer(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("role IN ('recruiter')", name="ck_organization_invitations_role"),
        sa.CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL",
            name="ck_organization_invitations_single_outcome",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["accepted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["revoked_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "uq_organization_invitations_open",
        "organization_invitations",
        ["organization_id", "email"],
        unique=True,
        postgresql_where=sa.text(OPEN),
        sqlite_where=sa.text(OPEN),
    )
    op.create_index(
        "ix_organization_invitations_org_created",
        "organization_invitations",
        ["organization_id", "created_at"],
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("organization_id", sa.Integer(), nullable=True),
        sa.Column("subject_user_id", sa.Integer(), nullable=True),
        sa.Column("invitation_id", sa.Integer(), nullable=True),
        sa.Column(
            "details",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_events_created", "audit_events", ["created_at"])
    op.create_index("ix_audit_events_organization_created", "audit_events", ["organization_id", "created_at"])
    op.create_index("ix_audit_events_actor_created", "audit_events", ["actor_user_id", "created_at"])
    op.create_index("ix_audit_events_subject_created", "audit_events", ["subject_user_id", "created_at"])

    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        schema = _current_schema(connection)
        connection.execute(sa.text(_refuse_change_function(schema)))
        connection.execute(
            sa.text(
                "CREATE TRIGGER guard_audit_events BEFORE UPDATE OR DELETE ON audit_events "
                "FOR EACH ROW EXECUTE FUNCTION refuse_audit_change()"
            )
        )
        connection.execute(
            sa.text(
                "CREATE TRIGGER guard_truncate_audit_events BEFORE TRUNCATE ON audit_events "
                "FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_truncate()"
            )
        )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(sa.text("DROP TRIGGER IF EXISTS guard_truncate_audit_events ON audit_events"))
        connection.execute(sa.text("DROP TRIGGER IF EXISTS guard_audit_events ON audit_events"))
        connection.execute(sa.text("DROP FUNCTION IF EXISTS refuse_audit_change()"))

    op.drop_index("ix_audit_events_subject_created", table_name="audit_events")
    op.drop_index("ix_audit_events_actor_created", table_name="audit_events")
    op.drop_index("ix_audit_events_organization_created", table_name="audit_events")
    op.drop_index("ix_audit_events_created", table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index("ix_organization_invitations_org_created", table_name="organization_invitations")
    op.drop_index("uq_organization_invitations_open", table_name="organization_invitations")
    op.drop_table("organization_invitations")
