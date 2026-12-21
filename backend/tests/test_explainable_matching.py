"""Explainable scoring model v2 (app/services/matching/explainable.py).

Regression tests for the Phase 2 findings AI-1 and AI-2 and the
mandatory/preferred defect, plus one test per outcome."""

import pytest

from app.services.matching.explainable import (
    FIT_STRONG_MIN,
    MISSING,
    NOT_ASSESSABLE,
    NOT_REQUIRED,
    OUTCOMES,
    PARTIAL,
    PREFERRED_BONUS_MAX,
    UNMET,
    VERIFIED,
    assess_match,
)

BSC_CS = {"qualification": "BSc", "field_of_study": "Computer Science", "institution": "Synthetic University"}


def role(title, start, end, *responsibilities):
    return {"job_title": title, "company": "Synthetic Ltd", "start_date": start, "end_date": end,
            "responsibilities": list(responsibilities)}  # fmt: skip


BACKEND_JOB = {
    "required_skills": ["Python", "FastAPI"],
    "preferred_skills": ["Docker"],
    "qualifications": ["Bachelor's degree in Computer Science"],
    "experience_requirement": "3 years of backend development experience",
}


def cv(**overrides):
    base = {
        "skills": ["Python", "FastAPI"],
        "education": [BSC_CS],
        "work_experience": [role("Backend Engineer", "2018-01", "2023-01")],
        "projects": [],
    }
    return {**base, **overrides}


# --- Defect regressions ---------------------------------------------------------


def test_no_education_is_missing_evidence_and_scored_zero():
    """AI-1: v1 left this out of the score, so the candidate scored 100."""
    result = assess_match(cv(education=[]), BACKEND_JOB)
    qualifications = result["criteria"]["qualifications"]
    assert qualifications["outcome"] == MISSING
    assert qualifications["weighted_score"] == 0.0
    assert result["overall_score"] == 80.0
    assert result["fit"] == "partial"
    assert "Not rated strong" in result["explanations"][-1]


def test_no_dated_roles_is_missing_evidence_and_scored_zero():
    result = assess_match(cv(work_experience=[role("Backend Engineer", None, None)]), BACKEND_JOB)
    assert result["criteria"]["experience"]["outcome"] == MISSING
    assert result["overall_score"] == 70.0
    assert result["fit"] == "partial"


def test_unrelated_experience_does_not_satisfy_a_role_specific_requirement():
    """AI-2: v1 counted eight years as a chef towards backend experience."""
    result = assess_match(cv(work_experience=[role("Head Chef", "2012-01", "2020-01", "Ran the kitchen")]), BACKEND_JOB)
    experience = result["criteria"]["experience"]
    assert experience["outcome"] == MISSING
    assert experience["relevant_years"] == 0
    assert experience["not_counted_roles"] == ["Head Chef"]
    assert "not counted" in experience["reason"]
    assert result["fit"] == "partial"


def test_relevant_roles_are_counted_and_others_are_not():
    roles = [role("Head Chef", "2010-01", "2020-01"), role("Junior Backend Developer", "2022-01", "2023-01")]
    experience = assess_match(cv(work_experience=roles), BACKEND_JOB)["criteria"]["experience"]
    assert experience["outcome"] == PARTIAL
    assert experience["relevant_roles"] == ["Junior Backend Developer"]
    assert experience["assessment"] == pytest.approx(33.3, abs=0.2)


def test_a_role_naming_a_required_skill_is_relevant():
    roles = [role("Software Engineer", "2018-01", "2023-01", "Built FastAPI services")]
    assert assess_match(cv(work_experience=roles), BACKEND_JOB)["criteria"]["experience"]["outcome"] == VERIFIED


def test_a_requirement_without_a_domain_counts_every_role():
    job = {**BACKEND_JOB, "experience_requirement": "3+ years of experience"}
    roles = [role("Head Chef", "2012-01", "2020-01")]
    assert assess_match(cv(work_experience=roles), job)["criteria"]["experience"]["outcome"] == VERIFIED


def test_preferred_qualifications_are_reported_but_not_scored():
    """v1 treated 'Master's degree preferred' as mandatory and scored 80."""
    job = {**BACKEND_JOB, "qualifications": ["Bachelor's degree in Computer Science", "Master's degree preferred"]}
    result = assess_match(cv(), job)
    requirements = result["criteria"]["qualifications"]["requirements"]
    assert [r["mandatory"] for r in requirements] == [True, False]
    assert result["criteria"]["qualifications"]["outcome"] == VERIFIED
    assert result["fit"] == "strong"


