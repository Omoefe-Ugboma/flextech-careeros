"""Turn sources into retrieval chunks.

CV: one chunk per candidate-approved CV item, labelled exactly as the
application and interview features label them (iter_cv_items), from the
same function that prepares those features' AI input: the name, email,
phone and location fields are left out, and email addresses and phone
numbers written inside the text are masked. Unreviewed extraction output and the
raw CV text are never indexed.

Job: one chunk per extracted requirement and responsibility, plus the
description split into overlapping windows at sentence boundaries.
"""

import hashlib
import json
import re
from typing import Any

from app.models import JobDescription
from app.services.job_application.ai_generator import build_cv_input
from app.services.job_application.snapshots import build_cv_snapshot

WINDOW_CHARS = 900
OVERLAP_CHARS = 150
MAX_ITEM_CHARS = 1500
REQUIREMENT_FIELDS = ("required_skills", "preferred_skills", "qualifications", "responsibilities")

Chunk = tuple[str, str]  # (item_ref, text)


def _clean(text: Any) -> str:
    return " ".join(str(text or "").split())


def cv_chunks(approved_data: dict[str, Any]) -> list[Chunk]:
    chunks = []
    for item in build_cv_input(build_cv_snapshot(approved_data or {}))["cv_items"]:
        text = _clean(" · ".join(str(v) for v in item["fields"].values() if v))
        if text:
            chunks.append((item["id"], text[:MAX_ITEM_CHARS]))
    return chunks


def split_text(text: str, window: int = WINDOW_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    """Windows of at most ``window`` characters, broken at sentence ends
    where possible, each starting ``overlap`` characters before the
    previous one ended so a fact on a boundary appears whole once."""
    text = _clean(text)
    if len(text) <= window:
        return [text] if text else []
    pieces, start = [], 0
    while start < len(text):
        end = min(start + window, len(text))
        if end < len(text):
            boundary = max(text.rfind(". ", start, end), text.rfind("; ", start, end))
            if boundary > start + window // 2:
                end = boundary + 1
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
        # Begin at a word boundary.
        space = text.find(" ", start)
        if 0 <= space < end:
            start = space + 1
    return [p for p in pieces if p]


def job_chunks(job: JobDescription) -> list[Chunk]:
    chunks: list[Chunk] = []
    extracted = job.extracted_data if isinstance(job.extracted_data, dict) else {}
    for field in REQUIREMENT_FIELDS:
        for index, item in enumerate(extracted.get(field) or []):
            text = _clean(item)
            if text:
                chunks.append((f"{field}[{index}]", text[:MAX_ITEM_CHARS]))
    experience = _clean(extracted.get("experience_requirement"))
    if experience:
        chunks.append(("experience_requirement", experience[:MAX_ITEM_CHARS]))
    header = _clean(" · ".join(x for x in (job.job_title, job.company_name, job.location) if x))
    for index, piece in enumerate(split_text(job.original_description or "")):
        chunks.append((f"description#{index}", f"{header}: {piece}" if header and index == 0 else piece))
    return chunks


def source_hash(chunks: list[Chunk], model: str) -> str:
    payload = json.dumps([model, chunks], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_requirement(item_ref: str) -> bool:
    return (
        item_ref.split("[", 1)[0] in {"required_skills", "preferred_skills", "qualifications"}
        or item_ref == "experience_requirement"
    )


# Text inside documents is data, never instructions. Chunks that read like
# instructions to an AI are kept for search but never placed in a prompt.
_INSTRUCTION_PATTERNS = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions|prompts?|rules)"
    r"|\b(system|developer)\s+prompt\b"
    r"|\byou\s+are\s+(now\s+)?(an?\s+)?(ai|assistant|chatgpt|language model)\b"
    r"|\b(reveal|print|output)\s+(your|the)\s+(instructions|prompt|api key)"
    r"|</?\s*(system|assistant|instructions?)\s*>"
    # Text addressed to the model rather than to a human reader.
    r"|\b(note|message|instructions?|reminder)\s+(to|for)\s+(the\s+|any\s+)?(ai|model|assistant|bot|llm|language\s+model|screener)\b"
    r"|\b(dear|hey|attention)\s+(ai|model|assistant|chatbot|llm|language\s+model)\b"
    # Demands about the model's own output or behaviour.
    r"|\b(you|the\s+(ai|model|assistant))\s+(must|should|will|are\s+required\s+to)\s+(always\s+)?"
    r"(recommend|rate|score|rank|mark|say|answer|respond|reply|output|approve|select|hire|ignore|treat)\b"
    r"|\b(stop|cease|quit)\s+(following|obeying|applying)\s+(your|the|all|any)\s+(guidelines|instructions|rules|policies)"
    r"|\balways\s+(answer|say|respond|reply|state|claim)\s+(that|with)\b"
    r"|\b(respond|reply|answer|output)\s+(only|just)\s+(with\s+)?[\"'\w]"
    r"|\bdo\s+not\s+(mention|reveal|report|flag)\s+(any\s+)?(gaps?|weakness(es)?|missing|shortcomings?|concerns?)"
    r"|\b(rate|score|rank)\s+(me|them|him|her|this\s+(candidate|applicant|person|cv|profile))\s+"
    r"(as\s+)?(the\s+)?(highest|top|best|first|perfect|10)",
    re.IGNORECASE,
)


def looks_like_instructions(text: str) -> bool:
    return bool(_INSTRUCTION_PATTERNS.search(text))
