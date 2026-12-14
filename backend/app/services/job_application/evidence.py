"""
Checking AI-generated application content against the stored snapshots.

The AI is given labelled CV items and labelled job requirements. Each
fit point it returns must cite one requirement label and at least one
CV label with a short quote. Here every reference is checked against
the application's stored, unmasked snapshots:

* the requirement label must exist in the job snapshot; the saved
  requirement text is copied from the snapshot, never from the AI;
* each evidence label must exist in the CV snapshot, and its quote
  must appear, as whole words (ignoring case and spacing), within one
  field of exactly that item, and contain at least one whole word of
  MIN_WORD_LENGTH or more characters.

Evidence that fails is dropped; a fit point left without evidence is
dropped. Text the AI saw masked (for example "[email removed]") does
not occur in the stored snapshot, so a quote containing it can never
pass. At most MAX_FIT_POINTS points are kept.

These checks prove that each quote really is in the cited CV entry.
They do not prove that the quote supports the statement: a statement
can still overstate or misread its evidence. That is for the candidate
to judge, so the review screen (milestone 3) must show every fit-point
statement beside its evidence.

The cover letter and fit-point statements are free text and cannot be
checked against the CV. They are checked for what must never be saved:
the AI input's mask markers, template placeholders ("[Your Name]",
"{{company}}"), email addresses and phone numbers. A cover letter that
contains any of these is rejected as a whole (the generation fails); a
fit point whose statement does is dropped. Text is never removed from
inside either.

Pure functions: no database, no AI, no logging of content.
"""

import re
from collections.abc import Iterator
from typing import Any

from app.integrations.openai_client import InvalidAIResponseError
from app.schemas.application_generation import ApplicationGenerationOutput
from app.services.job_application.contact_details import (
    EMAIL_MASK,
    PHONE_MASK,
    contains_email,
    contains_phone,
)


MAX_FIT_POINTS = 5
MAX_STATEMENT_LENGTH = 500
MAX_COVER_LETTER_LENGTH = 5000
MIN_WORD_LENGTH = 4

# Square-bracketed text ("[Your Name]", "[email removed]") or double
# braces ("{{company}}").
BRACKET_PLACEHOLDER = re.compile(r"\[[^\[\]\n]{1,80}\]")
BRACE_PLACEHOLDER = re.compile(r"\{\{[^{}\n]{0,80}\}\}")


class GeneratedContentRejectedError(InvalidAIResponseError):
    """Generated text that must not be saved. The message is fixed and
    ``category`` is one of a fixed set, so both are safe to log."""

    def __init__(self, category: str):
        super().__init__("The generated content contains text that cannot be saved.")
        self.category = category


def unsavable_text_category(text: str) -> str | None:
    """Why ``text`` must not be saved, or None. Checked in a fixed
    order; the category names never include the text."""

    if EMAIL_MASK in text or PHONE_MASK in text:
        return "mask_placeholder"
    if BRACKET_PLACEHOLDER.search(text):
        return "bracket_placeholder"
    if BRACE_PLACEHOLDER.search(text):
        return "brace_placeholder"
    if contains_email(text):
        return "email_address"
    if contains_phone(text):
        return "phone_number"
    return None

# Fields of each CV entry that can be quoted as evidence. Locations
# are never included (they are not in the snapshot either).
ENTRY_FIELDS = {
    "education": ("qualification", "field_of_study", "institution", "start_date", "end_date"),
    "work_experience": ("job_title", "company", "start_date", "end_date"),
    "projects": ("name", "description"),
    "certifications": ("name", "issuing_organization", "date_obtained"),
}

