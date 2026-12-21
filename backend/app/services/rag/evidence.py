"""Candidate-to-job evidence: for each job requirement, the CV items that
support it, found by vector similarity. Retrieval only: no text is
generated, so nothing can be invented. A requirement with no CV item
above RAG_EVIDENCE_MIN_SIMILARITY is reported as "no evidence found",
which the interface presents as a gap to check, not a verdict.
"""

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import CVDocument, JobDescription
from app.schemas.assistant import EvidenceItem, JobEvidence, RequirementEvidence
from app.services.rag.chunking import is_requirement
from app.services.rag.indexing import ensure_cv_indexed, ensure_job_indexed
from app.services.rag.labels import label_for
from app.services.rag.retrieval import cv_scope, job_scope, search, stored_vectors

EVIDENCE_PER_REQUIREMENT = 3
KINDS = {
    "required_skills": "required_skill",
    "preferred_skills": "preferred_skill",
    "qualifications": "qualification",
    "experience_requirement": "experience",
}


def job_evidence(db: Session, cv: CVDocument, job: JobDescription, *, user_id: int) -> JobEvidence:
    """The caller has authorised access to this CV and this job."""
    ensure_cv_indexed(db, cv, user_id=user_id)
    ensure_job_indexed(db, job, user_id=user_id)

    scope = cv_scope(cv.id, cv.candidate_id)
    requirements = []
    for item_ref, text, vector in stored_vectors(db, job_scope(job.id)):
        if not is_requirement(item_ref):
            continue
        hits = search(
            db, vector, scope, limit=EVIDENCE_PER_REQUIREMENT, min_similarity=settings.RAG_EVIDENCE_MIN_SIMILARITY
        )
        requirements.append(
            RequirementEvidence(
                requirement=text,
                kind=KINDS[item_ref.split("[", 1)[0]],
                supported=bool(hits),
                evidence=[
                    EvidenceItem(
                        reference=h.item_ref,
                        label=label_for(h.item_ref),
                        text=h.content,
                        similarity=round(h.similarity, 3),
                    )
                    for h in hits
                ],
            )
        )
    return JobEvidence(
        job_id=job.id,
        job_title=job.job_title,
        cv_document_id=cv.id,
        supported=sum(r.supported for r in requirements),
        total=len(requirements),
        requirements=requirements,
    )
