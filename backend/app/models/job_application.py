from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class JobApplication(Base):
    """
    A candidate's application for one job, prepared from snapshots of
    their approved CV and of the job taken when it was created.

    Two separate lifecycles, as on CV documents:

    * ``status`` (candidate): draft, approved, withdrawn (final).
    * ``processing_status`` (AI generation; see
      app.services.job_application.generation):

      - not_started: never generated.
      - pending: a candidate-requested generation is running (claimed).
        Approve, edit and withdraw are refused; status and the current
        approval are left unchanged until a result is saved.
      - generated: new content was saved (status becomes draft and any
        current approval is cleared in the same transaction).
      - generation_failed: the AI call or the content checks failed;
        nothing new was saved and the generation stays counted.
      - generation_interrupted: the generation was abandoned (found by
        crash recovery, which never calls the AI again) or its result
        could not be saved; nothing new was saved, content and approval
        are unchanged, and the generation was given back (generation_count
        reduced by one, exactly once).

      The claim columns below belong to it and follow
      app.services.processing.claims.
    """

    __tablename__ = "job_applications"

    __table_args__ = (
        # At most one application per candidate and job that has not
        # been withdrawn. Enforced by the database, so two concurrent
        # create requests cannot both succeed.
        Index(
            "uq_job_applications_one_active_per_candidate_job",
            "candidate_id",
            "job_description_id",
            unique=True,
            postgresql_where=text("status <> 'withdrawn'"),
            sqlite_where=text("status <> 'withdrawn'"),
        ),
        # Listing a candidate's applications, newest first.
        Index(
            "ix_job_applications_candidate_id_created_at",
            "candidate_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    candidate_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("candidates.id", ondelete="CASCADE"),
        nullable=False,
    )

    cv_document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("cv_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    job_description_id: Mapped[int] = mapped_column(
        Integer,
        # RESTRICT (Phase 3.8): a job with applications can't be deleted.
        ForeignKey("job_descriptions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="draft",
        server_default="draft",
        nullable=False,
    )

    processing_status: Mapped[str] = mapped_column(
        String(30),
        default="not_started",
        server_default="not_started",
        nullable=False,
    )

    # Processing claim (fencing token) for AI generation. Internal
    # only: never included in API responses.
    processing_token: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    processing_attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # Generations counted against the candidate's limit (enforced when
    # generation is requested). An interrupted generation is given back,
    # so this is an allowance count, not a unique attempt identifier:
    # the generation_number recorded on events can repeat after a refund.
    generation_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # Approved CV data at creation, without contact details. Never
    # included in API responses.
    cv_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
    )

    # The job as it was at creation; generation uses this, never the
    # live record, which a company may edit later.
    job_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
    )

    job_snapshot_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    # Current editable content, and the latest AI output as generated.
    content: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )

    generated_content: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )

    content_version: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # The approval that is currently valid, if any. Approval records
    # are immutable; invalidation clears this pointer and is recorded
    # as an event. use_alter: the two tables reference each other.
    current_approval_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "job_application_approvals.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_job_applications_current_approval_id",
        ),
        nullable=True,
        index=True,
    )

    generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
