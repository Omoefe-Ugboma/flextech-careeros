
from app.services.matching.match_engine import (
    build_complete_match_result,
)
from app.services.matching.match_engine import (
    build_complete_match_result,
    build_qualification_match_result,
)

def test_complete_match_with_matching_education():
    approved_cv = {
        "skills": ["Python", "FastAPI"],
        "education": [
            {
                "qualification": "BSc",
                "field_of_study": "Computer Science",
                "institution": "Example University",
            }
        ],
        "projects": [],
    }

    job_data = {
        "required_skills": ["Python", "FastAPI"],
        "preferred_skills": ["React"],
        "qualifications": [
            "Bachelor's degree in Computer Science"
        ],
    }

    result = build_complete_match_result(
        approved_cv,
        job_data,
    )

    assert result["skills"]["required_skills"]["required_skill_coverage"] == 100.0
    assert result["qualifications"]["status"] == "met"


def test_qualification_field_mismatch():
    approved_cv = {
        "skills": ["Python"],
        "education": [
            {
                "qualification": "BSc",
                "field_of_study": "Accounting",
                "institution": "Example University",
            }
        ],
        "projects": [],
    }

    job_data = {
        "required_skills": ["Python"],
        "preferred_skills": [],
        "qualifications": [
            "Bachelor's degree in Computer Science"
        ],
    }

    result = build_complete_match_result(
        approved_cv,
        job_data,
    )

    assert result["qualifications"]["status"] == "not_met"


def test_qualification_not_required():
    approved_cv = {
        "skills": ["Python"],
        "education": [],
        "projects": [],
    }

    job_data = {
        "required_skills": ["Python"],
        "preferred_skills": [],
        "qualifications": [],
    }

    result = build_complete_match_result(
        approved_cv,
        job_data,
    )

    assert result["qualifications"]["status"] == "not_required"


def test_missing_education_returns_unknown():
    approved_cv = {
        "skills": ["Python"],
        "education": [],
        "projects": [],
    }

    job_data = {
        "required_skills": ["Python"],
        "preferred_skills": [],
        "qualifications": [
            "Bachelor's degree in Computer Science"
        ],
    }

    result = build_complete_match_result(
        approved_cv,
        job_data,
    )

    assert result["qualifications"]["status"] == "unknown"


def test_multiple_qualification_requirements_require_all_to_be_met():

    approved_cv = {
        "education": [
            {
                "qualification": "BSc",
                "field_of_study": "Computer Science",
                "institution": "Example University",
            }
        ]
    }

    job_data = {
        "required_skills": [],
        "preferred_skills": [],
        "qualifications": [
            "Bachelor's degree in Computer Science",
            "Master's degree in Artificial Intelligence",
        ],
    }

    result = build_complete_match_result(
        approved_cv,
        job_data,
    )

    assert result["qualifications"]["status"] == "not_met"



def test_unspecified_degree_and_equivalent_experience_are_separate():
    approved_cv = {
        "education": [
            {
                "qualification": "Bachelor's degree",
                "field_of_study": "Computer Science",
                "institution": "Example University",
            }
        ]
    }

    result = build_qualification_match_result(
        approved_cv=approved_cv,
        qualifications=[
            "A degree in Computer Science or equivalent experience"
        ],
    )

    requirement = result["requirements"][0]

    assert result["status"] == "met"

    assert requirement["academic_requirement"]["status"] == "met"
    assert requirement["academic_requirement"]["required_level"] == "bachelor"

    assert requirement["equivalent_experience"]["status"] == "unknown"

def test_complete_match_includes_experience_assessment():
    approved_cv = {
        "skills": ["Python", "FastAPI"],
        "education": [
            {
                "qualification": "Bachelor's degree",
                "field_of_study": "Computer Science",
                "institution": "Example University",
            }
        ],
        "work_experience": [
            {
                "job_title": "Python Developer",
                "company": "Example Company",
                "start_date": "2020-01",
                "end_date": "2025-01",
                "responsibilities": [],
            }
        ],
    }

    job_data = {
        "required_skills": ["Python", "FastAPI"],
        "preferred_skills": ["React"],
        "qualifications": [
            "Bachelor's degree in Computer Science"
        ],
        "experience_requirement": "3 years of experience",
    }

    result = build_complete_match_result(
        approved_cv=approved_cv,
        job_data=job_data,
    )

    assert result["skills"]["required_skills"][
        "required_skill_coverage"
    ] == 100.0

    assert result["qualifications"]["status"] == "met"

    assert result["experience"]["status"] == "met"
    assert result["experience"]["required_years"] == 3


