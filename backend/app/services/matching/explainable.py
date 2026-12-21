"""Explainable candidate-job scoring, model v2 (Phase 3).

Every mandatory requirement gets exactly one outcome:

    verified_match    the CV shows evidence that the requirement is met
    partial_match     some evidence, not enough to meet it in full
    missing_evidence  the CV does not show it (scores 0; never excluded)
    unmet_mandatory   the CV shows evidence that it is NOT met
    not_assessable    the requirement itself cannot be measured (excluded
                      from the score, lowers completeness, flagged for review)
    not_required      the job does not ask for it

Differences from v1 (``score_calculator``), each a defect fix:

* v1 left "unknown" criteria out of the score, so a CV with no education
  or no dated roles could score 100. v2 scores missing evidence as 0.
* v1 counted years in any field. v2 counts only roles relevant to the
  requirement (its domain words, a small synonym table, or a required
  skill named in the role).
* v1 treated "preferred"/"desirable" qualifications as mandatory. v2
  reports them but never scores them.
* v1 had no fit band. v2's ``fit`` is "strong" only when the score is
  at least 75 and every mandatory criterion is substantially met (75%+),
  so a missing or unmet mandatory requirement can never read as strong.

Preferred skills add at most ``PREFERRED_BONUS_MAX`` points (never above
100). v1 remains importable and is the baseline in ``backend/evals``.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.matching.experience_matcher import (
    calculate_total_experience_days,
    extract_required_experience_years,
)
from app.services.matching.qualification_matcher import assess_qualification
from app.services.matching.qualification_parser import (
    extract_academic_field,
    extract_academic_level,
)
from app.services.matching.skill_matcher import collect_skill_evidence
from app.services.matching.skill_normalisation import normalise_skill

MODEL_VERSION = "v2"

WEIGHTS = {"skills": 50.0, "qualifications": 20.0, "experience": 30.0}
PREFERRED_BONUS_MAX = 5.0
FIT_STRONG_MIN = 75.0
FIT_WEAK_BELOW = 40.0
CRITERION_SUBSTANTIAL = 0.75

VERIFIED = "verified_match"
PARTIAL = "partial_match"
MISSING = "missing_evidence"
UNMET = "unmet_mandatory"
NOT_ASSESSABLE = "not_assessable"
NOT_REQUIRED = "not_required"
OUTCOMES = (VERIFIED, PARTIAL, MISSING, UNMET, NOT_ASSESSABLE, NOT_REQUIRED)

# The v1 vocabulary, kept in ``status`` so older readers still work.
_LEGACY_STATUS = {
    VERIFIED: "met",
    PARTIAL: "assessed",
    MISSING: "not_met",
    UNMET: "not_met",
    NOT_ASSESSABLE: "unknown",
    NOT_REQUIRED: "not_required",
}

_PREFERRED = re.compile(
    r"\b(preferred|desirable|desired|advantageous|an advantage|a plus|nice to have|ideally|bonus)\b",
    re.IGNORECASE,
)
_EQUIVALENT = re.compile(
    r"\bequivalent\s+(?:(?:practical|professional|relevant|work)\s+)?experience\b",
    re.IGNORECASE,
)


# --- Text helpers -------------------------------------------------------------

_SUFFIXES = (
    "ations", "ation", "ments", "ment", "ings", "ing", "ists", "ist", "ants", "ant",
    "ers", "er", "ors", "or", "ities", "ity", "ical", "al", "ics", "ic", "es", "e", "s",
)  # fmt: skip

_GENERIC = frozenset(
    """a an and or of in as at on with the to for from within including include
    experience experienced years year yrs least minimum min over more than plus
    professional relevant proven working work industry commercial hands demonstrable
    solid strong role roles field fields similar related environment environments
    development background practical previous prior equivalent required
    one two three four five six seven eight nine ten""".split()
)

# Small, general domain groups, written as ordinary words and stemmed
# with the same function as the text they are compared with. A domain
# word in a requirement matches a role that mentions any word of its group.
_DOMAIN_WORDS = [
    "clinic clinical nurse nursing ward patient hospital healthcare medical midwife physician doctor",
    "teacher teaching tutor lecturer education educator school classroom",
    "accounting accountant finance financial audit auditor bookkeeping treasury",
    "devops sre reliability infrastructure cloud platform",
    "data analytics analyst analysis insight",
    "backend api server",
    "frontend ui web",
]


def _stem(token: str) -> str:
    for _ in range(2):
        for suffix in _SUFFIXES:
            if token.endswith(suffix) and len(token) - len(suffix) >= 4:
                token = token[: -len(suffix)]
                break
        else:
            break
    return token


def _stems(text: str) -> set[str]:
    return {_stem(t) for t in re.findall(r"[a-z0-9+#]+", text.lower()) if t not in _GENERIC and not t.isdigit()}


_DOMAIN_GROUPS = [{_stem(word) for word in words.split()} for words in _DOMAIN_WORDS]


def _expand(stems: set[str]) -> set[str]:
    expanded = set(stems)
    for group in _DOMAIN_GROUPS:
        if stems & group:
            expanded |= group
    return expanded


def _mentions_skill(text: str, skill: str) -> bool:
    lowered = f" {text.lower()} "
    for key in normalise_skill(skill).keys:
        if key and re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", lowered):
            return True
    return False


def _role_text(role: dict) -> str:
    parts = [role.get("job_title") or ""]
    parts += [r for r in role.get("responsibilities") or [] if isinstance(r, str)]
    return " ".join(parts)


def _pct(value: float) -> float:
    return round(value * 100, 2)


# --- Criteria -----------------------------------------------------------------


def _criterion(name: str, outcome: str, points: float | None, reason: str, **extra: Any) -> dict:
    weight = WEIGHTS[name]
    counted = outcome not in (NOT_ASSESSABLE, NOT_REQUIRED)
    assessment = _pct(points) if counted and points is not None else None
    return {
        "weight": weight,
        "outcome": outcome,
        "status": "assessed" if name == "skills" and counted else _LEGACY_STATUS[outcome],
        "assessment": assessment,
        "weighted_score": round(assessment * weight / 100, 2) if assessment is not None else None,
        "reason": reason,
        **extra,
    }


def assess_skills(approved_cv: dict, required: list[str], preferred: list[str]) -> tuple[dict, dict]:
    evidence = collect_skill_evidence(approved_cv)
    roles = approved_cv.get("work_experience") or []

    def judge(skills: list[str]) -> list[dict]:
        seen: dict[str, dict] = {}
        for skill in skills:
            normalised = normalise_skill(skill)
            if not normalised.canonical or normalised.canonical in seen:
                continue
            found = []
            for key in sorted(normalised.keys):
                for item in evidence.get(key, []):
                    if item not in found:
                        found.append(item)
            for role in roles:
                if _mentions_skill(_role_text(role), skill):
                    found.append({"source": "work_experience", "details": role.get("job_title")})
            seen[normalised.canonical] = {
                "requirement": skill,
                "outcome": VERIFIED if found else MISSING,
                "evidence": found,
            }
        return list(seen.values())

    required_items = judge(required)
    preferred_items = judge(preferred)

    if not required_items:
        skills = _criterion("skills", NOT_REQUIRED, None, "The job lists no required skills.", requirements=[])
    else:
        met = sum(1 for i in required_items if i["outcome"] == VERIFIED)
        total = len(required_items)
        if met == total:
            outcome, reason = VERIFIED, f"All {total} required skills are shown on the CV."
        elif met == 0:
            outcome, reason = MISSING, f"None of the {total} required skills is shown on the CV."
        else:
            missing = [i["requirement"] for i in required_items if i["outcome"] != VERIFIED]
            outcome = PARTIAL
            reason = f"{met} of {total} required skills are shown; no evidence for: {', '.join(missing)}."
        skills = _criterion("skills", outcome, met / total, reason, requirements=required_items)

    preferred_met = sum(1 for i in preferred_items if i["outcome"] == VERIFIED)
    preferred_result = {
        "requirements": preferred_items,
        "coverage": _pct(preferred_met / len(preferred_items)) if preferred_items else None,
        "bonus": round(PREFERRED_BONUS_MAX * preferred_met / len(preferred_items), 2) if preferred_items else 0.0,
        "reason": (
            f"{preferred_met} of {len(preferred_items)} preferred skills are shown (bonus only; never required)."
            if preferred_items
            else "The job lists no preferred skills."
        ),
    }
    return skills, preferred_result


def _judge_qualification(requirement: str, education: list[dict]) -> dict:
    level = extract_academic_level(requirement)
    field = extract_academic_field(requirement)
    if level is None and "degree in" in requirement.lower():
        level = "bachelor"
    base = {"requirement": requirement, "mandatory": not _PREFERRED.search(requirement)}
    if level is None:
        return {**base, "outcome": NOT_ASSESSABLE, "reason": "The qualification level could not be identified."}

    if not education:
        academic = {"status": "missing", "evidence": [], "related_evidence": []}
    else:
        academic = assess_qualification(education=education, required_level=level, required_field=field)

    equivalent = bool(_EQUIVALENT.search(requirement))
    if academic["status"] == "met":
        return {
            **base,
            "outcome": VERIFIED,
            "reason": "A qualification on the CV meets it.",
            "evidence": academic["evidence"],
        }
    if academic.get("related_evidence"):
        return {
            **base,
            "outcome": PARTIAL,
            "requires_review": True,
            "reason": "A qualification in a related field was found; a person should judge whether it is equivalent.",
            "evidence": academic["related_evidence"],
        }
    if equivalent:
        return {
            **base,
            "outcome": NOT_ASSESSABLE,
            "requires_review": True,
            "reason": "The job accepts equivalent experience instead; a person must judge that equivalence.",
        }
    if academic["status"] == "missing":
        return {**base, "outcome": MISSING, "reason": "The CV lists no education."}
    if academic["status"] == "not_met":
        return {**base, "outcome": UNMET, "reason": "The education on the CV does not meet this level or field."}
    return {
        **base,
        "outcome": MISSING,
        "requires_review": True,
        "reason": "The education on the CV could not be matched to this requirement.",
    }


_POINTS = {VERIFIED: 1.0, PARTIAL: 0.5, MISSING: 0.0, UNMET: 0.0}


def assess_qualifications(approved_cv: dict, qualifications: list[str]) -> dict:
    education = approved_cv.get("education") or []
    items = [_judge_qualification(q, education) for q in qualifications if isinstance(q, str) and q.strip()]
    mandatory = [i for i in items if i["mandatory"]]
    if not mandatory:
        reason = (
            "Only preferred qualifications are listed (reported, not scored)."
            if items
            else "The job lists no qualification requirement."
        )
        return _criterion("qualifications", NOT_REQUIRED, None, reason, requirements=items)

    scored = [i for i in mandatory if i["outcome"] in _POINTS]
    outcomes = {i["outcome"] for i in mandatory}
    if not scored:
        return _criterion(
            "qualifications",
            NOT_ASSESSABLE,
            None,
            "No qualification requirement could be measured.",
            requirements=items,
        )
    points = sum(_POINTS[i["outcome"]] for i in scored) / len(scored)
    if UNMET in outcomes:
        outcome = UNMET
    elif MISSING in outcomes:
        outcome = MISSING
    elif outcomes <= {VERIFIED, NOT_ASSESSABLE}:
        outcome = VERIFIED
    else:
        outcome = PARTIAL
    reason = " ".join(f"{i['requirement']}: {i['reason']}" for i in mandatory)
    return _criterion("qualifications", outcome, points, reason, requirements=items)


def _domain_stems(requirement: str) -> set[str]:
    text = re.sub(r"\b\d+(?:\.\d+)?\s*\+?\s*(?:years?|yrs?)\b", " ", requirement.lower())
    return _stems(text)


def assess_relevant_experience(approved_cv: dict, requirement: str | None, required_skills: list[str]) -> dict:
    if not requirement:
        return _criterion("experience", NOT_REQUIRED, None, "The job states no experience requirement.")
    years = extract_required_experience_years(requirement)
    if years is None:
        return _criterion(
            "experience",
            NOT_ASSESSABLE,
            None,
            "The required amount of experience could not be identified.",
            requires_review=True,
        )

    roles = [r for r in approved_cv.get("work_experience") or [] if isinstance(r, dict)]
    domain = _domain_stems(requirement)
    wanted = _expand(domain)

    relevant, other = [], []
    for role in roles:
        text = _role_text(role)
        is_relevant = (
            not domain or bool(_expand(_stems(text)) & wanted) or any(_mentions_skill(text, s) for s in required_skills)
        )
        (relevant if is_relevant else other).append(role)

    required_days = years * 365.25
    total_days = calculate_total_experience_days(roles)
    relevant_days = calculate_total_experience_days(relevant)
    details = {
        "required_years": years,
        "relevant_years": round(relevant_days / 365.25, 1),
        "total_years": round(total_days / 365.25, 1),
        "relevant_roles": [r.get("job_title") for r in relevant],
        "not_counted_roles": [r.get("job_title") for r in other],
        "domain_terms": sorted(domain),
    }
    domain_text = f" in {' / '.join(sorted(domain))}" if domain else ""

    if total_days == 0:
        return _criterion("experience", MISSING, 0.0, "No role on the CV has usable start and end dates.", **details)
    if relevant_days >= required_days:
        return _criterion(
            "experience",
            VERIFIED,
            1.0,
            f"{details['relevant_years']} years of relevant experience{domain_text} meet the {years:g} required.",
            **details,
        )
    if relevant_days > 0:
        return _criterion(
            "experience",
            PARTIAL,
            relevant_days / required_days,
            f"{details['relevant_years']} of the {years:g} required years{domain_text} are shown.",
            **details,
        )
    if total_days < required_days:
        return _criterion(
            "experience",
            UNMET,
            0.0,
            f"The CV shows {details['total_years']} years in total, below the {years:g} required{domain_text}.",
            **details,
        )
    return _criterion(
        "experience",
        MISSING,
        0.0,
        f"No role on the CV shows experience{domain_text}; {details['total_years']} years in other work are not counted.",
        **details,
    )


# --- Overall ------------------------------------------------------------------


def assess_match(approved_cv: dict, job_data: dict) -> dict:
    """The complete v2 assessment: criteria, score, fit band and explanations."""
    required_skills = [s for s in job_data.get("required_skills") or [] if isinstance(s, str)]
    preferred_skills = [s for s in job_data.get("preferred_skills") or [] if isinstance(s, str)]

    skills, preferred = assess_skills(approved_cv, required_skills, preferred_skills)
    criteria = {
        "skills": skills,
        "qualifications": assess_qualifications(approved_cv, job_data.get("qualifications") or []),
        "experience": assess_relevant_experience(approved_cv, job_data.get("experience_requirement"), required_skills),
    }

    applicable = {k: c for k, c in criteria.items() if c["outcome"] != NOT_REQUIRED}
    assessed = {k: c for k, c in applicable.items() if c["outcome"] != NOT_ASSESSABLE}
    applicable_weight = sum(c["weight"] for c in applicable.values())
    assessed_weight = sum(c["weight"] for c in assessed.values())

    if assessed_weight == 0:
        overall, base = None, None
    else:
        base = sum(c["weighted_score"] for c in assessed.values()) / assessed_weight * 100
        overall = round(min(100.0, base + preferred["bonus"]), 2)

    completeness = round(assessed_weight / applicable_weight * 100, 2) if applicable_weight else 100.0
    if assessed_weight == 0:
        status = "unassessed"
    elif assessed_weight < applicable_weight:
        status = "incomplete"
    else:
        status = "complete"

    gaps = [
        {"criterion": k, "outcome": c["outcome"], "reason": c["reason"]}
        for k, c in assessed.items()
        if c["outcome"] in (MISSING, UNMET) or (c["outcome"] == PARTIAL)
    ]
    substantially_met = all(
        c["assessment"] is not None
        and c["assessment"] >= CRITERION_SUBSTANTIAL * 100
        and c["outcome"] not in (MISSING, UNMET)
        for c in assessed.values()
    )
    if overall is None:
        fit = "unassessed"
    elif overall >= FIT_STRONG_MIN and substantially_met:
        fit = "strong"
    elif overall < FIT_WEAK_BELOW:
        fit = "weak"
    else:
        fit = "partial"

    requires_review = any(
        c["outcome"] == NOT_ASSESSABLE
        or c.get("requires_review")
        or any(r.get("requires_review") for r in c.get("requirements", []) if isinstance(r, dict))
        for c in criteria.values()
    )

    explanations = [f"{name.capitalize()}: {c['reason']}" for name, c in criteria.items()]
    if preferred["requirements"]:
        explanations.append(f"Preferred skills: {preferred['reason']}")
    if fit != "strong" and overall is not None and overall >= FIT_STRONG_MIN:
        explanations.append("Not rated strong: at least one mandatory requirement is not substantially met.")

    return {
        "model_version": MODEL_VERSION,
        "overall_score": overall,
        "base_score": round(base, 2) if base is not None else None,
        "preferred_bonus": preferred["bonus"],
        "assessment_completeness": completeness,
        "status": status,
        "fit": fit,
        "requires_review": requires_review,
        "criteria": criteria,
        "preferred_skills": preferred,
        "mandatory_gaps": gaps,
        "explanations": explanations,
    }
