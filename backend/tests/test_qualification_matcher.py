
from app.services.matching.qualification_matcher import (
    assess_qualification,
    classify_field_match,
    compare_qualification_levels,
    get_qualification_level,
    normalize_field,
    normalize_qualification,
)


def test_normalize_qualification():
    assert normalize_qualification("BSc") == "bachelor"
    assert normalize_qualification("Bachelor of Science") == "bachelor"
    assert normalize_qualification("MSc") == "master"
    assert normalize_qualification("Bachelor's degree") == "bachelor"
    assert normalize_qualification("Master's degree") == "master"


def test_assess_qualification_met():
    education = [
        {
            "qualification": "BSc",
            "field_of_study": "Computer Science",
            "institution": "University Example",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "met"
    assert len(result["evidence"]) == 1


def test_assess_qualification_unknown_without_education():
    result = assess_qualification(
        [],
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "unknown"


def test_assess_qualification_not_met_with_field_mismatch():
    education = [
        {
            "qualification": "BSc",
            "field_of_study": "Accounting",
            "institution": "University Example",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "not_met"


def test_normalize_field():
    assert normalize_field("Computer Science") == "computer science"
    assert normalize_field("Computer Sciences") == "computer science"
    assert normalize_field("Computing Science") == "computer science"
    assert normalize_field("IT") == "information technology"


def test_assess_qualification_with_field_alias():
    education = [
        {
            "qualification": "BSc",
            "field_of_study": "Computer Sciences",
            "institution": "University Example",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "met"


def test_assess_qualification_unknown_without_field():
    education = [
        {
            "qualification": "BSc",
            "field_of_study": None,
            "institution": "University Example",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "unknown"


def test_get_qualification_level_bachelor():
    assert get_qualification_level("BSc") == 3


def test_get_qualification_level_master():
    assert get_qualification_level("MSc") == 4


def test_get_qualification_level_unknown():
    assert get_qualification_level("Unknown qualification") is None


def test_compare_qualification_levels_met():
    assert compare_qualification_levels("MSc", "BSc") == "met"


def test_compare_qualification_levels_not_met():
    assert compare_qualification_levels("Diploma", "BSc") == "not_met"


def test_compare_qualification_levels_equal():
    assert compare_qualification_levels("BSc", "BSc") == "met"


def test_compare_qualification_levels_unknown():
    assert (
        compare_qualification_levels("Unknown qualification", "BSc")
        == "unknown"
    )


def test_assess_qualification_with_multiple_education_records():
    education = [
        {
            "qualification": "Diploma",
            "field_of_study": "Information Technology",
            "institution": "College Example",
        },
        {
            "qualification": "BSc",
            "field_of_study": "Computer Science",
            "institution": "University Example",
        },
        {
            "qualification": "MSc",
            "field_of_study": "Artificial Intelligence",
            "institution": "University of Mauritius",
        },
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "met"
    assert len(result["evidence"]) == 1
    assert result["evidence"][0]["qualification"] == "BSc"
    assert len(result["related_evidence"]) == 1


def test_assess_qualification_with_related_field():
    education = [
        {
            "qualification": "MSc",
            "field_of_study": "Artificial Intelligence",
            "institution": "University of Mauritius",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "unknown"
    assert result["evidence"] == []
    assert len(result["related_evidence"]) == 1
    assert (
        result["related_evidence"][0]["field_of_study"]
        == "Artificial Intelligence"
    )
    assert "Human review" in result["reason"]


def test_assess_qualification_with_related_it_degree():
    education = [
        {
            "qualification": "BSc (Hons) IT and Business Information Systems, Upper Second Class",
            "field_of_study": "IT and Business Information Systems",
            "institution": "Middlesex University",
        }
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "unknown"
    assert len(result["related_evidence"]) == 1


def test_assess_qualification_with_multiple_non_matching_records():
    education = [
        {
            "qualification": "BSc",
            "field_of_study": "Accounting",
            "institution": "University A",
        },
        {
            "qualification": "MSc",
            "field_of_study": "Artificial Intelligence",
            "institution": "University B",
        },
    ]

    result = assess_qualification(
        education,
        "Bachelor's degree",
        "Computer Science",
    )

    assert result["status"] == "unknown"
    assert result["evidence"] == []
    assert len(result["related_evidence"]) == 1


def test_classify_field_match_exact():
    assert (
        classify_field_match("Computer Science", "Computer Science")
        == "met"
    )


def test_classify_field_match_related_ai():
    assert (
        classify_field_match("Artificial Intelligence", "Computer Science")
        == "related"
    )


def test_classify_field_match_related_information_technology():
    assert (
        classify_field_match("Information Technology", "Computer Science")
        == "related"
    )


def test_classify_field_match_unrelated():
    assert (
        classify_field_match("Accounting", "Computer Science")
        == "not_met"
    )


def test_classify_field_match_unknown():
    assert classify_field_match("", "Computer Science") == "unknown"


def test_normalize_full_msc_cv_title():
    assert (
        normalize_qualification(
            "MSc Artificial Intelligence (Part-Time), Merit"
        )
        == "master"
    )


def test_normalize_full_bsc_cv_title():
    assert (
        normalize_qualification(
            "BSc (Hons) IT and Business Information Systems, Upper Second Class"
        )
        == "bachelor"
    )


def test_actual_msc_cv_qualification_level():
    assert (
        get_qualification_level(
            "MSc Artificial Intelligence (Part-Time), Merit"
        )
        == 4
    )


def test_actual_bsc_cv_qualification_level():
    assert (
        get_qualification_level(
            "BSc (Hons) IT and Business Information Systems, Upper Second Class"
        )
        == 3
    )



# --- Subject stated in the qualification title (synthetic data) -------------
#
# Matching is unchanged; these document why extracting the subject from
# a title such as "BSc (Hons) Computer Science" matters.

EMBEDDED_TITLE = "BSc (Hons) Computer Science"


def test_subject_extracted_from_title_meets_a_field_requirement():
    education = [
        {
            "qualification": EMBEDDED_TITLE,
            "field_of_study": "Computer Science",
            "institution": "University of Exampleton (fictional)",
        }
    ]

    result = assess_qualification(education, "Bachelor's degree", "Computer Science")

    assert result["status"] == "met"
    assert result["evidence"][0]["qualification"] == EMBEDDED_TITLE


def test_full_title_still_identifies_the_qualification_level():
    assert get_qualification_level(EMBEDDED_TITLE) == get_qualification_level("BSc")


def test_null_subject_cannot_meet_a_field_requirement():
    education = [
        {
            "qualification": EMBEDDED_TITLE,
            "field_of_study": None,
            "institution": "University of Exampleton (fictional)",
        }
    ]

    result = assess_qualification(education, "Bachelor's degree", "Computer Science")

    assert result["status"] == "unknown"


def test_qualification_without_a_stated_subject_meets_a_level_only_requirement():
    """No subject stated (field null) is fine when no field is required."""

    education = [
        {
            "qualification": "BSc (Hons)",
            "field_of_study": None,
            "institution": "Sample Institute of Technology (fictional)",
        }
    ]

    assert assess_qualification(education, "Bachelor's degree")["status"] == "met"
    assert (
        assess_qualification(education, "Bachelor's degree", "Computer Science")["status"]
        == "unknown"
    )


# --- Qualification level table (synthetic titles) ---------------------------

import pytest as _pytest

LEVEL_CASES = [
    # Previously correct: unchanged.
    ("BSc", "bachelor"),
    ("B.Sc.", "bachelor"),
    ("BSc (Hons) Computer Science", "bachelor"),
    ("BA", "bachelor"),
    ("B.A.", "bachelor"),
    ("BA (Hons) History", "bachelor"),
    ("Bachelor of Engineering", "bachelor"),
    ("Bachelor of Laws", "bachelor"),
    ("MSc", "master"),
    ("M.Sc.", "master"),
    ("MSc Data Science", "master"),
    ("MA", "master"),
    ("Master of Arts in History", "master"),
    ("Master of Business Administration", "master"),
    ("PhD", "doctorate"),
    ("Ph.D.", "doctorate"),
    ("Doctor of Philosophy", "doctorate"),
    ("Diploma in Accounting", "diploma"),
    ("Certificate in Project Management", "certificate"),
    ("  msc  ", "master"),
    # MA with a subject or with dots was read as a bachelor's degree.
    ("MA History", "master"),
    ("M.A.", "master"),
    ("M.A. English", "master"),
    ("MA (Hons) Economics", "master"),
    # Abbreviations that were not recognised.
    ("BEng", "bachelor"),
    ("B.Eng.", "bachelor"),
    ("BEng (Hons) Mechanical Engineering", "bachelor"),
    ("LLB", "bachelor"),
    ("LL.B.", "bachelor"),
    ("LLB (Hons) Law", "bachelor"),
    ("MEng", "master"),
    ("M.Eng.", "master"),
    ("MEng Electronic Engineering", "master"),
    ("LLM", "master"),
    ("LL.M.", "master"),
    ("MBA", "master"),
    ("M.B.A.", "master"),
    ("mba", "master"),
    # Capitalisation and parenthesised forms are still recognised.
    ("MENG", "master"),
    ("MEng(Hons)", "master"),
    ("MBA(Exec)", "master"),
    ("MA(Hons) History", "master"),
    ("M.A.(Hons)", "master"),
]


@_pytest.mark.parametrize(("title", "expected"), LEVEL_CASES)
def test_qualification_level_table(title, expected):
    assert normalize_qualification(title) == expected


@_pytest.mark.parametrize(
    "title",
    [
        # Subject names are never read as qualification abbreviations.
        "Mathematics",
        "Marketing",
        "Management",
        "Bengali",
        "Banking",
        "Ballet",
        "Biology",
        "Law",
        "Engineering",
        "Marketing BA",
        # Out of scope for this change: still unknown, never guessed.
        "DPhil",
        "B Sc",
        "Masters",
        "Higher National Diploma",
        "Unknown qualification",
        # Title-case names are not read as MEng, BEng or MBA.
        "Meng Zhou Studies",
        "Mba Studies",
        "Beng Huat",
        "Meng",
        "Mba",
    ],
)
def test_unrecognised_titles_stay_unknown(title):
    assert get_qualification_level(title) is None


def test_ma_with_subject_meets_a_masters_requirement():
    assert compare_qualification_levels("MA History", "Master's degree") == "met"
    assert compare_qualification_levels("M.A. English", "PhD") == "not_met"


def test_new_abbreviations_compare_at_their_levels():
    assert compare_qualification_levels("BEng", "Bachelor's degree") == "met"
    assert compare_qualification_levels("BEng", "Master's degree") == "not_met"
    assert compare_qualification_levels("LLB", "Bachelor's degree") == "met"
    assert compare_qualification_levels("MEng", "Master's degree") == "met"
    assert compare_qualification_levels("LLM", "Master's degree") == "met"
    assert compare_qualification_levels("MBA", "PhD") == "not_met"
