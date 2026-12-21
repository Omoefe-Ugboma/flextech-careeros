"""
The CV entries cited as evidence, returned with an application for the
review screen (milestone 3, phase 3.1). Only cited entries, never the
whole CV snapshot, contact details or locations. The AI is faked: no
network, no paid calls. All data is synthetic.
"""

import json

import pytest

from app.models import JobApplication
from app.services.job_application.review import build_evidence_sources

from test_application_generation import (  # noqa: F401  (fixtures)
    application,
    fake_ai,
    generate,
    state,
)
from test_job_applications import (  # noqa: F401  (fixtures)
    ENDPOINT,
    add_approval,
    create,
    job_seeker,
)


CV_SNAPSHOT = {
    "full_name": "Alex Sample",
    "professional_headline": "Backend Developer",
    "professional_summary": "Builds APIs with Python.",
    "skills": ["Python", "FastAPI", "PostgreSQL"],
    "education": [{"institution": "Example University", "qualification": "BSc", "field_of_study": "Computer Science"}],
    "work_experience": [
        {
            "job_title": "Developer",
            "company": "Example Ltd",
            "start_date": "2019",
            "end_date": "2023",
            "responsibilities": ["Built REST APIs.", "Mentored two juniors."],
        }
    ],
    "projects": [{"name": "Job Board", "description": "A small job board.", "technologies": ["React", "Python"]}],
    "certifications": [],
}


def content_citing(*source_ids):
    return {
        "cover_letter": "Dear team.",
        "fit_points": [
            {
                "id": f"fp{n}",
                "text": "Statement.",
                "requirement": {"id": "required_skills[0]", "text": "Python"},
                "evidence": [{"source_id": source_id, "quote": "quote"}],
            }
            for n, source_id in enumerate(source_ids, start=1)
        ],
    }


# ---------------------------------------------------------------------
# build_evidence_sources (pure)
# ---------------------------------------------------------------------


def test_only_cited_entries_are_returned_in_citation_order():
    sources = build_evidence_sources(content_citing("skills[1]", "projects[0]", "professional_summary"), CV_SNAPSHOT)

    assert list(sources) == ["skills[1]", "projects[0]", "professional_summary"]
    assert sources["skills[1]"] == {"section": "skills", "fields": {"text": "FastAPI"}, "parent": None}
    assert sources["projects[0]"] == {
        "section": "projects",
        "fields": {"name": "Job Board", "description": "A small job board.", "technologies": "React, Python"},
        "parent": None,
    }
    assert sources["professional_summary"]["section"] == "professional_summary"


def test_responsibility_has_its_job_as_parent():
    sources = build_evidence_sources(content_citing("work_experience[0].responsibilities[1]"), CV_SNAPSHOT)

    assert sources == {
        "work_experience[0].responsibilities[1]": {
            "section": "work_experience",
            "fields": {"text": "Mentored two juniors."},
            "parent": {"job_title": "Developer", "company": "Example Ltd", "start_date": "2019", "end_date": "2023"},
        }
    }


def test_entry_cited_twice_appears_once():
    content = content_citing("skills[0]", "skills[0]")
    content["fit_points"][0]["evidence"].append({"source_id": "skills[0]", "quote": "x"})

    assert list(build_evidence_sources(content, CV_SNAPSHOT)) == ["skills[0]"]


@pytest.mark.parametrize("content", [None, {}, {"cover_letter": "x", "fit_points": []}])
def test_no_citations_gives_an_empty_mapping(content):
    assert build_evidence_sources(content, CV_SNAPSHOT) == {}


@pytest.mark.parametrize(
    "content",
    [
        "not a dict",
        {"fit_points": "not a list of points"},
        {"fit_points": ["not a point", {"evidence": "not a list"}]},
        {"fit_points": [{"evidence": ["not a reference", {"source_id": 7}, {}]}]},
    ],
)
def test_malformed_content_never_fails_a_read(content):
    assert build_evidence_sources(content, CV_SNAPSHOT) == {}


@pytest.mark.parametrize(
    "fit_points",
    [5, 0, True, False, 1.5, {"fp1": {}}, object()],
    ids=["int", "zero", "true", "false", "float", "dict", "object"],
)
def test_non_list_fit_points_give_no_sources(fit_points):
    assert build_evidence_sources({"fit_points": fit_points}, CV_SNAPSHOT) == {}


@pytest.mark.parametrize(
    "evidence",
    [3, True, 2.5, "skills[0]", {"source_id": "skills[0]"}, None],
    ids=["int", "bool", "float", "string", "dict", "none"],
)
def test_non_list_evidence_is_skipped_and_valid_points_still_count(evidence):
    content = content_citing("skills[1]")
    content["fit_points"].insert(0, {"id": "fp0", "evidence": evidence})

    sources = build_evidence_sources(content, CV_SNAPSHOT)

    # The malformed point is skipped; the valid one is returned as before.
    assert sources == {"skills[1]": {"section": "skills", "fields": {"text": "FastAPI"}, "parent": None}}


