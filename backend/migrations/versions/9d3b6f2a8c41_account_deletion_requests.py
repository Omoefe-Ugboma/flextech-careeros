"""staged account deletion requests (Feature H)

Additive only: a new table account_deletion_requests. At most one
scheduled request per user (partial unique index). user_id is SET NULL
on user deletion (the purge anonymises users rather than deleting
them); user_id_snapshot keeps the id.

No existing table or row is changed. Downgrade drops the table.

Revision ID: 9d3b6f2a8c41
Revises: 7a1e4c8b2d56
Create Date: 2026-12-21 18:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9d3b6f2a8c41"
down_revision: Union[str, Sequence[str], None] = "7a1e4c8b2d56"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "account_deletion_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="scheduled", nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("purge_summary", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
        sa.CheckConstraint(
            "status IN ('scheduled', 'cancelled', 'completed')", name="ck_account_deletion_requests_status"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_account_deletion_requests_user_id", "account_deletion_requests", ["user_id"])
    op.create_index("ix_account_deletion_requests_scheduled_for", "account_deletion_requests", ["scheduled_for"])
    op.create_index(
        "uq_account_deletion_requests_one_scheduled",
        "account_deletion_requests",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'scheduled'"),
        sqlite_where=sa.text("status = 'scheduled'"),
    )


def downgrade() -> None:
    op.drop_index("uq_account_deletion_requests_one_scheduled", table_name="account_deletion_requests")
    op.drop_index("ix_account_deletion_requests_scheduled_for", table_name="account_deletion_requests")
    op.drop_index("ix_account_deletion_requests_user_id", table_name="account_deletion_requests")
    op.drop_table("account_deletion_requests")
