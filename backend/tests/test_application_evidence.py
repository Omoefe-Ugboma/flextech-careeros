"""
Evidence checks for generated application content (pure functions).
All data is synthetic.
"""

import pytest

from app.integrations.openai_client import InvalidAIResponseError
from app.schemas.application_generation import (
    ApplicationGenerationOutput,
    EvidenceReference,
    GeneratedFitPoint,
)
from app.services.job_application.evidence import (
    GeneratedContentRejectedError,
    iter_cv_items,
    iter_job_requirements,
    validate_generation,
)


CV_SNAPSHOT = {
    "full_name": "Alex Sample",
    "professional_headline": "Backend Developer",
    "professional_summary": "Builds reliable APIs with Python.",
    "skills": ["Python", "FastAPI", ""],
    "education": [
        {
            "institution": "Example University",
            "qualification": "BSc",
            "field_of_study": "Computer Science",
            "start_date": "2015",
            "end_date": "2018",
        }
    ],
    "work_experience": [
        {
            "job_title": "Developer",
            "company": "Example Ltd",
            "start_date": "2019",
            "end_date": "2023",
            "responsibilities": ["Built REST APIs with FastAPI.", "Mentored two juniors."],
        }
    ],
    "projects": [
        {"name": "Job Board", "description": "A small job board.", "technologies": ["React", "Python"]}
    ],
    "certifications": [{"name": "AWS Cloud Practitioner", "issuing_organization": "AWS"}],
}

JOB_SNAPSHOT = {
    "job_title": "Python Backend Developer",
    "company_name": "Example Company",
    "location": "Remote",
    "original_description": "Full text that is never used for checks.",
    "extracted_data": {
        "required_skills": ["Python", "FastAPI"],
        "preferred_skills": ["React"],
        "qualifications": ["Bachelor's degree in Computer Science"],
        "responsibilities": ["Build APIs."],
        "experience_requirement": "At least 3 years",
        "employment_type": "Full-time",
    },
}


def point(statement, requirement_id, *evidence):
    return GeneratedFitPoint(
        statement=statement,
        requirement_id=requirement_id,
        evidence=[EvidenceReference(source_id=s, quote=q) for s, q in evidence],
    )


def output(*points, cover_letter="Dear Hiring Manager, ..."):
    return ApplicationGenerationOutput(cover_letter=cover_letter, fit_points=list(points))


def validate(*points, **kwargs):
    return validate_generation(output(*points, **kwargs), CV_SNAPSHOT, JOB_SNAPSHOT)


# ---------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------

def test_cv_labels_cover_every_quotable_item():
    items = dict(iter_cv_items(CV_SNAPSHOT))

    assert list(items) == [
        "professional_headline",
        "professional_summary",
        "skills[0]",
        "skills[1]",
        "education[0]",
        "work_experience[0]",
        "work_experience[0].responsibilities[0]",
        "work_experience[0].responsibilities[1]",
        "projects[0]",
        "certifications[0]",
    ]
    assert items["projects[0]"]["technologies"] == "React, Python"
    # The name is not evidence; empty values are skipped.
    assert "full_name" not in items
    assert "skills[2]" not in items


def test_cv_labels_never_include_location_fields():
    snapshot = {
        "work_experience": [{"job_title": "Developer", "location": "Curepipe"}],
        "location": "Port Louis",
    }

    items = dict(iter_cv_items(snapshot))

    assert items == {"work_experience[0]": {"job_title": "Developer"}}


def test_job_requirement_labels_come_from_extracted_data_only():
    requirements = dict(iter_job_requirements(JOB_SNAPSHOT))

    assert requirements == {
        "required_skills[0]": "Python",
        "required_skills[1]": "FastAPI",
        "preferred_skills[0]": "React",
        "qualifications[0]": "Bachelor's degree in Computer Science",
        "responsibilities[0]": "Build APIs.",
        "experience_requirement": "At least 3 years",
    }


# ---------------------------------------------------------------------
# Accepted content
# ---------------------------------------------------------------------

def test_valid_point_is_kept_with_requirement_text_from_snapshot():
    content, counts = validate(
        point(
            "  Builds APIs with FastAPI.  ",
            "required_skills[1]",
            ("skills[1]", "fastapi"),
            ("work_experience[0].responsibilities[0]", "built   REST apis"),
        )
    )

    assert content == {
        "cover_letter": "Dear Hiring Manager, ...",
        "fit_points": [
            {
                "id": "fp1",
                "text": "Builds APIs with FastAPI.",
                "requirement": {"id": "required_skills[1]", "text": "FastAPI"},
                "evidence": [
                    {"source_id": "skills[1]", "quote": "fastapi"},
                    {"source_id": "work_experience[0].responsibilities[0]", "quote": "built REST apis"},
                ],
            }
        ],
    }
    assert counts == {
        "fit_points_returned": 1,
        "fit_points_kept": 1,
        "fit_points_dropped": 0,
        "evidence_dropped": 0,
        "statements_rejected": 0,
    }


def test_zero_valid_points_is_a_valid_result():
    content, counts = validate()

    assert content["fit_points"] == []
    assert counts["fit_points_kept"] == 0


