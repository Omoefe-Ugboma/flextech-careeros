"""legal holds on account data

Additive only: a new table legal_holds. At most one active (unreleased)
hold per user (partial unique index). The account-deletion purge skips
held accounts. No existing table or row is changed. Downgrade drops the
table.

Revision ID: d6a2c9e4f817
Revises: b3e8f1c6a2d9
Create Date: 2026-12-22 10:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d6a2c9e4f817"
down_revision: Union[str, Sequence[str], None] = "b3e8f1c6a2d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "legal_holds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("placed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("placed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_by_user_id", sa.Integer(), nullable=True),
        sa.Column("release_reason", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["placed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["released_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_legal_holds_user_id", "legal_holds", ["user_id"])
    op.create_index(
        "uq_legal_holds_one_active",
        "legal_holds",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("released_at IS NULL"),
        sqlite_where=sa.text("released_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_legal_holds_one_active", table_name="legal_holds")
    op.drop_index("ix_legal_holds_user_id", table_name="legal_holds")
    op.drop_table("legal_holds")
