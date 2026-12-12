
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
    (
        r"^(?:msc|m\.sc\.?|master(?:'s)?(?:\s+of\s+(?:science|arts))?)(?:\b|\s)",
        "master",
    ),
    (
        r"^(?:ma|m\.a\.?|bsc|b\.sc\.?|ba|b\.a\.?|bachelor(?:'s)?(?:\s+of\s+(?:science|arts))?)(?:\b|\s)",
        "bachelor",
    ),
    (r"^diploma\b", "diploma"),
    (r"^certificate\b", "certificate"),
)

FIELD_ALIASES = {
    "computer sciences": "computer science",
    "computing science": "computer science",
    "information technology": "information technology",
    "it": "information technology",
}

RELATED_FIELDS = {
    "computer science": {
        "artificial intelligence",
        "information technology",
        "it and business information systems",
        "software engineering",
        "computer systems",
    }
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

    if not normalized:
        return ""

    normalized = normalized.replace("&", "and")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    return FIELD_ALIASES.get(normalized, normalized)


def classify_field_match(
    candidate_field: str,
    required_field: str,
) -> str:
    normalized_candidate = normalize_field(candidate_field)
    normalized_required = normalize_field(required_field)

    if not normalized_candidate or not normalized_required:
        return "unknown"

    if normalized_candidate == normalized_required:
        return "met"

    related_fields = RELATED_FIELDS.get(normalized_required, set())

    if normalized_candidate in related_fields:
        return "related"

    return "not_met"


def assess_qualification(
    education: list[dict],
    required_level: str,
    required_field: str | None = None,
) -> dict:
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

        evidence = {
            "qualification": candidate_qualification,
            "field_of_study": candidate_field,
            "institution": record.get("institution"),
        }

        if required_field:
            field_status = classify_field_match(
                candidate_field,
                required_field,
            )

            if field_status == "met":
                matching_evidence.append(evidence)

            elif field_status == "related":
                related_evidence.append(evidence)

            elif field_status == "unknown":
                has_unknown_evidence = True

            else:
                has_not_met_evidence = True

        else:
            matching_evidence.append(evidence)

    if matching_evidence:
        return {
            "status": "met",
            "reason": "Qualification level and field requirements satisfied",
            "evidence": matching_evidence,
            "related_evidence": related_evidence,
        }

    if related_evidence:
        return {
            "status": "unknown",
            "reason": (
                "Related academic qualifications were found. "
                "Human review is required to determine whether their "
                "course content satisfies the required field."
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
