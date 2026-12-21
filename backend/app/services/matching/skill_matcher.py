"""Skill comparison for job matching.

F-1 (Phase 4.2): keys come from app.services.matching.skill_normalisation,
so qualifiers, punctuation and stated alternatives no longer block a match
("Strong SQL." is met by "SQL"). The original skill text is never changed.
"""

from app.services.matching.skill_normalisation import (
    SKILL_ALIASES,  # noqa: F401  (re-exported for existing imports)
    normalise_skill,
)


def normalize_skill(skill: str) -> str:
    """The canonical matching key for one skill ("" if none)."""
    return normalise_skill(skill).canonical


def _skill_keys(skill) -> frozenset[str]:
    return normalise_skill(skill).keys


def compare_skills(
    candidate_skills: list[str],
    required_skills: list[str],
) -> dict:
    candidate_keys: set[str] = set()
    candidate_canonical: set[str] = set()
    for skill in candidate_skills:
        normalised = normalise_skill(skill)
        if normalised.canonical:
            candidate_canonical.add(normalised.canonical)
            candidate_keys |= normalised.keys

    matched: set[str] = set()
    missing: set[str] = set()
    used: set[str] = set()
    for skill in required_skills:
        normalised = normalise_skill(skill)
        if not normalised.canonical:
            continue
        hits = normalised.keys & candidate_keys
        if hits:
            matched.add(normalised.canonical)
            used |= hits
        else:
            missing.add(normalised.canonical)
    missing -= matched

    extra = {skill for skill in candidate_canonical if skill not in used and skill not in matched}

    return {
        "matched_skills": sorted(matched),
        "missing_skills": sorted(missing),
        "extra_skills": sorted(extra),
    }


def calculate_skill_coverage(
    matched_skills: list[str],
    required_skills: list[str],
) -> float | None:

    normalized_required = {normalize_skill(skill) for skill in required_skills if normalize_skill(skill)}

    normalized_matched = {normalize_skill(skill) for skill in matched_skills if normalize_skill(skill)}

    if not normalized_required:
        return None

    valid_matches = normalized_matched & normalized_required

    coverage = (len(valid_matches) / len(normalized_required)) * 100

    return round(coverage, 2)


def collect_skill_evidence(
    approved_cv: dict,
) -> dict:

    evidence = {}

    for skill in approved_cv.get("skills", []):
        for key in sorted(_skill_keys(skill)):
            evidence.setdefault(key, []).append(
                {
                    "source": "cv_skill",
                    "details": "Listed in candidate skills",
                }
            )

    for project in approved_cv.get("projects", []):
        project_name = project.get("name")

        for technology in project.get("technologies", []):
            for key in sorted(_skill_keys(technology)):
                evidence.setdefault(key, []).append(
                    {
                        "source": "project",
                        "details": project_name,
                    }
                )

    return evidence


def _evidence_for(
    evidence: dict,
    matched_skills: list[str],
    job_skills: list[str],
) -> dict:
    """Evidence for each matched skill, found through any of its keys."""
    keys_by_canonical: dict[str, set[str]] = {}
    for skill in job_skills:
        normalised = normalise_skill(skill)
        if normalised.canonical:
            keys_by_canonical.setdefault(normalised.canonical, set()).update(normalised.keys)

    result = {}
    for skill in matched_skills:
        items = []
        for key in sorted(keys_by_canonical.get(skill, {skill})):
            for item in evidence.get(key, []):
                if item not in items:
                    items.append(item)
        result[skill] = items
    return result


def build_skill_match_result(
    approved_cv: dict,
    required_skills: list[str],
) -> dict:

    evidence = collect_skill_evidence(approved_cv)

    candidate_skills = list(evidence.keys())

    comparison = compare_skills(
        candidate_skills,
        required_skills,
    )

    coverage = calculate_skill_coverage(
        comparison["matched_skills"],
        required_skills,
    )

    matched_evidence = _evidence_for(
        evidence,
        comparison["matched_skills"],
        required_skills,
    )

    return {
        **comparison,
        "required_skill_coverage": coverage,
        "skill_evidence": matched_evidence,
    }


def build_preferred_skill_result(
    approved_cv: dict,
    preferred_skills: list[str],
) -> dict:

    evidence = collect_skill_evidence(approved_cv)

    candidate_skills = list(evidence.keys())

    comparison = compare_skills(
        candidate_skills,
        preferred_skills,
    )

    coverage = calculate_skill_coverage(
        comparison["matched_skills"],
        preferred_skills,
    )

    matched_evidence = _evidence_for(
        evidence,
        comparison["matched_skills"],
        preferred_skills,
    )

    return {
        "matched_preferred_skills": comparison["matched_skills"],
        "missing_preferred_skills": comparison["missing_skills"],
        "preferred_skill_coverage": coverage,
        "preferred_skill_evidence": matched_evidence,
    }


def build_complete_skill_match_result(
    approved_cv: dict,
    required_skills: list[str],
    preferred_skills: list[str],
) -> dict:

    required_result = build_skill_match_result(
        approved_cv,
        required_skills,
    )

    preferred_result = build_preferred_skill_result(
        approved_cv,
        preferred_skills,
    )

    return {
        "required_skills": required_result,
        "preferred_skills": preferred_result,
    }