def test_only_preferred_qualifications_mean_not_required():
    job = {**BACKEND_JOB, "qualifications": ["A Master's degree is desirable"]}
    assert assess_match(cv(education=[]), job)["criteria"]["qualifications"]["outcome"] == NOT_REQUIRED


# --- One test per outcome ----------------------------------------------------------


def test_verified_match_everywhere_is_strong():
    result = assess_match(cv(), BACKEND_JOB)
    assert {c["outcome"] for c in result["criteria"].values()} == {VERIFIED}
    assert result["overall_score"] == 100.0 and result["fit"] == "strong"
    assert result["mandatory_gaps"] == [] and not result["requires_review"]


def test_partial_skills():
    skills = assess_match(cv(skills=["Python"]), BACKEND_JOB)["criteria"]["skills"]
    assert skills["outcome"] == PARTIAL and skills["assessment"] == 50.0
    assert "FastAPI" in skills["reason"]


def test_unmet_mandatory_qualification():
    education = [{"qualification": "BA", "field_of_study": "History"}]
    qualifications = assess_match(cv(education=education), BACKEND_JOB)["criteria"]["qualifications"]
    assert qualifications["outcome"] == UNMET


def test_too_little_total_experience_is_unmet():
    roles = [role("Barista", "2023-01", "2024-01")]
    assert assess_match(cv(work_experience=roles), BACKEND_JOB)["criteria"]["experience"]["outcome"] == UNMET


def test_related_field_is_partial_and_needs_review():
    # Software Engineering is in RELATED_FIELDS["computer science"].
    education = [{"qualification": "BSc", "field_of_study": "Software Engineering"}]
    result = assess_match(cv(education=education), BACKEND_JOB)
    qualifications = result["criteria"]["qualifications"]
    assert qualifications["outcome"] == PARTIAL
    assert qualifications["assessment"] == 50.0
    assert result["requires_review"]


def test_unmeasurable_experience_is_not_assessable_and_excluded():
    job = {**BACKEND_JOB, "experience_requirement": "Substantial experience"}
    result = assess_match(cv(), job)
    assert result["criteria"]["experience"]["outcome"] == NOT_ASSESSABLE
    assert result["criteria"]["experience"]["weighted_score"] is None
    assert result["assessment_completeness"] == 70.0
    assert result["status"] == "incomplete"
    assert result["requires_review"]


def test_equivalent_experience_is_left_to_a_person():
    job = {**BACKEND_JOB, "qualifications": ["Bachelor's degree in Computer Science or equivalent experience"]}
    result = assess_match(cv(education=[]), job)
    assert result["criteria"]["qualifications"]["outcome"] == NOT_ASSESSABLE
    assert result["requires_review"]


def test_nothing_to_assess():
    result = assess_match(cv(), {"required_skills": [], "qualifications": [], "experience_requirement": None})
    assert result["overall_score"] is None and result["fit"] == "unassessed" and result["status"] == "unassessed"


# --- Score rules ------------------------------------------------------------------------


def test_preferred_skills_add_a_capped_bonus_only():
    with_docker = assess_match(cv(skills=["Python", "FastAPI", "Docker"]), BACKEND_JOB)
    assert with_docker["preferred_bonus"] == PREFERRED_BONUS_MAX
    assert with_docker["overall_score"] == 100.0  # capped
    partial = assess_match(cv(skills=["Python", "Docker"]), BACKEND_JOB)
    assert partial["overall_score"] == partial["base_score"] + PREFERRED_BONUS_MAX


def test_a_high_score_with_a_mandatory_gap_is_never_strong():
    result = assess_match(cv(education=[]), BACKEND_JOB)
    assert result["overall_score"] >= FIT_STRONG_MIN
    assert result["fit"] == "partial"


def test_every_criterion_has_an_outcome_reason_and_legacy_status():
    result = assess_match(cv(), BACKEND_JOB)
    for criterion in result["criteria"].values():
        assert criterion["outcome"] in OUTCOMES
        assert criterion["reason"]
        assert criterion["status"] in {"assessed", "met", "not_met", "unknown", "not_required"}
    assert len(result["explanations"]) >= 3


def test_deterministic():
    assert assess_match(cv(), BACKEND_JOB) == assess_match(cv(), BACKEND_JOB)
