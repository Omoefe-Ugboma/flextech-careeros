from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

QuestionCategory = Literal["technical", "behavioural", "system_design", "coding", "role_specific"]


# --- AI structured output (no limits here: enforced on validation) ---


class GeneratedQuestion(BaseModel):
    category: QuestionCategory
    question: str
    # Why the interviewer would ask it, tied to a job requirement.
    rationale: str
    # Suggested structure for the answer (e.g. STAR steps), not an answer.
    answer_structure: list[str]
    # Labels of the candidate's CV items the answer can draw on.
    cv_evidence_ids: list[str]


class InterviewPreparationOutput(BaseModel):
    questions: list[GeneratedQuestion]


# --- API ---


class InterviewPreparationCreate(BaseModel):
    job_description_id: int = Field(gt=0)


class PreparedQuestion(BaseModel):
    id: str
    category: QuestionCategory
    question: str
    rationale: str
    answer_structure: list[str]
    # CV evidence the answer can draw on: label and the CV text.
    evidence: list[dict[str, str]]


class PracticeAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(default="", max_length=6000)
    status: Literal["not_started", "practising", "ready"] = "not_started"


class InterviewPreparationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: str | None = Field(default=None, max_length=10000)
    answers: dict[str, PracticeAnswer] | None = None


class InterviewPreparationSummary(BaseModel):
    id: int
    job_description_id: int
    job_title: str
    company_name: str | None
    question_count: int
    ready_count: int
    created_at: datetime
    updated_at: datetime


class InterviewPreparationRead(InterviewPreparationSummary):
    questions: list[PreparedQuestion]
    answers: dict[str, PracticeAnswer]
    notes: str | None
