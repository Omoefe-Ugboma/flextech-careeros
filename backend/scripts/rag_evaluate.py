"""Evaluate retrieval and grounded answers on a labelled synthetic set.

    python -m scripts.rag_evaluate            # deterministic local embedder, no network
    python -m scripts.rag_evaluate --live     # OpenAI embeddings (+ answers with --answers)

Runs entirely in an in-memory SQLite database through the production
indexing and retrieval code. Reports:
* retrieval: hit rate@k and mean reciprocal rank of the labelled CV
  item for each answerable question, and the share of unanswerable
  questions for which nothing passes the threshold;
* evidence: accuracy of "evidence found" / "no evidence found" per
  labelled job requirement;
* answers (--live --answers): grounded rate on answerable questions,
  refusal rate on unanswerable ones, and citation validity.
Synthetic data only; nothing is printed but metrics.
"""

import argparse
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

CV = {
    "professional_headline": "Backend engineer",
    "professional_summary": "Builds reliable Python services for fintech teams.",
    "skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
    "work_experience": [
        {
            "job_title": "Software Engineer",
            "company": "Northwind",
            "start_date": "2021",
            "end_date": "2024",
            "responsibilities": [
                "Built FastAPI services for card payments",
                "Ran PostgreSQL schema migrations",
                "Mentored two junior developers",
            ],
        }
    ],
    "education": [{"qualification": "BSc", "field_of_study": "Computer Science", "institution": "Example University"}],
    "certifications": [{"name": "AWS Certified Developer", "issuing_organization": "Amazon Web Services"}],
    "projects": [{"name": "Ledger", "description": "Double-entry bookkeeping library", "technologies": ["Python"]}],
}

# (question, the CV item label that answers it, or None if unanswerable)
QUESTIONS = [
    ("Have I used Python?", "skills[0]"),
    ("Which databases have I worked with?", "skills[2]"),
    ("Have I built payment systems?", "work_experience[0].responsibilities[0]"),
    ("Do I have any cloud certifications?", "certifications[0]"),
    ("Have I mentored anyone?", "work_experience[0].responsibilities[2]"),
    ("What did I study at university?", "education[0]"),
    ("Do I know containers?", "skills[3]"),
    ("What is my favourite food?", None),
    ("Have I won an Olympic medal?", None),
    ("Do I speak Japanese?", None),
]

# (requirement, whether the CV supports it)
REQUIREMENTS = {
    "required_skills": [("Python", True), ("PostgreSQL", True), ("Kubernetes", False), ("Docker", True)],
    "preferred_skills": [("React", False), ("FastAPI", True)],
    "qualifications": [("Computer Science degree", True), ("PhD in Physics", False)],
}


def build(live: bool):
    import app.models  # noqa: F401  (register every table)
    from app.core.database import Base
    from app.services.rag import embedder

    if not live:
        sys.path.insert(0, ".")
        from tests.rag_fakes import FakeEmbedder

        embedder.embed = FakeEmbedder()

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def seed(db):
    from app.models import Candidate, CVDocument, JobDescription
    from app.models.user import User

    user = User(email="eval@example.com", hashed_password="x", is_active=True, is_verified=True)
    db.add(user)
    db.flush()
    candidate = Candidate(user_id=user.id, full_name="Eval", email=user.email)
    db.add(candidate)
    db.flush()
    cv = CVDocument(
        candidate_id=candidate.id,
        is_active=True,
        original_filename="cv.pdf",
        stored_filename="cv.pdf",
        file_path="storage/cv.pdf",
        file_type="pdf",
        file_size=1,
        processing_status="processed",
        review_status="approved",
        approved_data=CV,
    )
    job = JobDescription(
        job_title="Backend Developer",
        original_description="Python services on cloud platforms. " * 3,
        processing_status="processed",
        visibility_status="published",
        extracted_data={k: [r for r, _ in v] for k, v in REQUIREMENTS.items()} | {"responsibilities": []},
    )
    db.add_all([cv, job])
    db.commit()
    return user, candidate, cv, job


def evaluate(live: bool, answers: bool) -> dict:
    from app.core.config import settings
    from app.services.rag import embedder
    from app.services.rag.evidence import job_evidence
    from app.services.rag.indexing import ensure_cv_indexed
    from app.services.rag.retrieval import cv_scope, search

    db = build(live)
    user, candidate, cv, job = seed(db)
    ensure_cv_indexed(db, cv, user_id=user.id)
    scope = cv_scope(cv.id, candidate.id)
    k = settings.RAG_TOP_K

    hits_at_k, reciprocal, refused = [], [], []
    for question, expected in QUESTIONS:
        [vector] = embedder.embed([question])
        ranked = [h.item_ref for h in search(db, vector, scope, limit=k)]
        if expected is None:
            refused.append(not ranked)
        else:
            hits_at_k.append(expected in ranked)
            reciprocal.append(1 / (ranked.index(expected) + 1) if expected in ranked else 0.0)

    evidence = job_evidence(db, cv, job, user_id=user.id)
    truth = {r: ok for items in REQUIREMENTS.values() for r, ok in items}
    correct = [item.supported == truth[item.requirement] for item in evidence.requirements]

    report = {
        "embedder": settings.OPENAI_EMBEDDING_MODEL if live else "deterministic-local",
        "question_threshold": settings.RAG_MIN_SIMILARITY,
        "evidence_threshold": settings.RAG_EVIDENCE_MIN_SIMILARITY,
        f"retrieval_hit_rate@{k}": round(sum(hits_at_k) / len(hits_at_k), 3),
        "retrieval_mrr": round(sum(reciprocal) / len(reciprocal), 3),
        "unanswerable_with_no_retrieval": round(sum(refused) / len(refused), 3),
        "evidence_accuracy": round(sum(correct) / len(correct), 3),
        "evidence_errors": [
            item.requirement for item, ok in zip(evidence.requirements, correct, strict=True) if not ok
        ],
    }

    if answers:
        from app.services.rag.answering import ask
        from app.services.rag.retrieval import stored_vectors

        stored = {(ref, text) for ref, text, _ in stored_vectors(db, scope)}
        grounded, declined, valid = [], [], []
        for question, expected in QUESTIONS:
            result = ask(db, candidate, cv, question, user_id=user.id)
            # Every citation is a stored item of this candidate's CV.
            valid.append(all((s.reference, s.text) in stored for s in result.sources))
            (declined if expected is None else grounded).append(
                (not result.grounded) if expected is None else result.grounded
            )
        report |= {
            "answers_grounded_when_answerable": round(sum(grounded) / len(grounded), 3),
            "answers_declined_when_unanswerable": round(sum(declined) / len(declined), 3),
            "citations_valid": round(sum(valid) / len(valid), 3),
        }
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="use OpenAI embeddings")
    parser.add_argument("--answers", action="store_true", help="also evaluate generated answers (needs --live)")
    args = parser.parse_args(argv)
    if args.answers and not args.live:
        parser.error("--answers needs --live")
    for key, value in evaluate(args.live, args.answers).items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
