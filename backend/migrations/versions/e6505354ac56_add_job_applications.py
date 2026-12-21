"""add job applications

Application Preparation, Phase 1 data foundation: three new tables.
No existing table is changed.

* job_applications: one candidate's application for one job, holding
  snapshots of the approved CV (without contact details) and of the
  job, taken at creation. A partial unique index allows at most one
  application per candidate and job that has not been withdrawn.
* job_application_approvals: immutable records of approved content.
* job_application_events: the application's audit trail.

job_applications.current_approval_id and
job_application_approvals.application_id reference each other, so the
first of these foreign keys is added after both tables exist.

Revision ID: e6505354ac56
Revises: b5d18e6c3a90
Create Date: 2026-12-14 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "e6505354ac56"
down_revision: Union[str, Sequence[str], None] = "b5d18e6c3a90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

ACTIVE_APPLICATION_INDEX = "uq_job_applications_one_active_per_candidate_job"
ACTIVE_APPLICATION_WHERE = sa.text("status <> 'withdrawn'")
CURRENT_APPROVAL_FK = "fk_job_applications_current_approval_id"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "job_applications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("candidate_id", sa.Integer(), nullable=False),
        sa.Column("cv_document_id", sa.Integer(), nullable=False),
        sa.Column("job_description_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), server_default="draft", nullable=False),
        sa.Column("processing_status", sa.String(length=30), server_default="not_started", nullable=False),
        sa.Column("processing_token", sa.String(length=32), nullable=True),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processing_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("generation_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cv_snapshot", JSON_TYPE, nullable=False),
        sa.Column("job_snapshot", JSON_TYPE, nullable=False),
        sa.Column("job_snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("content", JSON_TYPE, nullable=True),
        sa.Column("generated_content", JSON_TYPE, nullable=True),
        sa.Column("content_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("current_approval_id", sa.Integer(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["candidates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cv_document_id"], ["cv_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_description_id"], ["job_descriptions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_job_applications_id"), "job_applications", ["id"], unique=False)
    op.create_index(op.f("ix_job_applications_cv_document_id"), "job_applications", ["cv_document_id"], unique=False)
    op.create_index(
        op.f("ix_job_applications_job_description_id"), "job_applications", ["job_description_id"], unique=False
    )
    op.create_index(
        "ix_job_applications_candidate_id_created_at", "job_applications", ["candidate_id", "created_at"], unique=False
    )
    op.create_index(
        ACTIVE_APPLICATION_INDEX,
        "job_applications",
        ["candidate_id", "job_description_id"],
        unique=True,
        postgresql_where=ACTIVE_APPLICATION_WHERE,
        sqlite_where=ACTIVE_APPLICATION_WHERE,
    )

    op.create_table(
        "job_application_approvals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("application_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("actor_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False),
        sa.Column("approved_content", JSON_TYPE, nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["application_id"], ["job_applications.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_job_application_approvals_id"), "job_application_approvals", ["id"], unique=False)
    op.create_index(
        op.f("ix_job_application_approvals_application_id"),
        "job_application_approvals",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_job_application_approvals_actor_user_id"), "job_application_approvals", ["actor_user_id"], unique=False
    )

    op.create_table(
        "job_application_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("application_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("actor_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("previous_status", sa.String(length=30), nullable=True),
        sa.Column("new_status", sa.String(length=30), nullable=False),
        sa.Column("details", JSON_TYPE, nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["application_id"], ["job_applications.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_job_application_events_id"), "job_application_events", ["id"], unique=False)
    op.create_index(
        op.f("ix_job_application_events_application_id"), "job_application_events", ["application_id"], unique=False
    )
    op.create_index(
        op.f("ix_job_application_events_actor_user_id"), "job_application_events", ["actor_user_id"], unique=False
    )

    # Added last: the two tables reference each other.
    op.create_foreign_key(
        CURRENT_APPROVAL_FK,
        "job_applications",
        "job_application_approvals",
        ["current_approval_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(CURRENT_APPROVAL_FK, "job_applications", type_="foreignkey")

    op.drop_index(op.f("ix_job_application_events_actor_user_id"), table_name="job_application_events")
    op.drop_index(op.f("ix_job_application_events_application_id"), table_name="job_application_events")
    op.drop_index(op.f("ix_job_application_events_id"), table_name="job_application_events")
    op.drop_table("job_application_events")

    op.drop_index(op.f("ix_job_application_approvals_actor_user_id"), table_name="job_application_approvals")
    op.drop_index(op.f("ix_job_application_approvals_application_id"), table_name="job_application_approvals")
    op.drop_index(op.f("ix_job_application_approvals_id"), table_name="job_application_approvals")
    op.drop_table("job_application_approvals")

    op.drop_index(
        ACTIVE_APPLICATION_INDEX,
        table_name="job_applications",
        postgresql_where=ACTIVE_APPLICATION_WHERE,
        sqlite_where=ACTIVE_APPLICATION_WHERE,
    )
    op.drop_index("ix_job_applications_candidate_id_created_at", table_name="job_applications")
    op.drop_index(op.f("ix_job_applications_job_description_id"), table_name="job_applications")
    op.drop_index(op.f("ix_job_applications_cv_document_id"), table_name="job_applications")
    op.drop_index(op.f("ix_job_applications_id"), table_name="job_applications")
    op.drop_table("job_applications")
