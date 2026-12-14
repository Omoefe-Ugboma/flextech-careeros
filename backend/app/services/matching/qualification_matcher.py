
import re


QUALIFICATION_ALIASES = {
    "bsc": "bachelor",
    "b.sc": "bachelor",
    "bachelor of science": "bachelor",
    "ba": "bachelor",
    "b.a": "bachelor",
    "bachelor of arts": "bachelor",
    "bachelor's degree": "bachelor",
    "bachelors degree": "bachelor",
    "bachelor degree": "bachelor",
    "msc": "master",
    "m.sc": "master",
    "master of science": "master",
    "ma": "master",
    "m.a": "master",
    "master of arts": "master",
    "master's degree": "master",
    "masters degree": "master",
    "phd": "doctorate",
    "ph.d": "doctorate",
    "ph.d.": "doctorate",
    "doctor of philosophy": "doctorate",
    "doctoral degree": "doctorate",
    "doctorate": "doctorate",
    "bachelor": "bachelor",
    "master": "master",
}

QUALIFICATION_PREFIXES = (
    (
        r"^(?:ph\.?\s*d\.?|doctor of philosophy|doctoral degree|doctorate)\b",
        "doctorate",
    ),
    # Abbreviations must end at a word boundary, so subject names such as
    # "Mathematics" or "Bengali" are never read as "MA" or "BEng".
    (
        r"^(?:msc|m\.sc\.?|ma|m\.a\.?|meng|m\.eng\.?|mba|m\.b\.a\.?"
        r"|llm|ll\.m\.?|master(?:'s)?(?:\s+of\s+(?:science|arts))?)(?:\b|\s)",
        "master",
    ),
    (
        r"^(?:bsc|b\.sc\.?|ba|b\.a\.?|beng|b\.eng\.?|llb|ll\.b\.?"
        r"|bachelor(?:'s)?(?:\s+of\s+(?:science|arts))?)(?:\b|\s)",
        "bachelor",
    ),
    (r"^diploma\b", "diploma"),
    (r"^certificate\b", "certificate"),
)

FIELD_ALIASES = {
    "computer sciences": "computer science",
    "computing science": "computer science",
    "computer science and engineering": "computer science",
    "it": "information technology",
    "information technology": "information technology",
    "artificial intelligence and machine learning": "artificial intelligence",
    "ai": "artificial intelligence",
}

# These are related academic disciplines, not automatic equivalents.
# A related qualification must be reviewed rather than automatically accepted.
RELATED_FIELDS = {
    "computer science": {
        "artificial intelligence",
        "information technology",
        "information systems",
        "it and business information systems",
        "business information systems",
        "software engineering",
        "computer engineering",
        "data science",
        "cybersecurity",
        "computing",
    },
}


QUALIFICATION_LEVELS = {
    "certificate": 1,
    "diploma": 2,
    "bachelor": 3,
    "master": 4,
    "doctorate": 5,
}


def normalize_qualification(qualification: str) -> str:
    if not isinstance(qualification, str):
        return ""

    normalized = qualification.strip().lower()

    if not normalized:
        return ""

    if normalized in QUALIFICATION_ALIASES:
        return QUALIFICATION_ALIASES[normalized]

    # Title-case "Meng", "Beng" and "Mba" are usually names, not degrees
    # (which are written MEng, BEng, MBA). Checked on the original text,
    # because the patterns below only see the lowercased form.
    if re.match(r"(?:Meng|Beng|Mba)\b", qualification.strip()):
        return normalized

    for pattern, level in QUALIFICATION_PREFIXES:
        if re.search(pattern, normalized):
            return level

    return normalized


def get_qualification_level(qualification: str) -> int | None:
    normalized = normalize_qualification(qualification)
    return QUALIFICATION_LEVELS.get(normalized)


def compare_qualification_levels(
    candidate_qualification: str,
    required_qualification: str,
) -> str:
    candidate_level = get_qualification_level(candidate_qualification)
    required_level = get_qualification_level(required_qualification)

    if candidate_level is None or required_level is None:
        return "unknown"

    if candidate_level >= required_level:
        return "met"

    return "not_met"


def normalize_field(field: str) -> str:
    if not isinstance(field, str):
        return ""

    normalized = field.strip().lower()
    normalized = normalized.replace("&", "and")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    return FIELD_ALIASES.get(normalized, normalized)


def classify_field_match(
    candidate_field: str,
    required_field: str,
) -> str:
    """
    Classify an academic field comparison.

    Returns:
        met: exact normalized field match.
        related: academically related field requiring human review.
        not_met: unrelated field.
        unknown: missing field information.
    """

    candidate = normalize_field(candidate_field)
    required = normalize_field(required_field)

    if not candidate or not required:
        return "unknown"

    if candidate == required:
        return "met"

    related_fields = RELATED_FIELDS.get(required, set())

    if candidate in related_fields:
        return "related"

    return "not_met"


def assess_qualification(
    education: list[dict],
    required_level: str,
    required_field: str | None = None,
) -> dict:
    normalized_required_field = (
        normalize_field(required_field)
        if required_field
        else None
    )

    if not education:
        return {
            "status": "unknown",
            "reason": "No education records found",
            "evidence": [],
            "related_evidence": [],
        }

    matching_evidence = []
    related_evidence = []
    has_not_met_evidence = False
    has_unknown_evidence = False

    for record in education:
        candidate_qualification = record.get("qualification")
        candidate_field = record.get("field_of_study")

        if not candidate_qualification:
            has_unknown_evidence = True
            continue

        level_status = compare_qualification_levels(
            candidate_qualification,
            required_level,
        )

        if level_status == "unknown":
            has_unknown_evidence = True
            continue

        if level_status == "not_met":
            has_not_met_evidence = True
            continue

        evidence_item = {
            "qualification": candidate_qualification,
            "field_of_study": candidate_field,
            "institution": record.get("institution"),
        }

        if normalized_required_field:
            if not candidate_field:
                has_unknown_evidence = True
                continue

            field_status = classify_field_match(
                candidate_field,
                normalized_required_field,
            )

            if field_status == "related":
                related_evidence.append(evidence_item)
                continue

            if field_status == "not_met":
                has_not_met_evidence = True
                continue

            if field_status == "unknown":
                has_unknown_evidence = True
                continue

        matching_evidence.append(evidence_item)

    # An exact qualifying record takes precedence over related records.
    if matching_evidence:
        return {
            "status": "met",
            "reason": "Qualification level and field requirements satisfied",
            "evidence": matching_evidence,
            "related_evidence": related_evidence,
        }

    # Related qualifications are not automatically accepted or rejected.
    if related_evidence:
        return {
            "status": "unknown",
            "reason": (
                "Related academic qualifications were found. "
                "Human review is required to determine whether "
                "their course content satisfies the required field."
            ),
            "evidence": [],
            "related_evidence": related_evidence,
        }

    if has_unknown_evidence and not has_not_met_evidence:
        return {
            "status": "unknown",
            "reason": (
                "Insufficient education information to assess the requirement"
            ),
            "evidence": [],
            "related_evidence": [],
        }

    if has_not_met_evidence:
        return {
            "status": "not_met",
            "reason": (
                "Available education records do not satisfy the requirement"
            ),
            "evidence": [],
            "related_evidence": [],
        }

    return {
        "status": "unknown",
        "reason": "Insufficient education information to assess the requirement",
        "evidence": [],
        "related_evidence": [],
    }
