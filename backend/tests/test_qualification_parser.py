
from app.services.matching.qualification_parser import (
    extract_academic_level,
)
from app.services.matching.qualification_parser import (
    extract_academic_field,
)


def test_extract_bachelor_level():
    result = extract_academic_level(
        "Bachelor's degree in Computer Science"
    )

    assert result == "bachelor"


def test_extract_master_level():
    result = extract_academic_level(
        "MSc in Information Technology"
    )

    assert result == "master"


def test_extract_doctorate_level():
    result = extract_academic_level(
        "PhD in Artificial Intelligence"
    )

    assert result == "doctorate"


def test_extract_diploma_level():
    result = extract_academic_level(
        "National Diploma in Software Engineering"
    )

    assert result == "diploma"


def test_extract_certificate_level():
    result = extract_academic_level(
        "Professional Certificate in Python"
    )

    assert result == "certificate"


def test_unrecognised_professional_certification():
    result = extract_academic_level(
        "AWS Certified Solutions Architect"
    )

    assert result is None


def test_extract_computer_science_field():
    result = extract_academic_field(
        "Bachelor's degree in Computer Science"
    )

    assert result == "computer science"


def test_extract_information_technology_field():
    result = extract_academic_field(
        "MSc in Information Technology"
    )

    assert result == "information technology"


def test_extract_artificial_intelligence_field():
    result = extract_academic_field(
        "PhD in Artificial Intelligence"
    )

    assert result == "artificial intelligence"


def test_field_not_specified():
    result = extract_academic_field(
        "Bachelor's degree"
    )

    assert result is None


def test_unspecified_degree_has_no_academic_level():
    result = extract_academic_level(
        "A degree in Computer Science or equivalent experience"
    )

    assert result is None


def test_unspecified_degree_extracts_computer_science_field():
    result = extract_academic_field(
        "A degree in Computer Science or equivalent experience"
    )

    assert result == "computer science"


def test_unspecified_degree_extracts_artificial_intelligence_field():
    result = extract_academic_field(
        "A degree in Artificial Intelligence or equivalent experience"
    )

    assert result == "artificial intelligence"


def test_degree_without_field_returns_no_field():
    result = extract_academic_field(
        "A degree or equivalent experience"
    )

    assert result is None


# --- Requirement level table (synthetic requirement text) -------------------

import pytest as _pytest


@_pytest.mark.parametrize(
    ("requirement", "expected"),
    [
        # Previously correct: unchanged.
        ("Bachelor's degree in Computer Science", "bachelor"),
        ("BSc in Computer Science", "bachelor"),
        ("BA in History", "bachelor"),
        ("Master's degree in History", "master"),
        ("MSc in Data Science", "master"),
        ("MA in English", "master"),
        ("PhD", "doctorate"),
        ("Diploma in Accounting", "diploma"),
        # "M.B.A." was read as "B.A." (bachelor).
        ("M.B.A. preferred", "master"),
        # Not recognised before.
        ("MBA preferred", "master"),
        ("An MBA or equivalent", "master"),
        ("MEng in Electronic Engineering", "master"),
        ("M.Eng. required", "master"),
        ("LL.M. required", "master"),
        ("Master of Engineering", "master"),
        ("Master of Laws", "master"),
        ("Master of Business Administration", "master"),
        ("BEng in Civil Engineering", "bachelor"),
        ("B.Eng. in Mechanical Engineering", "bachelor"),
        ("LLB or equivalent", "bachelor"),
        ("LL.B. in Law", "bachelor"),
        ("Bachelor of Engineering", "bachelor"),
        ("Bachelor of Laws", "bachelor"),
    ],
)
def test_requirement_level_table(requirement, expected):
    assert extract_academic_level(requirement) == expected


@_pytest.mark.parametrize(
    "requirement",
    [
        "Strong mathematics skills",
        "Marketing experience",
        "Email marketing",
        "Management qualification",
        "Embedded systems experience",
        "Ambassador role",
        "B2B sales",
        "AWS certification",
        # Undotted "LLM" is ambiguous (usually a large language model).
        "Experience building LLM applications",
        "LLM or NLP experience",
        "Knowledge of LLM-based agents",
        "LLM preferred",
    ],
)
def test_requirement_without_a_degree_has_no_level(requirement):
    assert extract_academic_level(requirement) is None