# ---------------------------------------------------------------------
# Rejected references
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "source_id, quote",
    [
        ("skills[9]", "Python"),                                # invented label
        ("work_experience[5]", "Developer"),                    # invented entry
        ("skills[0]", "Rust"),                                  # not in the item
        ("work_experience[0]", "Led a team of 10"),             # invented claim
        ("skills[0]", "Py"),                                    # too short
        ("work_experience[0]", "vel"),                          # inside "Developer"
        ("work_experience[0]", "Dev"),                          # start of a word
        ("work_experience[0]", "eloper"),                       # end of a word
        ("work_experience[0].responsibilities[1]", "REST APIs"),  # in a different entry
        ("work_experience[0].responsibilities[0]", "a"),        # no word of 4+ letters
        ("professional_summary", "[email removed]"),            # masked text
        ("education[0]", "BSc Computer Science"),               # joins two fields
        ("full_name", "Alex Sample"),                           # not evidence
        ("work_experience[0]", "Curepipe"),                     # location
    ],
)
def test_unsupported_evidence_is_dropped(source_id, quote):
    content, counts = validate(
        point("Has the skill.", "required_skills[0]", (source_id, quote))
    )

    assert content["fit_points"] == []
    assert counts["evidence_dropped"] == 1
    assert counts["fit_points_dropped"] == 1


def test_invalid_evidence_is_dropped_and_valid_evidence_kept():
    content, counts = validate(
        point(
            "Uses Python.",
            "required_skills[0]",
            ("skills[0]", "Python"),
            ("skills[7]", "Python"),
            ("skills[0]", "python"),  # duplicate of the first
        )
    )

    assert content["fit_points"][0]["evidence"] == [{"source_id": "skills[0]", "quote": "Python"}]
    assert counts["evidence_dropped"] == 2


@pytest.mark.parametrize(
    "requirement_id",
    ["required_skills[7]", "location", "original_description", "employment_type", ""],
)
def test_unknown_requirement_drops_the_point(requirement_id):
    content, counts = validate(point("Uses Python.", requirement_id, ("skills[0]", "Python")))

    assert content["fit_points"] == []
    assert counts["fit_points_dropped"] == 1


def test_empty_statement_drops_the_point():
    content, _ = validate(point("   ", "required_skills[0]", ("skills[0]", "Python")))

    assert content["fit_points"] == []


def test_duplicate_points_are_dropped():
    first = point("Uses Python.", "required_skills[0]", ("skills[0]", "Python"))
    again = point("Python, again.", "required_skills[0]", ("skills[0]", "python"))

    content, counts = validate(first, again)

    assert [p["text"] for p in content["fit_points"]] == ["Uses Python."]
    assert counts["fit_points_dropped"] == 1


def test_at_most_five_points_are_kept():
    points = [
        point(f"Point {n}.", requirement, ("skills[0]", "Python"))
        for n, requirement in enumerate(
            ["required_skills[0]", "required_skills[1]", "preferred_skills[0]",
             "qualifications[0]", "responsibilities[0]", "experience_requirement"],
            start=1,
        )
    ]

    content, counts = validate(*points)

    assert [p["id"] for p in content["fit_points"]] == ["fp1", "fp2", "fp3", "fp4", "fp5"]
    assert counts == {
        "fit_points_returned": 6,
        "fit_points_kept": 5,
        "fit_points_dropped": 1,
        "evidence_dropped": 0,
        "statements_rejected": 0,
    }


def test_long_statement_is_shortened_at_a_word_boundary():
    statement = "Python " * 100  # 700 characters

    content, _ = validate(point(statement, "required_skills[0]", ("skills[0]", "Python")))

    text = content["fit_points"][0]["text"]
    assert len(text) <= 500
    assert text.endswith("Python")


@pytest.mark.parametrize("cover_letter", ["", "   ", "x" * 5001])
def test_empty_or_overlong_cover_letter_is_invalid(cover_letter):
    with pytest.raises(InvalidAIResponseError) as exc_info:
        validate(cover_letter=cover_letter)

    # A fixed message, never the generated text.
    assert str(exc_info.value) == "The generated cover letter is empty or too long."


def test_cover_letter_is_trimmed():
    content, _ = validate(cover_letter="  Dear Hiring Manager.  ")

    assert content["cover_letter"] == "Dear Hiring Manager."


# ---------------------------------------------------------------------
# Whole-word matching
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "source_id, quote",
    [
        ("work_experience[0]", "Developer"),
        ("work_experience[0]", "example ltd"),
        ("work_experience[0].responsibilities[0]", "REST APIs with FastAPI."),
        ("work_experience[0].responsibilities[1]", "Mentored two juniors"),
        ("certifications[0]", "Cloud Practitioner"),
    ],
)
def test_whole_word_quotes_from_the_cited_entry_are_kept(source_id, quote):
    content, _ = validate(point("Relevant.", "required_skills[0]", (source_id, quote)))

    assert content["fit_points"][0]["evidence"] == [{"source_id": source_id, "quote": quote}]