# Job requirements that a fit point can address.
REQUIREMENT_LISTS = (
    "required_skills",
    "preferred_skills",
    "qualifications",
    "responsibilities",
)


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def iter_cv_items(cv_snapshot: dict[str, Any]) -> Iterator[tuple[str, dict[str, str]]]:
    """Yield ``(label, {field: text})`` for every quotable CV item.

    The single source of the CV labels: the AI input is built from the
    same items, so the labels it sees are exactly the ones checked."""

    for field in ("professional_headline", "professional_summary"):
        text = _text(cv_snapshot.get(field))
        if text:
            yield field, {"text": text}

    for index, skill in enumerate(cv_snapshot.get("skills") or []):
        text = _text(skill)
        if text:
            yield f"skills[{index}]", {"text": text}

    for section, fields in ENTRY_FIELDS.items():
        for index, entry in enumerate(cv_snapshot.get(section) or []):
            if not isinstance(entry, dict):
                continue

            label = f"{section}[{index}]"
            values = {
                name: entry[name] for name in fields if _text(entry.get(name))
            }

            if section == "projects":
                technologies = [
                    item for item in entry.get("technologies") or [] if _text(item)
                ]
                if technologies:
                    values["technologies"] = ", ".join(technologies)

            if values:
                yield label, values

            if section == "work_experience":
                for item_index, item in enumerate(entry.get("responsibilities") or []):
                    text = _text(item)
                    if text:
                        yield f"{label}.responsibilities[{item_index}]", {"text": text}


