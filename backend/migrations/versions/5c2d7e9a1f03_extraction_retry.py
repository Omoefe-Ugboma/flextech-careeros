"""extraction retry: attempt history and failure reasons (Feature E)

Additive only:

* new table extraction_attempts (one row per finished extraction
  attempt of a CV or job description; cascades with its record);
* new nullable column processing_failure_reason on cv_documents and
  job_descriptions (a fixed reason code for the current failure).

No existing row is rewritten; existing failed records simply have no
reason (shown as "unknown") and no history. Downgrade drops exactly
what upgrade added.

Locks: ADD COLUMN of a nullable column without a default is a
catalogue-only change on PostgreSQL (brief ACCESS EXCLUSIVE lock, no
table rewrite). A 5 s lock timeout makes it fail fast rather than queue
behind long transactions.

Revision ID: 5c2d7e9a1f03
Revises: c4e7a1b9d2f5
Create Date: 2026-12-21 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5c2d7e9a1f03"
down_revision: Union[str, Sequence[str], None] = "c4e7a1b9d2f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _lock_timeout() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")


def upgrade() -> None:
    _lock_timeout()
    op.add_column("cv_documents", sa.Column("processing_failure_reason", sa.String(length=40), nullable=True))
    op.add_column("job_descriptions", sa.Column("processing_failure_reason", sa.String(length=40), nullable=True))
    op.create_table(
        "extraction_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cv_document_id", sa.Integer(), nullable=True),
        sa.Column("job_description_id", sa.Integer(), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=30), nullable=False),
        sa.Column("failure_reason", sa.String(length=40), nullable=True),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(cv_document_id IS NULL) <> (job_description_id IS NULL)", name="ck_extraction_attempts_one_record"
        ),
        sa.CheckConstraint("trigger IN ('automatic', 'retry')", name="ck_extraction_attempts_trigger"),
        sa.ForeignKeyConstraint(["cv_document_id"], ["cv_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_description_id"], ["job_descriptions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_extraction_attempts_cv_document_id", "extraction_attempts", ["cv_document_id"])
    op.create_index("ix_extraction_attempts_job_description_id", "extraction_attempts", ["job_description_id"])


def downgrade() -> None:
    _lock_timeout()
    op.drop_index("ix_extraction_attempts_job_description_id", table_name="extraction_attempts")
    op.drop_index("ix_extraction_attempts_cv_document_id", table_name="extraction_attempts")
    op.drop_table("extraction_attempts")
    op.drop_column("job_descriptions", "processing_failure_reason")
    op.drop_column("cv_documents", "processing_failure_reason")