def test_quote_of_only_short_words_is_dropped_even_if_exact():
    # Documented consequence: a skill shorter than four characters
    # (for example "AWS") cannot be quoted on its own.
    snapshot = {**CV_SNAPSHOT, "skills": ["AWS", "Go"]}
    out = output(point("Uses AWS.", "required_skills[0]", ("skills[0]", "AWS")))

    content, counts = validate_generation(out, snapshot, JOB_SNAPSHOT)

    assert content["fit_points"] == []
    assert counts["evidence_dropped"] == 1


def test_matching_text_does_not_prove_relevance():
    """A real quote is kept even if it does not support the statement:
    the candidate judges relevance on the review screen."""

    content, _ = validate(
        point("Ran Kubernetes clusters for ten years.", "required_skills[0]", ("skills[0]", "Python"))
    )

    assert len(content["fit_points"]) == 1


# ---------------------------------------------------------------------
# Text that must never be saved
# ---------------------------------------------------------------------

UNSAVABLE = [
    ("Reach me at [email removed].", "mask_placeholder"),
    ("Call [phone removed] any time.", "mask_placeholder"),
    ("Regards, [Your Name]", "bracket_placeholder"),
    ("I am excited to join [Company].", "bracket_placeholder"),
    ("Dear {{hiring_manager}},", "brace_placeholder"),
    ("Email me: alex.invented@example.com", "email_address"),
    ("Call +230 5777 1234.", "phone_number"),
    ("My number is 5777 1234.", "phone_number"),
    ("Office line 212 3456.", "phone_number"),
    ("Phone +44 20 7946 0958", "phone_number"),
]


@pytest.mark.parametrize("text, category", UNSAVABLE)
def test_cover_letter_with_unsavable_text_is_rejected(text, category):
    with pytest.raises(GeneratedContentRejectedError) as exc_info:
        validate(cover_letter=f"Dear team, I build APIs. {text}")

    assert exc_info.value.category == category
    # Fixed message: never the generated text.
    assert str(exc_info.value) == "The generated content contains text that cannot be saved."
    assert text not in str(exc_info.value)


@pytest.mark.parametrize("text, category", UNSAVABLE)
def test_fit_point_with_unsavable_statement_is_dropped(text, category):
    content, counts = validate(
        point(f"Uses Python. {text}", "required_skills[0]", ("skills[0]", "Python")),
        point("Uses FastAPI.", "required_skills[1]", ("skills[1]", "FastAPI")),
    )

    assert [p["text"] for p in content["fit_points"]] == ["Uses FastAPI."]
    assert counts["statements_rejected"] == 1
    assert counts["fit_points_dropped"] == 1


def test_unsavable_text_past_the_length_limit_still_drops_the_point():
    statement = "Python " * 80 + "[Your Name]"  # beyond 500 characters

    content, counts = validate(point(statement, "required_skills[0]", ("skills[0]", "Python")))

    assert content["fit_points"] == []
    assert counts["statements_rejected"] == 1


@pytest.mark.parametrize(
    "text",
    [
        "I worked there from 2019 - 2021 and from 01.2022 - 12.2023.",
        "The project shipped on 2021-03-15.",
        "I cut costs by 40% for a team of 12 using Python 3.11.",
        "I hold ISO 27001 training and 3-5 years of API experience.",
        "My role (2019 to 2021) covered C++ and C# work.",
    ],
)
def test_ordinary_dates_and_numbers_are_accepted(text):
    content, _ = validate(
        point(text, "required_skills[0]", ("skills[0]", "Python")),
        cover_letter=f"Dear team. {text}",
    )

    assert content["cover_letter"].endswith(text)
    assert content["fit_points"][0]["text"] == text


# ---------------------------------------------------------------------
# Quantities written with space-separated thousands
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "text",
    [
        "I grew the platform to 1 000 000 users.",
        "I managed a budget of 1 250 000 rupees.",
        "Our API served 10 000 000 requests a day.",
    ],
)
def test_space_grouped_quantities_are_saved(text):
    content, counts = validate(
        point(text, "required_skills[0]", ("skills[0]", "Python")),
        cover_letter=f"Dear team. {text}",
    )

    assert content["cover_letter"] == f"Dear team. {text}"
    assert content["fit_points"][0]["text"] == text
    assert counts["statements_rejected"] == 0


@pytest.mark.parametrize(
    "phone",
    [
        "+230 5777 1234",
        "(+230) 5777 1234",
        "5777 1234",
        "212 3456",
        "+33 123 456 789",
        "020 794 609",
        "+44 20 7946 0958",
        "+1 (555) 123-4567",
    ],
)
def test_phone_numbers_beside_quantities_are_still_rejected(phone):
    text = f"I grew the platform to 1 000 000 users. Call me on {phone}."

    with pytest.raises(GeneratedContentRejectedError) as exc_info:
        validate(cover_letter=f"Dear team. {text}")
    assert exc_info.value.category == "phone_number"

    content, counts = validate(point(text, "required_skills[0]", ("skills[0]", "Python")))
    assert content["fit_points"] == []
    assert counts["statements_rejected"] == 1
