"""Similarity search inside an authorised scope.

A ``Scope`` names exactly which chunks may be searched: one CV of one
candidate, or one job. Scopes are built only by the callers that have
already checked ownership or consent (app/api/assistant.py), and every
query filters on all of a scope's ownership columns, so a search can
never return another candidate's or another organisation's text.

PostgreSQL: pgvector cosine distance (HNSW index), computed in SQL.
SQLite (unit tests): the same ranking computed in Python.
"""

import math
from dataclasses import dataclass

from sqlalchemy import Float, bindparam, cast, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import DocumentChunk
from app.models.vector_type import Vector


@dataclass(frozen=True)
class Scope:
    source_type: str
    cv_document_id: int | None = None
    candidate_id: int | None = None
    job_description_id: int | None = None

    def filters(self):
        conditions = [
            DocumentChunk.source_type == self.source_type,
            DocumentChunk.embedding_model == settings.OPENAI_EMBEDDING_MODEL,
        ]
        if self.source_type == "cv":
            if self.cv_document_id is None or self.candidate_id is None:
                raise ValueError("A CV scope needs both the CV and its candidate.")
            conditions += [
                DocumentChunk.cv_document_id == self.cv_document_id,
                DocumentChunk.candidate_id == self.candidate_id,
            ]
        elif self.source_type == "job":
            if self.job_description_id is None:
                raise ValueError("A job scope needs the job.")
            conditions.append(DocumentChunk.job_description_id == self.job_description_id)
        else:
            raise ValueError("Unknown scope.")
        return conditions


def cv_scope(cv_document_id: int, candidate_id: int) -> Scope:
    return Scope("cv", cv_document_id=cv_document_id, candidate_id=candidate_id)


def job_scope(job_description_id: int) -> Scope:
    return Scope("job", job_description_id=job_description_id)


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    item_ref: str
    content: str
    similarity: float
    source_type: str


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def search(
    db: Session, query: list[float], scope: Scope, *, limit: int | None = None, min_similarity: float | None = None
) -> list[Hit]:
    limit = limit or settings.RAG_TOP_K
    threshold = settings.RAG_MIN_SIMILARITY if min_similarity is None else min_similarity

    if db.get_bind().dialect.name == "postgresql":
        distance = DocumentChunk.embedding.op("OPERATOR(extensions.<=>)", return_type=Float())(
            cast(bindparam("query", query, type_=Vector()), Vector())
        )
        rows = db.execute(
            select(DocumentChunk, distance.label("distance")).where(*scope.filters()).order_by(distance).limit(limit)
        ).all()
        hits = [Hit(c.id, c.item_ref, c.content, 1.0 - float(d), c.source_type) for c, d in rows]
    else:
        chunks = db.scalars(select(DocumentChunk).where(*scope.filters())).all()
        ranked = sorted(((_cosine(query, c.embedding), c) for c in chunks), key=lambda pair: -pair[0])[:limit]
        hits = [Hit(c.id, c.item_ref, c.content, s, c.source_type) for s, c in ranked]

    return [h for h in hits if h.similarity >= threshold]


def stored_vectors(db: Session, scope: Scope) -> list[tuple[str, str, list[float]]]:
    """(item_ref, content, embedding) for every chunk in the scope."""
    return [
        (c.item_ref, c.content, c.embedding)
        for c in db.scalars(select(DocumentChunk).where(*scope.filters()).order_by(DocumentChunk.chunk_index))
    ]
