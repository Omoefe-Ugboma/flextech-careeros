"""privacy notice acceptance, registration invitations, second factor

Additive only: three new tables, and three nullable columns with no
default (users.privacy_notice_version, users.privacy_notice_accepted_at,
refresh_token_families.second_factor_at). No existing row is changed, so
the previous release keeps working on the upgraded database.

Revision ID: f2a9c7d4e1b6
Revises: c6e2f8a4d1b9
Create Date: 2026-12-26 09:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2a9c7d4e1b6"
down_revision: Union[str, Sequence[str], None] = "c6e2f8a4d1b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OPEN = sa.text("accepted_at IS NULL AND revoked_at IS NULL")


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("users", sa.Column("privacy_notice_version", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("privacy_notice_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("refresh_token_families", sa.Column("second_factor_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "registration_invitations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by_user_id", sa.Integer(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('candidate', 'organisation')", name="ck_registration_invitations_kind"),
        sa.CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL", name="ck_registration_invitations_single_outcome"
        ),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["accepted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    for column in ("invited_by_user_id", "accepted_by_user_id"):
        op.create_index(f"ix_registration_invitations_{column}", "registration_invitations", [column])
    op.create_index(
        "uq_registration_invitations_open",
        "registration_invitations",
        ["email", "kind"],
        unique=True,
        postgresql_where=OPEN,
        sqlite_where=OPEN,
    )

    op.create_table(
        "user_second_factors",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("salt", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "second_factor_recovery_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "code_hash", name="uq_second_factor_recovery_codes"),
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.drop_table("second_factor_recovery_codes")
    op.drop_table("user_second_factors")
    op.drop_table("registration_invitations")
    op.drop_column("refresh_token_families", "second_factor_at")
    op.drop_column("users", "privacy_notice_accepted_at")
    op.drop_column("users", "privacy_notice_version")