@pytest.mark.parametrize(
    "snapshot",
    [None, [], ["skills"], "snapshot", 7, True],
    ids=["none", "empty-list", "list", "string", "int", "bool"],
)
def test_non_dict_snapshot_gives_no_sources(snapshot):
    assert build_evidence_sources(content_citing("skills[0]"), snapshot) == {}


@pytest.mark.parametrize(
    "section_values",
    [
        {"skills": 7},
        {"education": 3},
        {"work_experience": True},
        {"work_experience": [{"job_title": "Developer", "responsibilities": 4}]},
        {"projects": [{"name": "Job Board", "technologies": 9}]},
    ],
    ids=["int-skills", "int-education", "bool-work", "int-responsibilities", "int-technologies"],
)
def test_snapshot_section_of_the_wrong_type_gives_no_sources(section_values):
    snapshot = {**CV_SNAPSHOT, **section_values}

    assert build_evidence_sources(content_citing("skills[0]"), snapshot) == {}


def test_valid_content_is_returned_exactly_as_before():
    content = content_citing(
        "skills[0]",
        "work_experience[0]",
        "work_experience[0].responsibilities[0]",
        "education[0]",
        "projects[0]",
        "professional_headline",
    )

    assert build_evidence_sources(content, CV_SNAPSHOT) == {
        "skills[0]": {"section": "skills", "fields": {"text": "Python"}, "parent": None},
        "work_experience[0]": {
            "section": "work_experience",
            "fields": {"job_title": "Developer", "company": "Example Ltd", "start_date": "2019", "end_date": "2023"},
            "parent": None,
        },
        "work_experience[0].responsibilities[0]": {
            "section": "work_experience",
            "fields": {"text": "Built REST APIs."},
            "parent": {"job_title": "Developer", "company": "Example Ltd", "start_date": "2019", "end_date": "2023"},
        },
        "education[0]": {
            "section": "education",
            "fields": {
                "qualification": "BSc",
                "field_of_study": "Computer Science",
                "institution": "Example University",
            },
            "parent": None,
        },
        "projects[0]": {
            "section": "projects",
            "fields": {"name": "Job Board", "description": "A small job board.", "technologies": "React, Python"},
            "parent": None,
        },
        "professional_headline": {
            "section": "professional_headline",
            "fields": {"text": "Backend Developer"},
            "parent": None,
        },
    }


@pytest.mark.parametrize(
    "source_id",
    [
        "skills[9]",
        "full_name",
        "email",
        "phone",
        "location",
        "work_experience[0].location",
        "work_experience[3].responsibilities[0]",
        "",
    ],
)
def test_ids_that_are_not_quotable_entries_are_left_out(source_id):
    assert build_evidence_sources(content_citing(source_id), CV_SNAPSHOT) == {}


def test_contact_and_location_fields_are_never_returned():
    # Even if a snapshot held them (snapshots are built without them).
    snapshot = {
        **CV_SNAPSHOT,
        "email": "alex.private@example.com",
        "phone": "+230 5777 1234",
        "location": "Port Louis",
        "work_experience": [
            {**CV_SNAPSHOT["work_experience"][0], "location": "Curepipe", "email": "work.private@example.com"}
        ],
    }
    content = content_citing(
        "work_experience[0]",
        "work_experience[0].responsibilities[0]",
        "email",
        "phone",
        "location",
        "full_name",
    )

    sources = build_evidence_sources(content, snapshot)

    assert list(sources) == ["work_experience[0]", "work_experience[0].responsibilities[0]"]
    text = json.dumps(sources)
    for private in (
        "alex.private@example.com",
        "+230 5777 1234",
        "Port Louis",
        "Curepipe",
        "work.private@example.com",
        "Alex Sample",
        '"location"',
        '"email"',
        '"phone"',
    ):
        assert private not in text


def test_snapshot_is_not_modified():
    snapshot = json.loads(json.dumps(CV_SNAPSHOT))

    sources = build_evidence_sources(content_citing("work_experience[0].responsibilities[0]"), snapshot)
    sources["work_experience[0].responsibilities[0]"]["parent"]["company"] = "Changed"

    assert snapshot == CV_SNAPSHOT


# ---------------------------------------------------------------------
# Through the API
# ---------------------------------------------------------------------