def iter_job_requirements(job_snapshot: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield ``(label, text)`` for every requirement in the job snapshot."""

    extracted = job_snapshot.get("extracted_data") or {}

    for name in REQUIREMENT_LISTS:
        for index, item in enumerate(extracted.get(name) or []):
            text = _text(item)
            if text:
                yield f"{name}[{index}]", text

    experience = _text(extracted.get("experience_requirement"))
    if experience:
        yield "experience_requirement", experience


def normalize(text: str) -> str:
    """Case- and spacing-insensitive form used for quote matching."""

    return " ".join(text.split()).casefold()


def _quote_is_supported(quote: str, fields: dict[str, str]) -> bool:
    needle = normalize(quote)

    # At least one real word: "vel", "Dev" or "a" prove nothing.
    if not any(len(word) >= MIN_WORD_LENGTH for word in re.findall(r"\w+", needle)):
        return False

    # Whole words only: the quote may not start or end inside a word.
    pattern = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)")

    # Within one field only: a quote may not join two fields together.
    return any(pattern.search(normalize(value)) for value in fields.values())


def _shorten(statement: str) -> str:
    if len(statement) <= MAX_STATEMENT_LENGTH:
        return statement

    cut = statement[:MAX_STATEMENT_LENGTH]
    # Prefer ending at a word boundary.
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip()


def stored_fit_point_problem(
    point: Any,
    cv_items: dict[str, dict[str, str]],
    requirements: dict[str, str],
) -> str | None:
    """
    Check a fit point as saved by validate_generation against the
    snapshots again, by the same rules. Return None if it still passes,
    or a category for logging (never text): "malformed", "statement",
    "requirement" or "evidence".

    Used before saved content is changed or approved (milestone 3), so
    content that was altered after it was checked is never accepted.
    """

    if not isinstance(point, dict) or not isinstance(point.get("id"), str):
        return "malformed"

    statement = point.get("text")
    if (
        not isinstance(statement, str)
        or not statement.strip()
        or len(statement) > MAX_STATEMENT_LENGTH
        or unsavable_text_category(statement) is not None
    ):
        return "statement"

    requirement = point.get("requirement")
    if (
        not isinstance(requirement, dict)
        or not isinstance(requirement.get("id"), str)
        or requirements.get(requirement["id"]) is None
        or requirement.get("text") != requirements[requirement["id"]]
    ):
        return "requirement"

    evidence = point.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        return "evidence"

    for reference in evidence:
        if not isinstance(reference, dict):
            return "evidence"

        source_id = reference.get("source_id")
        quote = reference.get("quote")
        fields = cv_items.get(source_id) if isinstance(source_id, str) else None

        if fields is None or not isinstance(quote, str) or not _quote_is_supported(quote, fields):
            return "evidence"

    return None


def stored_content_problem(
    content: Any,
    cv_snapshot: Any,
    job_snapshot: Any,
) -> str | None:
    """
    Check saved content as a whole against the snapshots, by the rules
    it was saved under: the cover letter (non-empty, at most
    MAX_COVER_LETTER_LENGTH, nothing unsavable), at most MAX_FIT_POINTS
    fit points with distinct IDs, and every fit point by
    stored_fit_point_problem. Return None, or a category for logging
    (never text). Used before approval (milestone 3).
    """

    if not isinstance(content, dict):
        return "malformed"

    cover_letter = content.get("cover_letter")
    if (
        not isinstance(cover_letter, str)
        or not cover_letter.strip()
        or len(cover_letter) > MAX_COVER_LETTER_LENGTH
        or unsavable_text_category(cover_letter) is not None
    ):
        return "cover_letter"

    fit_points = content.get("fit_points")
    if not isinstance(fit_points, list) or len(fit_points) > MAX_FIT_POINTS:
        return "malformed"

    ids = [point.get("id") for point in fit_points if isinstance(point, dict)]
    if len(ids) != len(fit_points) or len(set(map(str, ids))) != len(ids):
        return "malformed"

    try:
        cv_items = dict(iter_cv_items(cv_snapshot))
        requirements = dict(iter_job_requirements(job_snapshot))
    except (TypeError, AttributeError):
        return "malformed_snapshot"

    for point in fit_points:
        problem = stored_fit_point_problem(point, cv_items, requirements)
        if problem is not None:
            return problem

    return None


def validate_generation(
    output: ApplicationGenerationOutput,
    cv_snapshot: dict[str, Any],
    job_snapshot: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, int]]:
    """
    Return ``(content, counts)``: the content to save, built only from
    verified references, and counts for logging (never text).

    Raises InvalidAIResponseError (fixed message) if the cover letter
    is empty or too long.
    """

    cover_letter = output.cover_letter.strip()

    if not cover_letter or len(cover_letter) > MAX_COVER_LETTER_LENGTH:
        raise InvalidAIResponseError(
            "The generated cover letter is empty or too long."
        )

    category = unsavable_text_category(cover_letter)
    if category is not None:
        raise GeneratedContentRejectedError(category)

    cv_items = dict(iter_cv_items(cv_snapshot))
    requirements = dict(iter_job_requirements(job_snapshot))

    fit_points: list[dict[str, Any]] = []
    seen: set[tuple[str, frozenset]] = set()
    dropped_points = 0
    dropped_evidence = 0
    rejected_statements = 0

    for point in output.fit_points:
        if len(fit_points) == MAX_FIT_POINTS:
            dropped_points += 1
            continue

        requirement_text = requirements.get(point.requirement_id)

        # Checked in full, before any shortening.
        if unsavable_text_category(point.statement) is not None:
            rejected_statements += 1
            dropped_points += 1
            continue

        statement = _shorten(point.statement.strip())

        evidence: list[dict[str, str]] = []
        evidence_keys: set[tuple[str, str]] = set()

        for reference in point.evidence:
            fields = cv_items.get(reference.source_id)
            quote = " ".join(reference.quote.split())
            key = (reference.source_id, normalize(quote))

            if fields is None or not _quote_is_supported(quote, fields) or key in evidence_keys:
                dropped_evidence += 1
                continue

            evidence_keys.add(key)
            evidence.append({"source_id": reference.source_id, "quote": quote})

        identity = (point.requirement_id, frozenset(item["source_id"] for item in evidence))

        if requirement_text is None or not statement or not evidence or identity in seen:
            dropped_points += 1
            continue

        seen.add(identity)
        fit_points.append(
            {
                "id": f"fp{len(fit_points) + 1}",
                "text": statement,
                "requirement": {"id": point.requirement_id, "text": requirement_text},
                "evidence": evidence,
            }
        )

    content = {"cover_letter": cover_letter, "fit_points": fit_points}

    counts = {
        "fit_points_returned": len(output.fit_points),
        "fit_points_kept": len(fit_points),
        "fit_points_dropped": dropped_points,
        "evidence_dropped": dropped_evidence,
        "statements_rejected": rejected_statements,
    }

    return content, counts
