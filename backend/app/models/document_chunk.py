"""Retrieval chunks: approved CV items and published job text, embedded.

Every chunk carries the ownership metadata retrieval filters on:
* source ``cv``: ``candidate_id`` and ``cv_document_id`` (the candidate's
  own approved CV; only its candidate-approved data is ever indexed);
* source ``job``: ``job_description_id`` and the owning
  ``organization_id`` (null for jobs not owned by an organisation).
Chunks are rebuilt whenever the indexed source changes (``source_hash``)
and are deleted with their CV, job or candidate.
"""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.vector_type import embedding_column_type


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        CheckConstraint("source_type IN ('cv', 'job')", name="ck_document_chunks_source_type"),
        CheckConstraint(
            "(source_type = 'cv' AND candidate_id IS NOT NULL AND cv_document_id IS NOT NULL "
            "AND job_description_id IS NULL) OR "
            "(source_type = 'job' AND job_description_id IS NOT NULL AND candidate_id IS NULL "
            "AND cv_document_id IS NULL)",
            name="ck_document_chunks_owner",
        ),
        Index("ix_document_chunks_cv", "cv_document_id"),
        Index("ix_document_chunks_candidate", "candidate_id"),
        Index("ix_document_chunks_job", "job_description_id"),
        Index(
            "ix_document_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "extensions.vector_cosine_ops"},
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_type: Mapped[str] = mapped_column(String(10), nullable=False)
    candidate_id: Mapped[int | None] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    cv_document_id: Mapped[int | None] = mapped_column(ForeignKey("cv_documents.id", ondelete="CASCADE"))
    job_description_id: Mapped[int | None] = mapped_column(ForeignKey("job_descriptions.id", ondelete="CASCADE"))
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    # Where in the source the text comes from: a CV item label such as
    # "work_experience[0]" or "description#2", "required_skills[1]".
    item_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(embedding_column_type(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