EXPECTED_AFTER_GENERATION = {
    # From the fake AI's output in test_application_generation; the
    # invented "Led a team" point (work_experience[0]) is dropped, so
    # its entry is not returned.
    "skills[0]": {"section": "skills", "fields": {"text": "Python"}, "parent": None},
    "skills[1]": {"section": "skills", "fields": {"text": "FastAPI"}, "parent": None},
    "work_experience[0].responsibilities[0]": {
        "section": "work_experience",
        "fields": {"text": "Built REST APIs."},
        "parent": {"job_title": "Developer", "company": "Example Ltd"},
    },
}


def test_new_application_has_no_evidence_sources(client, application):
    application_id, headers = application

    body = client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()

    assert body["content"] is None
    assert body["evidence_sources"] == {}


def test_generated_application_returns_only_cited_entries(client, application, fake_ai):
    application_id, headers = application

    generated = generate(client, headers, application_id, 0).json()
    read = client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()

    assert generated["evidence_sources"] == read["evidence_sources"] == EXPECTED_AFTER_GENERATION

    # Every cited source is returned, and nothing else.
    cited = {evidence["source_id"] for fit_point in read["content"]["fit_points"] for evidence in fit_point["evidence"]}
    assert set(read["evidence_sources"]) == cited


def test_uncited_cv_data_and_contact_details_are_not_returned(client, test_db, application, fake_ai):
    application_id, headers = application
    generate(client, headers, application_id, 0)

    response = client.get(f"{ENDPOINT}/{application_id}", headers=headers)
    sources_text = json.dumps(response.json()["evidence_sources"])

    # Uncited parts of the approved CV.
    for uncited in (
        "PostgreSQL",
        "Example University",
        "Computer Science",
        "Builds APIs with Python",
        "Backend Developer",
    ):
        assert uncited not in sources_text
    # The CV's work location ("Remote") is not returned with its entry.
    # (The job's own location, also "Remote" here, is in the existing
    # job summary on purpose, so it is checked only within the sources.)
    assert "Remote" not in sources_text
    assert '"location"' not in sources_text
    # Never anywhere in the response: contact details, home location, name.
    for private in ("alex.sample@example.com", "+230 5555 0000", "Port Louis", "Alex Sample"):
        assert private not in response.text
    # The CV snapshot itself is still never returned.
    assert "cv_snapshot" not in response.json()
    assert "job_snapshot" not in response.json()


def test_sources_come_from_the_stored_snapshot(client, test_db, application, fake_ai):
    """Sources are read from the application's own snapshot, so a later
    change to the CV record cannot change them."""

    application_id, headers = application
    generate(client, headers, application_id, 0)

    stored = test_db.get(JobApplication, application_id)
    snapshot = json.loads(json.dumps(stored.cv_snapshot))
    snapshot["skills"][1] = "Django"
    stored.cv_snapshot = snapshot
    test_db.commit()

    body = client.get(f"{ENDPOINT}/{application_id}", headers=headers).json()

    assert body["evidence_sources"]["skills[1]"]["fields"] == {"text": "Django"}


@pytest.mark.parametrize(
    "column, value",
    [
        ("content", {"cover_letter": "Dear team.", "fit_points": 5}),
        ("content", {"cover_letter": "Dear team.", "fit_points": [{"id": "fp1", "evidence": 3}]}),
        ("cv_snapshot", {"skills": 7, "work_experience": True}),
    ],
    ids=["int-fit-points", "int-evidence", "malformed-snapshot"],
)
def test_malformed_stored_data_does_not_break_the_read(client, test_db, application, fake_ai, column, value):
    application_id, headers = application
    generate(client, headers, application_id, 0)

    stored = test_db.get(JobApplication, application_id)
    setattr(stored, column, value)
    test_db.commit()

    response = client.get(f"{ENDPOINT}/{application_id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["evidence_sources"] == {}


def test_withdrawn_application_still_shows_its_sources(client, application, fake_ai):
    application_id, headers = application
    generate(client, headers, application_id, 0)

    body = client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=headers).json()

    assert body["status"] == "withdrawn"
    assert body["evidence_sources"] == EXPECTED_AFTER_GENERATION


def test_list_and_history_are_unchanged(client, test_db, job_seeker, application, fake_ai):
    user, *_ = job_seeker
    application_id, headers = application
    generate(client, headers, application_id, 0)
    add_approval(test_db, state(test_db, application_id), user.id)

    [summary] = client.get(ENDPOINT, headers=headers).json()
    history = client.get(f"{ENDPOINT}/{application_id}/history", headers=headers).json()

    assert "evidence_sources" not in summary
    assert "evidence_sources" not in history["approvals"][0]


def test_other_users_application_is_still_not_found(client, test_db, application, authenticated_client, fake_ai):
    application_id, headers = application
    generate(client, headers, application_id, 0)
    _, other_headers = authenticated_client(email="other@example.com")

    response = client.get(f"{ENDPOINT}/{application_id}", headers=other_headers)

    assert response.status_code == 404
    assert "Built REST APIs" not in response.text
