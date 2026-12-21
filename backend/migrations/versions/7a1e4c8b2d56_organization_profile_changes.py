"""organisation profile changes awaiting review (Feature D)

Additive only: a new table organization_profile_changes holding
requested changes to an organisation's material details (name, website)
until a platform admin approves or rejects them. At most one pending
change per organisation (partial unique index). Rows cascade with the
organisation; requester and reviewer are SET NULL on user deletion, the
requester's id is kept as a snapshot.

No existing table or row is changed. Downgrade drops the table.

Revision ID: 7a1e4c8b2d56
Revises: 5c2d7e9a1f03
Create Date: 2026-12-21 15:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7a1e4c8b2d56"
down_revision: Union[str, Sequence[str], None] = "5c2d7e9a1f03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    op.create_table(
        "organization_profile_changes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("proposed", json_type, nullable=False),
        sa.Column("previous", json_type, nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
        sa.Column("requested_by_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("reviewed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("review_reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'superseded', 'withdrawn')",
            name="ck_organization_profile_changes_status",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_organization_profile_changes_organization_id", "organization_profile_changes", ["organization_id"]
    )
    op.create_index(
        "uq_organization_profile_changes_one_pending",
        "organization_profile_changes",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("uq_organization_profile_changes_one_pending", table_name="organization_profile_changes")
    op.drop_index("ix_organization_profile_changes_organization_id", table_name="organization_profile_changes")
    op.drop_table("organization_profile_changes")
