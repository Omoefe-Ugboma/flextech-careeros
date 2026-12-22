from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ExtractionAttempt(Base):
    """One finished extraction attempt for a CV or a job description
    (Feature E): the retry history and its failure reasons.

    Exactly one of cv_document_id / job_description_id is set. Rows go
    with their record (ON DELETE CASCADE): they describe processing, not
    a person, and hold no document content. failure_reason is a fixed
    code (app.integrations.openai_client.classify_ai_failure or the text
    parser's), never an error message.
    """

    __tablename__ = "extraction_attempts"
    __table_args__ = (
        CheckConstraint(
            "(cv_document_id IS NULL) <> (job_description_id IS NULL)",
            name="ck_extraction_attempts_one_record",
        ),
        CheckConstraint("trigger IN ('automatic', 'retry')", name="ck_extraction_attempts_trigger"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cv_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("cv_documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    job_description_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
