"""F-1: skill normalisation for matching (proposal examples and edge cases)."""

import pytest

from app.services.matching.skill_matcher import (
    build_skill_match_result,
    compare_skills,
)
from app.services.matching.skill_normalisation import normalise_skill


@pytest.mark.parametrize(
    "raw, canonical, qualifier, years, alternatives",
    [
        ("SQL", "sql", None, None, ()),
        ("Strong SQL.", "sql", "strong", None, ()),
        ("Advanced SQL", "sql", "advanced", None, ()),
        ("5+ years of SQL", "sql", None, 5, ()),
        ("SQL (PostgreSQL or MySQL)", "sql", None, None, ("postgresql", "mysql")),
        ("Postgres", "postgresql", None, None, ()),
        ("Power BI or a similar BI tool.", "power bi", None, None, ()),
        ("Excellent communication skills", "communication", "excellent", None, ()),
        ("Kdb+", "kdb+", None, None, ()),
        ("Git/GitHub", "git", None, None, ()),
        ("C++", "c++", None, None, ()),
        ("C#", "c#", None, None, ()),
        (".NET", ".net", None, None, ()),
        ("Node.js", "node.js", None, None, ()),
        ("CI/CD", "ci/cd", None, None, ()),
        ("Experience with Docker", "docker", "experience with", None, ()),
        ("Working knowledge of Kubernetes", "kubernetes", "working knowledge of", None, ()),
        ("Strong, advanced Python", "python", "strong", None, ()),
        ("3 years' experience in Python", "python", None, 3, ()),
        ("Excel / Google Sheets", "excel", None, None, ("google sheets",)),
    ],
)
def test_proposal_examples(raw, canonical, qualifier, years, alternatives):
    result = normalise_skill(raw)
    assert result.raw == raw  # the original text is never changed
    assert result.canonical == canonical
    assert result.qualifier == qualifier
    assert result.years == years
    assert result.alternatives == alternatives


@pytest.mark.parametrize("raw", ["", "   ", "...", ".,;", None, 42, ["SQL"]])
def test_empty_or_invalid_input_gives_no_key(raw):
    assert normalise_skill(raw).canonical == ""


def test_unicode_and_long_input_do_not_break():
    assert normalise_skill("Señor-level Café scripting").canonical == "señor-level café scripting"
    long_text = "Python " * 2000
    assert normalise_skill(long_text).canonical == "python " * 1999 + "python"


def test_unknown_skills_are_not_broadened():
    assert normalise_skill("SQL").canonical != "databases"
    assert normalise_skill("Haskell").canonical == "haskell"


def test_raw_is_always_returned_unchanged():
    for raw in ["  Strong SQL.  ", "POWER BI", "5+ Years of Python"]:
        assert normalise_skill(raw).raw == raw


def test_cv_sql_meets_qualified_job_requirements():
    result = compare_skills(["SQL"], ["SQL", "Strong SQL.", "Advanced SQL"])
    assert result["matched_skills"] == ["sql"]
    assert result["missing_skills"] == []


def test_python_does_not_meet_sql():
    result = compare_skills(["Python"], ["Strong SQL."])
    assert result["matched_skills"] == []
    assert result["missing_skills"] == ["sql"]
    assert result["extra_skills"] == ["python"]


def test_stated_alternative_meets_requirement():
    result = compare_skills(["MySQL"], ["SQL (PostgreSQL or MySQL)"])
    assert result["matched_skills"] == ["sql"]
    assert result["missing_skills"] == []


def test_generic_alternative_is_not_expanded():
    result = compare_skills(["Tableau"], ["Power BI or a similar BI tool."])
    assert result["matched_skills"] == []
    assert result["missing_skills"] == ["power bi"]


def test_l3_data_analyst_job_against_l2_cv():
    """The live L-3 finding: verbatim job skills now match bare CV skills."""
    cv = {"skills": ["SQL", "Excel", "Power BI", "Python"], "projects": []}
    result = build_skill_match_result(
        cv,
        ["Strong SQL.", "Power BI or a similar BI tool.", "Advanced Excel"],
    )
    assert result["matched_skills"] == ["excel", "power bi", "sql"]
    assert result["missing_skills"] == []
    assert result["required_skill_coverage"] == 100.0
    assert set(result["skill_evidence"]) == {"excel", "power bi", "sql"}
    assert all(result["skill_evidence"][k] for k in result["skill_evidence"])


def test_evidence_found_through_alternative():
    cv = {"skills": [], "projects": [{"name": "Shop", "technologies": ["MySQL"]}]}
    result = build_skill_match_result(cv, ["SQL (PostgreSQL or MySQL)"])
    assert result["matched_skills"] == ["sql"]
    assert result["skill_evidence"]["sql"] == [{"source": "project", "details": "Shop"}]


@pytest.mark.parametrize(
    "raw, canonical",
    [("Deep learning", "deep learning"), ("SOLID principles", "solid principles"), ("BASIC", "basic")],
)
def test_skill_names_that_start_like_qualifiers_are_kept(raw, canonical):
    assert normalise_skill(raw).canonical == canonical
