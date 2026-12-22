"""indexes on foreign keys that had none

Without them, deleting or anonymising a user, organisation, CV or
approval scans every referencing table. Index-only: no row changes.
CREATE INDEX blocks writes to each table while it builds (these tables
are small); lock_timeout makes the release fail rather than queue.

Revision ID: b9e4a6d2f0c5
Revises: a8d3f5c1e9b4
Create Date: 2026-12-22 20:10:00.000000
"""

from typing import Sequence, Union

from alembic import op

revision: str = "b9e4a6d2f0c5"
down_revision: Union[str, Sequence[str], None] = "a8d3f5c1e9b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ("document_chunks", "organization_id"),
    ("extraction_attempts", "requested_by_user_id"),
    ("interview_preparations", "cv_document_id"),
    ("job_applications", "current_approval_id"),
    ("legal_holds", "placed_by_user_id"),
    ("legal_holds", "released_by_user_id"),
    ("organization_invitations", "accepted_by_user_id"),
    ("organization_invitations", "invited_by_user_id"),
    ("organization_invitations", "revoked_by_user_id"),
    ("organization_profile_changes", "requested_by_user_id"),
    ("organization_profile_changes", "reviewed_by_user_id"),
)


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    for table, column in COLUMNS:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    for table, column in reversed(COLUMNS):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
