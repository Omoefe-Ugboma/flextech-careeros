"""Build and refresh a source's chunks, lazily and idempotently.

A source is indexed when first needed and re-indexed only when what it
would index changes (``source_hash`` over the chunks and the embedding
model). Each embedding request is counted against the user's daily
limit before the call and runs in a concurrency slot. Old chunks are
replaced under a per-source lock (PostgreSQL), so concurrent requests
never leave duplicates.
"""

import logging

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.integrations.openai_client import log_ai_failure, reserved_call_slot
from app.models import CVDocument, DocumentChunk, JobDescription
from app.services import ai_usage
from app.services.rag import embedder
from app.services.rag.chunking import Chunk, cv_chunks, job_chunks, source_hash

logger = logging.getLogger(__name__)

# Advisory lock namespace: ASCII "RAGX". The second key is the source.
_LOCK_NAMESPACE = 0x52414758

AI_FAILURES = {
    "ai_not_configured": (status.HTTP_503_SERVICE_UNAVAILABLE, "Document search is not configured on this server."),
    "ai_busy": (status.HTTP_503_SERVICE_UNAVAILABLE, "The AI service is busy. Please try again in a moment."),
    "ai_budget_reached": (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "AI features have reached their limit for now. Please try again later.",
    ),
    "provider_rate_limited": (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The AI service is busy. Please try again in a moment.",
    ),
    "provider_quota_exhausted": (status.HTTP_503_SERVICE_UNAVAILABLE, "The AI service is unavailable right now."),
    "provider_timeout": (status.HTTP_504_GATEWAY_TIMEOUT, "The AI service took too long. Please try again."),
    "deadline_exceeded": (status.HTTP_504_GATEWAY_TIMEOUT, "The AI service took too long. Please try again."),
}


def _lock(db: Session, key: int) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(func.pg_advisory_xact_lock(_LOCK_NAMESPACE, key)))


def _current_hash(db: Session, **owner) -> str | None:
    return db.scalar(select(DocumentChunk.source_hash).filter_by(**owner).limit(1))


def embed_or_raise(texts: list[str], *, user_id: int, db: Session, log_context: dict) -> list[list[float]]:
    """Count the request, then embed. Provider failures become a safe
    AppError; the counted request is kept (it may have been billed)."""
    ai_usage.reserve(db, user_id, "document_embedding")
    db.commit()
    try:
        with reserved_call_slot():
            return embedder.embed(texts)
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 - classified, never echoed
        reason = log_ai_failure(logger, "document_embedding", exc, **log_context)
        code, message = AI_FAILURES.get(
            reason, (status.HTTP_502_BAD_GATEWAY, "Document search failed. Please try again.")
        )
        raise AppError(message, status_code=code, code=reason) from None


def _replace(
    db: Session, chunks: list[Chunk], vectors: list[list[float]], digest: str, lock_key: int, owner: dict, extra: dict
) -> None:
    _lock(db, lock_key)
    db.execute(delete(DocumentChunk).filter_by(**owner))
    for index, ((item_ref, text), vector) in enumerate(zip(chunks, vectors, strict=True)):
        db.add(
            DocumentChunk(
                item_ref=item_ref,
                chunk_index=index,
                content=text,
                source_hash=digest,
                embedding_model=settings.OPENAI_EMBEDDING_MODEL,
                embedding=vector,
                **owner,
                **extra,
            )
        )
    db.commit()


def ensure_cv_indexed(db: Session, cv: CVDocument, *, user_id: int) -> int:
    """Index a candidate-approved CV. Returns the number of chunks."""
    if cv.review_status != "approved" or not cv.approved_data:
        raise ValueError("Only an approved CV can be indexed.")
    chunks = cv_chunks(cv.approved_data)
    digest = source_hash(chunks, settings.OPENAI_EMBEDDING_MODEL)
    owner = {"source_type": "cv", "cv_document_id": cv.id}
    if _current_hash(db, **owner) == digest or not chunks:
        return len(chunks)
    vectors = embed_or_raise([t for _, t in chunks], user_id=user_id, db=db, log_context={"cv_document_id": cv.id})
    _replace(db, chunks, vectors, digest, cv.id, owner, {"candidate_id": cv.candidate_id})
    return len(chunks)


def ensure_job_indexed(db: Session, job: JobDescription, *, user_id: int) -> int:
    chunks = job_chunks(job)
    digest = source_hash(chunks, settings.OPENAI_EMBEDDING_MODEL)
    owner = {"source_type": "job", "job_description_id": job.id}
    if _current_hash(db, **owner) == digest or not chunks:
        return len(chunks)
    vectors = embed_or_raise([t for _, t in chunks], user_id=user_id, db=db, log_context={"job_description_id": job.id})
    # Negative keys keep job locks apart from CV locks.
    _replace(db, chunks, vectors, digest, -job.id, owner, {"organization_id": job.organization_id})
    return len(chunks)


def drop_stale_cv_chunks(db: Session, cv: CVDocument) -> None:
    """Remove a CV's chunks once it is no longer approved."""
    if cv.review_status != "approved":
        db.execute(delete(DocumentChunk).where(DocumentChunk.cv_document_id == cv.id))
