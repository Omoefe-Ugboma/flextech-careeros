"""rate limit events: per-visitor and daily email limits

Additive only: one new table. No existing table, column or row is
changed. Rows hold a scope, a keyed hash (or "all") and a time, never an
email or address; the application deletes rows after two days.

Revision ID: a7d3c9e1f5b8
Revises: b9e4a6d2f0c5
Create Date: 2026-12-23 20:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3c9e1f5b8"
down_revision: Union[str, Sequence[str], None] = "b9e4a6d2f0c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "rate_limit_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("scope", sa.String(length=40), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_rate_limit_events_scope_key_created", "rate_limit_events", ["scope", "key", "created_at"])
    op.create_index("ix_rate_limit_events_created", "rate_limit_events", ["created_at"])


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index("ix_rate_limit_events_created", table_name="rate_limit_events")
    op.drop_index("ix_rate_limit_events_scope_key_created", table_name="rate_limit_events")
    op.drop_table("rate_limit_events")
