"""login attempts: sign-in brute-force protection

Additive only: one new table. No existing table, column or row is
changed.

* login_attempts: one row per sign-in attempt, holding keyed hashes of
  the account email and (when a trusted proxy header is configured) the
  client address, never the values themselves; the outcome; and the
  time. Rows are deleted by the application after
  LOGIN_ATTEMPT_RETENTION_HOURS.

Revision ID: 5c8e1f3a7b24
Revises: 9d3e5b7a1c20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "5c8e1f3a7b24"
down_revision: Union[str, Sequence[str], None] = "9d3e5b7a1c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "login_attempts",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("account_key", sa.String(length=64), nullable=False),
        sa.Column("client_key", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('failure', 'locked', 'success')",
            name="ck_login_attempts_outcome",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_login_attempts_account_created", "login_attempts", ["account_key", "created_at"])
    op.create_index("ix_login_attempts_client_created", "login_attempts", ["client_key", "created_at"])
    op.create_index("ix_login_attempts_created", "login_attempts", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_login_attempts_created", table_name="login_attempts")
    op.drop_index("ix_login_attempts_client_created", table_name="login_attempts")
    op.drop_index("ix_login_attempts_account_created", table_name="login_attempts")
    op.drop_table("login_attempts")
