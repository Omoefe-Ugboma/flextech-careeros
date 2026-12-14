"""
Structured output the AI returns when preparing application content.

Deliberately no length or count limits here: a response that breaks a
limit would otherwise fail as a whole. The limits are enforced when
the output is checked (app.services.job_application.evidence), which
drops what cannot be verified and keeps the rest.
"""

from pydantic import BaseModel


class EvidenceReference(BaseModel):
    # The label of one CV item, exactly as given in the input.
    source_id: str
    # A short exact quote from that item.
    quote: str


class GeneratedFitPoint(BaseModel):
    statement: str
    # The label of one job requirement, exactly as given in the input.
    requirement_id: str
    evidence: list[EvidenceReference]


class ApplicationGenerationOutput(BaseModel):
    cover_letter: str
    fit_points: list[GeneratedFitPoint]
