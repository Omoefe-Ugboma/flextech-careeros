from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


JOB_SOURCES = ("employer", "manual", "imported", "synthetic")


class JobDescription(Base):
    __tablename__ = "job_descriptions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "organizations.id",
            name="fk_job_descriptions_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )

    job_title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )

    company_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    location: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    original_description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    extracted_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    processing_status: Mapped[str] = mapped_column(
        String(30),
        default="pending",
        nullable=False,
    )

    # Processing claim (fencing token). Set while one request owns the
    # processing of this record; every processing write must match it.
    # Internal only: never included in API responses.
    processing_token: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Number of processing attempts started for the current content
    # (1 = the initial run; recovery may start attempts 2..max).
    processing_attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    # Why the current failure happened: a fixed reason code, NULL unless
    # processing_status is a failure (Feature E). History is in
    # extraction_attempts.
    processing_failure_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)

    visibility_status: Mapped[str] = mapped_column(
        String(30),
        default="draft",
        server_default="draft",
        nullable=False,
        index=True,
    )

    # Where the job came from, shown to candidates so an invented listing
    # is never presented as a real vacancy: "employer" (posted by a
    # verified organisation), "manual" (entered by a platform user),
    # "imported" (from an external provider) or "synthetic" (development
    # fixture). See JOB_SOURCES.
    source: Mapped[str] = mapped_column(
        String(20),
        default="manual",
        server_default="manual",
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