def test_qualification_requirement_with_equivalent_experience_is_not_assumed_met():
    approved_cv = {
        "education": [],
        "work_experience": [],
    }

    result = build_qualification_match_result(
        approved_cv=approved_cv,
        qualifications=[
            "A degree in Computer Science or equivalent experience"
        ],
    )

    requirement = result["requirements"][0]

    assert result["status"] == "unknown"
    assert requirement["academic_requirement"]["status"] == "unknown"
    assert requirement["equivalent_experience"]["status"] == "unknown"


def test_equivalent_practical_experience_phrase_is_recognised():
    result = build_qualification_match_result(
        approved_cv={"education": []},
        qualifications=[
            "A degree in Computer Science or equivalent practical experience"
        ],
    )

    requirement = result["requirements"][0]

    assert "academic_requirement" in requirement
    assert "equivalent_experience" in requirement
    assert requirement["academic_requirement"]["status"] == "unknown"
    assert requirement["equivalent_experience"]["status"] == "unknown"
    assert result["status"] == "unknown"


def test_equivalent_practical_experience_prevents_false_rejection():
    result = build_qualification_match_result(
        approved_cv={
            "education": [
                {
                    "qualification": "BSc",
                    "field_of_study": "Accounting",
                    "institution": "Example University",
                }
            ]
        },
        qualifications=[
            "A degree in Computer Science or equivalent practical experience"
        ],
    )

    requirement = result["requirements"][0]

    assert requirement["academic_requirement"]["status"] == "not_met"
    assert requirement["equivalent_experience"]["status"] == "unknown"
    assert result["status"] == "unknown"


# --- Qualification levels end to end (synthetic data) -----------------------

import pytest as _pytest


def _education(qualification, field_of_study=None):
    return {
        "education": [
            {
                "qualification": qualification,
                "field_of_study": field_of_study,
                "institution": "Example University (fictional)",
            }
        ]
    }


@_pytest.mark.parametrize(
    ("qualification", "field_of_study", "requirement", "expected"),
    [
        ("MA History", "History", "Master's degree in History", "met"),
        ("M.A. English", None, "Master's degree", "met"),
        ("MA History", None, "PhD", "not_met"),
        (
            "BEng (Hons) Mechanical Engineering",
            "Mechanical Engineering",
            "Bachelor's degree in Mechanical Engineering",
            "met",
        ),
        ("BEng (Hons) Mechanical Engineering", None, "Master's degree", "not_met"),
        ("MEng Electronic Engineering", None, "Master's degree", "met"),
        ("LLB (Hons) Law", "Law", "Bachelor's degree in Law", "met"),
        ("LLM", None, "Master's degree", "met"),
        ("MBA", None, "MBA required", "met"),
        ("BSc (Hons) Computer Science", None, "M.B.A. required", "not_met"),
        # Unchanged behaviour.
        ("BSc (Hons) Computer Science", "Computer Science", "Bachelor's degree in Computer Science", "met"),
        ("Diploma in Accounting", None, "Bachelor's degree", "not_met"),
    ],
)
def test_qualification_levels_end_to_end(
    qualification, field_of_study, requirement, expected
):
    result = build_qualification_match_result(
        _education(qualification, field_of_study),
        [requirement],
    )

    assert result["status"] == expected


def test_llm_experience_requirement_does_not_fail_a_degree_match():
    """Undotted "LLM" in a job requirement is not a Master of Laws."""

    approved_cv = {
        "skills": ["Python"],
        **_education("BSc (Hons) Computer Science", "Computer Science"),
    }
    degree = "Bachelor's degree in Computer Science"
    job_data = {"required_skills": ["Python"], "qualifications": [degree]}

    without_llm = build_complete_match_result(approved_cv, job_data)
    with_llm = build_complete_match_result(
        approved_cv,
        {
            **job_data,
            "qualifications": [degree, "Experience building LLM applications"],
        },
    )

    assert without_llm["qualifications"]["status"] == "met"

    # The LLM line has no academic level, so it is "unknown" (as any
    # non-degree line is), never "not_met"; the degree itself is still met.
    degree_result, llm_result = with_llm["qualifications"]["requirements"]
    assert degree_result["status"] == "met"
    assert llm_result["status"] == "unknown"
    assert llm_result["reason"] == (
        "Academic qualification level could not be identified"
    )
    assert with_llm["qualifications"]["status"] != "not_met"


def test_unrecognised_qualification_is_still_unknown_not_guessed():
    result = build_qualification_match_result(
        _education("DPhil"),
        ["Master's degree"],
    )

    assert result["status"] == "unknown"
