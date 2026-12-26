"""applications sent to employers, and what happened to them

Additive only: two new tables. No existing table or row is changed, so
the previous release keeps working on the upgraded database.

Revision ID: a3e7b1c5d9f2
Revises: f2a9c7d4e1b6
Create Date: 2026-12-26 15:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a3e7b1c5d9f2"
down_revision: Union[str, Sequence[str], None] = "f2a9c7d4e1b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("now()")


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "employer_applications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("approval_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(length=20), server_default="received", nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("stage_changed_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "stage IN ('received', 'reviewing', 'interview', 'offer', 'hired', 'not_selected')",
            name="ck_employer_applications_stage",
        ),
        sa.ForeignKeyConstraint(["application_id"], ["job_applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approval_id"], ["job_application_approvals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("application_id"),
    )
    op.create_index("ix_employer_applications_approval_id", "employer_applications", ["approval_id"])
    op.create_index(
        "ix_employer_applications_organization_submitted", "employer_applications", ["organization_id", "submitted_at"]
    )
    op.create_table(
        "employer_application_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employer_application_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint(
            "kind IN ('submitted', 'stage_changed', 'note', 'viewed', 'withdrawn')",
            name="ck_employer_application_events_kind",
        ),
        sa.ForeignKeyConstraint(["employer_application_id"], ["employer_applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("employer_application_id", "actor_user_id"):
        op.create_index(f"ix_employer_application_events_{column}", "employer_application_events", [column])


def downgrade() -> None:
    op.drop_table("employer_application_events")
    op.drop_table("employer_applications")
