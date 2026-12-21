"""signed-in device list: session metadata and user revocation

Adds two nullable columns to refresh_token_families (last_used_at,
device_label) and allows the new revoked_reason 'user_revoked'.
Existing rows are untouched (both columns stay NULL). The CHECK is
replaced by a strictly wider one, so every existing row still passes.

Downgrade drops the columns and restores the narrower CHECK; it fails if
any family was revoked with 'user_revoked' (those rows would have to be
rewritten first, which this migration does not do silently).

Revision ID: b3e8f1c6a2d9
Revises: 9d3b6f2a8c41
Create Date: 2026-12-21 21:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3e8f1c6a2d9"
down_revision: Union[str, Sequence[str], None] = "9d3b6f2a8c41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHECK = "ck_refresh_token_families_revoked_reason"
OLD_REASONS = (
    "logout",
    "reuse_rotated",
    "reuse_superseded",
    "reuse_stale_parent",
    "password_reset",
    "user_inactive",
    "migrated",
)
NEW_REASONS = OLD_REASONS + ("user_revoked",)


def _check_sql(values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"revoked_reason IS NULL OR revoked_reason IN ({quoted})"


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    with op.batch_alter_table("refresh_token_families") as batch:
        batch.add_column(sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("device_label", sa.String(length=64), nullable=True))
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, _check_sql(NEW_REASONS))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    with op.batch_alter_table("refresh_token_families") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, _check_sql(OLD_REASONS))
        batch.drop_column("device_label")
        batch.drop_column("last_used_at")
