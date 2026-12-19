"""career workspace: profile details, job source, saved jobs, tracking,
interview preparation and user preferences

Additive only. No existing row is deleted and no existing column is
changed or dropped.

* candidates.profile_details (JSON, default {}): structured profile
  sections.
* job_descriptions.source (default 'manual'): where a job came from.
  Backfill: jobs owned by an organisation are 'employer'; jobs owned by
  an organisation whose company email domain is example.com or one of
  its subdomains (reserved for examples by RFC 2606; the synthetic demo
  seed uses hiring@demo-widgets.example.com) are 'synthetic'. A domain
  that merely ends in the letters "example.com", such as myexample.com,
  is not. Everything else stays 'manual'.
* New tables: saved_jobs, application_tracking_events,
  interview_preparations, user_preferences, and ai_usage_events (one
  row per billable AI request, for the per-user rolling 24-hour limits;
  no content).

Revision ID: 9d3e5b7a1c20
Revises: 3f8a1c2d9b47
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "9d3e5b7a1c20"
down_revision: Union[str, Sequence[str], None] = "3f8a1c2d9b47"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_TYPE = sa.JSON().with_variant(
    postgresql.JSONB(astext_type=sa.Text()), "postgresql"
)

# The email's domain is exactly example.com, or a subdomain of it: the
# "@" anchors the domain, so myexample.com and example.com.evil.org do
# not match. Plain LIKE (no dialect functions), so tests can run it on
# SQLite too.
SYNTHETIC_EMAIL_PREDICATE = (
    "(lower(company_email) LIKE '%@example.com' "
    "OR lower(company_email) LIKE '%@%.example.com')"
)

BACKFILL_EMPLOYER_SQL = (
    "UPDATE job_descriptions SET source = 'employer' "
    "WHERE organization_id IS NOT NULL"
)

BACKFILL_SYNTHETIC_SQL = (
    "UPDATE job_descriptions SET source = 'synthetic' "
    "WHERE organization_id IN (SELECT id FROM organizations "
    f"WHERE {SYNTHETIC_EMAIL_PREDICATE})"
)


def upgrade() -> None:
    op.add_column(
        "candidates",
        sa.Column(
            "profile_details",
            JSON_TYPE,
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )

    op.add_column(
        "job_descriptions",
        sa.Column(
            "source",
            sa.String(length=20),
            server_default="manual",
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_job_descriptions_source"), "job_descriptions", ["source"]
    )
    op.create_check_constraint(
        "ck_job_descriptions_source",
        "job_descriptions",
        "source IN ('employer', 'manual', 'imported', 'synthetic')",
    )
    op.execute(BACKFILL_EMPLOYER_SQL)
    op.execute(BACKFILL_SYNTHETIC_SQL)

    op.create_table(
        "saved_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("candidate_id", sa.Integer(), nullable=False),
        sa.Column("job_description_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"], ["candidates.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_description_id"], ["job_descriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "candidate_id", "job_description_id", name="uq_saved_jobs_candidate_job"
        ),
    )
    op.create_index(op.f("ix_saved_jobs_id"), "saved_jobs", ["id"])
    op.create_index(op.f("ix_saved_jobs_candidate_id"), "saved_jobs", ["candidate_id"])
    op.create_index(
        op.f("ix_saved_jobs_job_description_id"), "saved_jobs", ["job_description_id"]
    )

    op.create_table(
        "application_tracking_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("follow_up_on", sa.Date(), nullable=True),
        sa.Column(
            "follow_up_done", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "stage IN ('submitted', 'interview', 'offer', 'rejected', 'note')",
            name="ck_application_tracking_events_stage",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"], ["job_applications.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_application_tracking_events_id"), "application_tracking_events", ["id"]
    )
    op.create_index(
        op.f("ix_application_tracking_events_application_id"),
        "application_tracking_events",
        ["application_id"],
    )
    op.create_index(
        op.f("ix_application_tracking_events_follow_up_on"),
        "application_tracking_events",
        ["follow_up_on"],
    )

    op.create_table(
        "interview_preparations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("candidate_id", sa.Integer(), nullable=False),
        sa.Column("job_description_id", sa.Integer(), nullable=False),
        sa.Column("cv_document_id", sa.Integer(), nullable=True),
        sa.Column("job_title", sa.String(length=255), nullable=False),
        sa.Column("company_name", sa.String(length=255), nullable=True),
        sa.Column("questions", JSON_TYPE, nullable=False),
        sa.Column("answers", JSON_TYPE, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"], ["candidates.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_description_id"], ["job_descriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["cv_document_id"], ["cv_documents.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_interview_preparations_id"), "interview_preparations", ["id"]
    )
    op.create_index(
        op.f("ix_interview_preparations_candidate_id"),
        "interview_preparations",
        ["candidate_id"],
    )
    op.create_index(
        op.f("ix_interview_preparations_job_description_id"),
        "interview_preparations",
        ["job_description_id"],
    )

    op.create_table(
        "user_preferences",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("notifications_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "notification_settings",
            JSON_TYPE,
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "ai_usage_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "operation IN ('cv_extraction', 'job_description_extraction', "
            "'application_generation', 'interview_preparation')",
            name="ck_ai_usage_events_operation",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ai_usage_events_user_operation_created",
        "ai_usage_events",
        ["user_id", "operation", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_usage_events_user_operation_created", table_name="ai_usage_events")
    op.drop_table("ai_usage_events")
    op.drop_table("user_preferences")
    op.drop_index(
        op.f("ix_interview_preparations_job_description_id"),
        table_name="interview_preparations",
    )
    op.drop_index(
        op.f("ix_interview_preparations_candidate_id"),
        table_name="interview_preparations",
    )
    op.drop_index(op.f("ix_interview_preparations_id"), table_name="interview_preparations")
    op.drop_table("interview_preparations")
    op.drop_index(
        op.f("ix_application_tracking_events_follow_up_on"),
        table_name="application_tracking_events",
    )
    op.drop_index(
        op.f("ix_application_tracking_events_application_id"),
        table_name="application_tracking_events",
    )
    op.drop_index(
        op.f("ix_application_tracking_events_id"),
        table_name="application_tracking_events",
    )
    op.drop_table("application_tracking_events")
    op.drop_index(op.f("ix_saved_jobs_job_description_id"), table_name="saved_jobs")
    op.drop_index(op.f("ix_saved_jobs_candidate_id"), table_name="saved_jobs")
    op.drop_index(op.f("ix_saved_jobs_id"), table_name="saved_jobs")
    op.drop_table("saved_jobs")
    op.drop_constraint("ck_job_descriptions_source", "job_descriptions", type_="check")
    op.drop_index(op.f("ix_job_descriptions_source"), table_name="job_descriptions")
    op.drop_column("job_descriptions", "source")
    op.drop_column("candidates", "profile_details")
