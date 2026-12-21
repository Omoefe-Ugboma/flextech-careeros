"""registration attempts: public registration rate limit

Additive only: one new table. No existing table, column or row is
changed. Rows hold a keyed hash of the client address (or NULL) and a
time, never an email or address; the application deletes rows older
than its window.

Revision ID: f4c1a8e6b2d7
Revises: e2b7d4a9c3f1
Create Date: 2026-12-22 16:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4c1a8e6b2d7"
down_revision: Union[str, Sequence[str], None] = "e2b7d4a9c3f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "registration_attempts",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("client_key", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_registration_attempts_client_created", "registration_attempts", ["client_key", "created_at"])
    op.create_index("ix_registration_attempts_created", "registration_attempts", ["created_at"])


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_index("ix_registration_attempts_created", table_name="registration_attempts")
    op.drop_index("ix_registration_attempts_client_created", table_name="registration_attempts")
    op.drop_table("registration_attempts")
