"""Deterministic, offline stand-in for the OpenAI client.

Used only by the browser acceptance suite (``AI_PROVIDER=fake``, which
settings refuse unless ``APP_ENV=test``). It implements the two calls
the application makes, ``responses.parse`` and ``embeddings.create``,
and returns outputs derived from the request text alone, so a journey
gives the same result every run and nothing is sent or billed.

Synthetic CVs and jobs use plain "Label: value" lines that this module
reads (see e2e/fixtures/ and scripts/seed_e2e.py):

    Name: Casey Candidate
    Headline: Backend engineer
    Skills: Python, FastAPI, PostgreSQL
    Experience: Software Engineer | Northwind Synthetic | 2021 | 2024 | Built APIs; Ran migrations
    Education: BSc | Computer Science | Example University

    Required skills: Python, SQL
    Preferred skills: Docker
    Responsibilities: Build services; Review code

Failure injection for retry tests: a text containing ``[[fail-ai:N]]``
fails its first N provider calls with a connection error (counted per
exact text, in this process), then succeeds. The random boundary that
isolates a document (services/ai_safety.py) differs on every request, so
it is left out of the count's key.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from types import SimpleNamespace
from typing import Any

import openai

from app.models.vector_type import EMBEDDING_DIMENSIONS

_FAIL_MARKER = re.compile(r"\[\[fail-ai:(\d+)\]\]")
_BOUNDARY = re.compile(r"<<(BEGIN|END)-[0-9a-f]{16}>>")
_failures: dict[str, int] = {}
_lock = threading.Lock()

STOPWORDS = frozenset(
    "a an and are as at be by did do does for from have has i in is it my of on or the to was were what which "
    "with you your me am this that".split()
)


def _maybe_fail(text: str) -> None:
    match = _FAIL_MARKER.search(text)
    if not match:
        return
    key = hashlib.sha256(_BOUNDARY.sub(r"<<\1>>", text).encode()).hexdigest()
    with _lock:
        used = _failures.get(key, 0)
        if used < int(match.group(1)):
            _failures[key] = used + 1
            raise openai.APIConnectionError(request=None)  # type: ignore[arg-type]


def embed_one(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in re.findall(r"[a-z0-9+#]+", text.lower()):
        if word in STOPWORDS:
            continue
        digest = hashlib.sha256(word.encode()).digest()
        vector[int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS] += 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    if not norm:
        vector[0] = 1.0
        return vector
    return [x / norm for x in vector]


def _field(text: str, label: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else None


def _fields(text: str, label: str) -> list[str]:
    return [
        m.group(1).strip()
        for m in re.finditer(rf"^\s*{re.escape(label)}\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    ]


def _split(value: str | None, sep: str = ",") -> list[str]:
    return [part.strip() for part in (value or "").split(sep) if part.strip()]


def _user_text(messages: list[dict[str, str]]) -> str:
    return "\n".join(m.get("content", "") for m in messages if m.get("role") == "user")


def _cv(text: str, model: type) -> Any:
    experience = []
    for line in _fields(text, "Experience"):
        parts = [p.strip() for p in line.split("|")]
        parts += [""] * (5 - len(parts))
        experience.append(
            {
                "job_title": parts[0] or None,
                "company": parts[1] or None,
                "start_date": parts[2] or None,
                "end_date": parts[3] or None,
                "responsibilities": _split(parts[4], ";"),
            }
        )
    education = []
    for line in _fields(text, "Education"):
        parts = [p.strip() for p in line.split("|")]
        parts += [""] * (3 - len(parts))
        education.append(
            {"qualification": parts[0] or None, "field_of_study": parts[1] or None, "institution": parts[2] or None}
        )
    return model.model_validate(
        {
            "full_name": _field(text, "Name"),
            "email": _field(text, "Email"),
            "location": _field(text, "Location"),
            "professional_headline": _field(text, "Headline"),
            "professional_summary": _field(text, "Summary"),
            "skills": _split(_field(text, "Skills")),
            "work_experience": experience,
            "education": education,
            "certifications": [{"name": c} for c in _split(_field(text, "Certifications"))],
        }
    )


def _job(text: str, model: type) -> Any:
    return model.model_validate(
        {
            "required_skills": _split(_field(text, "Required skills")),
            "preferred_skills": _split(_field(text, "Preferred skills")),
            "responsibilities": _split(_field(text, "Responsibilities"), ";"),
            "qualifications": _split(_field(text, "Qualifications"), ";"),
            "experience_requirement": _field(text, "Experience required"),
            "employment_type": (_field(text, "Employment type") or "full-time").lower(),
        }
    )


def _json_payload(text: str) -> dict[str, Any]:
    start = text.find("{")
    try:
        return json.loads(text[start:]) if start >= 0 else {}
    except ValueError:
        return {}


def _application(text: str, model: type) -> Any:
    payload = _json_payload(text)
    job = payload.get("job") or {}
    title = job.get("job_title") or job.get("title") or "this role"
    letter = (
        f"Dear hiring team,\n\nI am applying for the {title} position. My approved CV shows experience "
        "that matches the role's main requirements, and I would welcome the chance to discuss it.\n\n"
        "Kind regards"
    )
    return model.model_validate({"cover_letter": letter, "fit_points": []})


def _interview(text: str, model: type) -> Any:
    payload = _json_payload(text)
    job = payload.get("job") or {}
    requirements = [str(r.get("text", "")) for r in job.get("requirements") or [] if isinstance(r, dict)]
    skills = [r for r in requirements if r][:3] or ["the role"]
    questions = [
        {
            "category": "technical",
            "question": f"Describe a project where you used {skill}.",
            "rationale": f"The job lists {skill} as a requirement.",
            "answer_structure": ["Situation", "Task", "Action", "Result"],
            "cv_evidence_ids": [],
        }
        for skill in skills
    ]
    questions.append(
        {
            "category": "behavioural",
            "question": "Tell us about a time you handled a difficult deadline.",
            "rationale": "Delivery under pressure is part of the role.",
            "answer_structure": ["Situation", "Action", "Result"],
            "cv_evidence_ids": [],
        }
    )
    return model.model_validate({"questions": questions})


def _answer(text: str, model: type) -> Any:
    payload = _json_payload(text)
    question = str(payload.get("question", ""))
    words = {w for w in re.findall(r"[a-z0-9+#]+", question.lower()) if w not in STOPWORDS and len(w) > 2}
    matches = [
        s
        for s in payload.get("sources") or []
        if words & set(re.findall(r"[a-z0-9+#]+", str(s.get("text", "")).lower()))
    ]
    if not matches:
        return model.model_validate(
            {
                "answer": "Your approved CV does not mention this, so I cannot answer it.",
                "source_ids": [],
                "insufficient_evidence": True,
            }
        )
    best = matches[0]
    return model.model_validate(
        {
            "answer": f"Your CV says: {str(best.get('text', ''))[:200]}",
            "source_ids": [str(best.get("id"))],
            "insufficient_evidence": False,
        }
    )


_BUILDERS = {
    "CVExtraction": _cv,
    "JobDescriptionExtraction": _job,
    "ApplicationGenerationOutput": _application,
    "InterviewPreparationOutput": _interview,
    "GroundedAnswerOutput": _answer,
}


class _Responses:
    def parse(self, *, input: list[dict[str, str]], text_format: type, **_: Any) -> Any:
        text = _user_text(input)
        _maybe_fail(text)
        builder = _BUILDERS.get(text_format.__name__)
        if builder is None:
            raise ValueError(f"The fake AI has no output for {text_format.__name__}.")
        return SimpleNamespace(
            id="fake-response", status="completed", output_parsed=builder(text, text_format), usage=None
        )


class _Embeddings:
    def create(self, *, input: list[str], **_: Any) -> Any:
        for text in input:
            _maybe_fail(text)
        data = [SimpleNamespace(index=i, embedding=embed_one(t)) for i, t in enumerate(input)]
        return SimpleNamespace(data=data, usage=None)


class FakeOpenAI:
    def __init__(self) -> None:
        self.responses = _Responses()
        self.embeddings = _Embeddings()
