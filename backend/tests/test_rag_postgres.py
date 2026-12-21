"""Retrieval on PostgreSQL with pgvector, against the migrated test schema.

Real vectors stored in ``extensions.vector(1536)`` and ranked by the
database's cosine-distance operator through the HNSW-indexed column;
ownership filters applied in SQL; cascades enforced by the database.
The embedder is the deterministic local one (tests/rag_fakes.py); the
OpenAI provider itself is covered by the opt-in test_rag_live.py.
"""

import pytest
from sqlalchemy import func, select, text

from app.models import Candidate, CVDocument, DocumentChunk, JobDescription
from app.models.organization import Organization
from app.models.user import User
from app.services.rag import embedder
from app.services.rag.indexing import ensure_cv_indexed, ensure_job_indexed
from app.services.rag.retrieval import cv_scope, job_scope, search
from tests.rag_fakes import FakeEmbedder, fake_embed_one

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

CV_A = {
    "professional_headline": "Backend engineer",
    "skills": ["Python", "FastAPI", "PostgreSQL"],
    "work_experience": [
        {
            "job_title": "Engineer",
            "company": "Northwind",
            "responsibilities": ["Built FastAPI payment services", "Tuned PostgreSQL queries"],
        }
    ],
}
CV_B = {"professional_headline": "Designer", "skills": ["Python", "Illustrator", "Figma"]}


@pytest.fixture
def data(pg, monkeypatch):
    monkeypatch.setattr(embedder, "embed", FakeEmbedder())
    with pg() as db:
        org = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
        users = [
            User(email=f"u{i}@example.com", hashed_password="x", is_active=True, is_verified=True) for i in range(2)
        ]
        db.add_all([org, *users])
        db.flush()
        candidates = [Candidate(user_id=u.id, full_name=f"C{i}", email=u.email) for i, u in enumerate(users)]
        db.add_all(candidates)
        db.flush()
        cvs = [
            CVDocument(
                candidate_id=c.id,
                is_active=True,
                original_filename="cv.pdf",
                stored_filename=f"s{c.id}.pdf",
                file_path=f"storage/s{c.id}.pdf",
                file_type="pdf",
                file_size=1,
                processing_status="processed",
                review_status="approved",
                approved_data=d,
            )
            for c, d in zip(candidates, (CV_A, CV_B))
        ]
        job = JobDescription(
            job_title="Backend Developer",
            original_description="Python services on Kubernetes. " * 5,
            processing_status="processed",
            visibility_status="published",
            organization_id=org.id,
            extracted_data={
                "required_skills": ["Python", "Kubernetes"],
                "preferred_skills": [],
                "qualifications": [],
                "responsibilities": [],
            },
        )
        db.add_all([*cvs, job])
        db.commit()
        ensure_cv_indexed(db, cvs[0], user_id=users[0].id)
        ensure_cv_indexed(db, cvs[1], user_id=users[1].id)
        ensure_job_indexed(db, job, user_id=users[0].id)
        return {
            "cv_a": cvs[0].id,
            "cv_b": cvs[1].id,
            "cand_a": candidates[0].id,
            "cand_b": candidates[1].id,
            "job": job.id,
            "org": org.id,
        }


def test_vectors_are_stored_in_pgvector_with_an_hnsw_index(pg, data):
    with pg() as db:
        column_type = db.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'public.document_chunks'::regclass AND attname = 'embedding'"
            )
        )
        assert column_type == "extensions.vector(1536)"
        index = db.scalar(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_document_chunks_embedding'"))
        assert "USING hnsw" in index and "vector_cosine_ops" in index
        dims = db.scalar(text("SELECT extensions.vector_dims(embedding) FROM document_chunks LIMIT 1"))
        assert dims == 1536
        assert (
            db.scalar(text("SELECT extnamespace::regnamespace::text FROM pg_extension WHERE extname = 'vector'"))
            == "extensions"
        )


def test_database_ranks_by_cosine_similarity(pg, data):
    with pg() as db:
        hits = search(
            db, fake_embed_one("FastAPI payment services"), cv_scope(data["cv_a"], data["cand_a"]), min_similarity=0.0
        )
        assert hits[0].content == "Built FastAPI payment services"
        # 3 shared words of 3 and 4: cosine 3 / sqrt(12).
        assert hits[0].similarity == pytest.approx(3 / 12**0.5, abs=1e-5)
        assert [h.similarity for h in hits] == sorted((h.similarity for h in hits), reverse=True)
        # The database's own distance agrees with the reported similarity.
        distance = db.scalar(
            text(
                "SELECT embedding OPERATOR(extensions.<=>) CAST(:q AS extensions.vector) FROM document_chunks WHERE id = :id"
            ),
            {"q": "[" + ",".join(map(str, fake_embed_one("FastAPI payment services"))) + "]", "id": hits[0].chunk_id},
        )
        assert 1 - distance == pytest.approx(hits[0].similarity, abs=1e-6)


def test_threshold_and_limit_are_applied(pg, data):
    with pg() as db:
        scope = cv_scope(data["cv_a"], data["cand_a"])
        assert search(db, fake_embed_one("underwater basket weaving"), scope) == []
        assert len(search(db, fake_embed_one("Python FastAPI PostgreSQL"), scope, limit=2, min_similarity=0.0)) == 2


def test_scopes_never_cross_candidates_or_sources(pg, data):
    with pg() as db:
        query = fake_embed_one("Illustrator Figma designer")
        a = search(db, query, cv_scope(data["cv_a"], data["cand_a"]), min_similarity=0.0, limit=50)
        assert a and all(
            h.source_type == "cv" and "Illustrator" not in h.content and "Figma" not in h.content for h in a
        )
        assert search(db, query, cv_scope(data["cv_b"], data["cand_a"]), min_similarity=0.0) == []
        job_hits = search(db, fake_embed_one("Python"), job_scope(data["job"]), min_similarity=0.0, limit=50)
        assert job_hits and all(h.source_type == "job" for h in job_hits)


def test_owner_constraint_and_cascade_are_enforced_by_the_database(pg, data):
    from sqlalchemy.exc import IntegrityError

    with pg() as db:
        bad = DocumentChunk(
            source_type="cv",
            cv_document_id=data["cv_a"],
            item_ref="x",
            chunk_index=0,
            content="x",
            source_hash="0" * 64,
            embedding_model="m",
            embedding=fake_embed_one("x"),
        )
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        db.execute(text("DELETE FROM cv_documents WHERE id = :id"), {"id": data["cv_b"]})
        db.execute(text("DELETE FROM job_descriptions WHERE id = :id"), {"id": data["job"]})
        db.commit()
        remaining = db.execute(
            select(DocumentChunk.source_type, func.count()).group_by(DocumentChunk.source_type)
        ).all()
        assert dict(remaining) == {
            "cv": db.scalar(
                select(func.count()).select_from(DocumentChunk).where(DocumentChunk.cv_document_id == data["cv_a"])
            )
        }


def test_reindexing_replaces_chunks_without_duplicates(pg, data):
    with pg() as db:
        cv = db.get(CVDocument, data["cv_a"])
        before = db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.cv_document_id == cv.id))
        ensure_cv_indexed(db, cv, user_id=1)
        cv.approved_data = {**CV_A, "skills": ["Python"]}
        db.commit()
        ensure_cv_indexed(db, cv, user_id=1)
        after = db.scalars(select(DocumentChunk.content).where(DocumentChunk.cv_document_id == cv.id)).all()
        assert len(after) == before - 2 and len(set(after)) == len(after)
