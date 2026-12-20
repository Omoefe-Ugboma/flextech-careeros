from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    question: str = Field(min_length=3)
    job_id: int | None = Field(default=None, gt=0)
    model_config = ConfigDict(extra="forbid")


class GroundedAnswerOutput(BaseModel):
    """What the model must return (structured output)."""

    answer: str
    source_ids: list[str]
    insufficient_evidence: bool


class Source(BaseModel):
    id: str
    kind: Literal["cv", "job"]
    label: str
    reference: str
    text: str
    similarity: float


class AskResponse(BaseModel):
    answer: str
    grounded: bool
    sources: list[Source]


class EvidenceItem(BaseModel):
    reference: str
    label: str
    text: str
    similarity: float


class RequirementEvidence(BaseModel):
    requirement: str
    kind: Literal["required_skill", "preferred_skill", "qualification", "experience"]
    supported: bool
    evidence: list[EvidenceItem]


class JobEvidence(BaseModel):
    job_id: int
    job_title: str
    cv_document_id: int
    supported: int
    total: int
    requirements: list[RequirementEvidence]
