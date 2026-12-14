
import re


ACADEMIC_QUALIFICATION_PATTERNS = {
    "doctorate": [
        r"\bph\.?\s*d\.?\b",
        r"\bdoctorate\b",
        r"\bdoctoral degree\b",
        r"\bdoctor of philosophy\b",
    ],
    "master": [
        r"\bm\.?\s*sc\.?\b",
        r"\bm\.?\s*a\.?\b",
        r"\bm\.?\s*eng\.?\b",
        # Master is checked before bachelor, so "M.B.A." is not read as
        # "B.A.".
        r"\bm\.?\s*b\.?\s*a\.?\b",
        # Dotted form only: in job text, undotted "LLM" usually means a
        # large language model, not a Master of Laws.
        r"\bll\.\s*m\.?\b",
        r"\bmaster(?:'s)? degree\b",
        r"\bmaster of science\b",
        r"\bmaster of arts\b",
        r"\bmaster of engineering\b",
        r"\bmaster of laws\b",
        r"\bmaster of business administration\b",
    ],
    "bachelor": [
        r"\bb\.?\s*sc\.?\b",
        r"\bb\.?\s*a\.?\b",
        r"\bb\.?\s*eng\.?\b",
        r"\bll\.?\s*b\.?\b",
        r"\bbachelor(?:'s)? degree\b",
        r"\bbachelor of science\b",
        r"\bbachelor of arts\b",
        r"\bbachelor of engineering\b",
        r"\bbachelor of laws\b",
    ],
    "diploma": [
        r"\bdiploma\b",
    ],
    "certificate": [
        r"\bcertificate\b",
    ],
}


def extract_academic_level(
    qualification_text: str,
) -> str | None:

    normalized = qualification_text.strip().lower()

    for level, patterns in ACADEMIC_QUALIFICATION_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, normalized):
                return level

    return None


def extract_academic_field(
    qualification_text: str,
) -> str | None:

    normalized = qualification_text.strip().lower()

    patterns = [
        r"\bdegree\s+in\s+([a-z][a-z\s&/-]*?)(?=\s+(?:or|and|with|plus)\b|[,;.]|$)",

        r"\b(?:b\.?\s*sc\.?|b\.?\s*a\.?|m\.?\s*sc\.?|m\.?\s*a\.?|ph\.?\s*d\.?)\s+in\s+([a-z][a-z\s&/-]*?)(?=\s+(?:or|and|with|plus)\b|[,;.]|$)",

        r"\bdiploma\s+in\s+([a-z][a-z\s&/-]*?)(?=\s+(?:or|and|with|plus)\b|[,;.]|$)",
    ]

    for pattern in patterns:
        match = re.search(pattern, normalized)

        if match:
            return match.group(1).strip()

    return None
