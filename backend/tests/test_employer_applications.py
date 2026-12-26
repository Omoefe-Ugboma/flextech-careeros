"""Applications sent to employers and the employer's pipeline
(services/employer_applications.py). Synthetic data; the AI is a stand-in."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models import ApplicationTrackingEvent, Candidate, JobDescription
from app.models.audit_event import AuditEvent
from app.models.account_deletion_request import AccountDeletionRequest
from app.models.employer_application import EmployerApplication, EmployerApplicationEvent
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import account_export
from app.services.auth.token import create_access_token
from app.services.career.insights import build_notifications

from test_application_approval import approve_body, read
from test_application_editing import edit, generated  # noqa: F401  (fixture)
from test_application_generation import application, fake_ai  # noqa: F401  (fixtures)
from test_job_applications import ENDPOINT, job_seeker  # noqa: F401  (fixtures)


def headers_for(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)


@pytest.fixture
def team(test_db, job_seeker):  # noqa: F811
    """The job's own organisation, and another one; a member of each."""
    job = job_seeker[4]
    people = {}
    for key in ("own", "other"):
        org = Organization(name=f"{key} org", company_email=f"hr@{key}.example.org", is_active=True, is_verified=True)
        person = User(email=f"rec@{key}.example.org", full_name=f"{key} recruiter", hashed_password="x", is_active=True,
                      is_verified=True)  # fmt: skip
        test_db.add_all([org, person])
        test_db.flush()
        test_db.add(
            OrganizationMembership(
                user_id=person.id, organization_id=org.id, role="recruiter", membership_status="active"
            )
        )
        people[key] = (org.id, headers_for(person))
    test_db.get(JobDescription, job.id).organization_id = people["own"][0]
    test_db.commit()
    return people


@pytest.fixture
def approved(client, test_db, team, generated):  # noqa: F811
    application_id, headers, _ = generated
    body = approve_body(client, headers, read(client, headers, application_id)).json()
    assert body["status"] == "approved", body
    return application_id, headers, body


def send(client, approved, version=None):
    application_id, headers, body = approved
    return client.post(
        f"{ENDPOINT}/{application_id}/employer",
        headers=headers,
        json={"content_version": version or body["content_version"]},
    )


def received(client, team, who="own", org="own", suffix="", **params):
    return client.get(f"/api/v1/organizations/{team[org][0]}/applications{suffix}", headers=team[who][1], params=params)


def move(client, team, record_id, expected, stage, who="own", **extra):
    return client.post(
        f"/api/v1/organizations/{team[who][0]}/applications/{record_id}/stage",
        headers=team[who][1],
        json={"expected_stage": expected, "stage": stage, **extra},
    )


def test_an_approved_application_reaches_the_employer_exactly_as_approved(client, test_db, team, approved):
    before = client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=approved[1]).json()
    assert before == {"sent": None, "can_send": True, "reason_code": None, "reason": None}
    assert received(client, team).json()["total"] == 0

    sent = send(client, approved)
    assert sent.status_code == 200, sent.text
    assert sent.json()["sent"]["stage"] == "received"

    listed = received(client, team).json()
    assert listed["total"] == 1 and listed["counts"]["received"] == 1
    detail = received(client, team, suffix=f"/{listed['items'][0]['id']}").json()
    assert detail["cover_letter"] == approved[2]["content"]["cover_letter"]
    assert detail["fit_points"] == [p["text"] for p in approved[2]["content"]["fit_points"]]
    candidate = test_db.scalar(select(Candidate))
    assert (detail["candidate_name"], detail["email"]) == (candidate.full_name, candidate.email)
    assert "email" not in detail["cv"] and detail["cv"]["skills"]
    # The candidate's own timeline says so once.
    stages = test_db.scalars(select(ApplicationTrackingEvent.stage)).all()
    assert stages == ["submitted"]
    # Twice is the same as once.
    assert send(client, approved).status_code == 200
    assert test_db.scalar(select(func.count()).select_from(EmployerApplication)) == 1


def test_later_edits_are_not_sent(client, team, approved):
    send(client, approved)
    letter = approved[2]["content"]["cover_letter"]
    changed = edit(client, approved[1], approved[0], approved[2]["content_version"], cover_letter=letter + "\n\nMore.")
    assert changed.status_code == 200, changed.text
    record = received(client, team).json()["items"][0]["id"]
    assert received(client, team, suffix=f"/{record}").json()["cover_letter"] == letter
    again = send(client, approved, version=changed.json()["content_version"])
    assert (again.status_code, again.json()["code"]) == (409, "already_sent")


def test_only_an_approved_current_version_can_be_sent(client, test_db, team, generated):  # noqa: F811
    application_id, headers, body = generated
    draft = send(client, (application_id, headers, body))
    assert (draft.status_code, draft.json()["code"]) == (409, "not_approved")
    approved_body = approve_body(client, headers, read(client, headers, application_id)).json()
    stale = send(client, (application_id, headers, approved_body), version=99)
    assert (stale.status_code, stale.json()["code"]) == (409, "content_version_conflict")
    assert test_db.scalar(select(func.count()).select_from(EmployerApplication)) == 0


@pytest.mark.parametrize(
    "change, code",
    [
        (lambda db, job, org: setattr(job, "visibility_status", "archived"), "job_not_eligible"),
        (lambda db, job, org: setattr(org, "is_active", False), "employer_unavailable"),
        (lambda db, job, org: setattr(org, "is_verified", False), "employer_unavailable"),
        (lambda db, job, org: setattr(org, "company_email", "x@harbourline.demo.example.com"), "demonstration_vacancy"),
    ],
)
def test_who_cannot_be_sent_to(client, test_db, team, approved, change, code):
    job = test_db.scalar(select(JobDescription).where(JobDescription.organization_id == team["own"][0]))
    change(test_db, job, test_db.get(Organization, team["own"][0]))
    test_db.commit()
    status = client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=approved[1]).json()
    assert (status["can_send"], status["reason_code"]) == (False, code)
    refused = send(client, approved)
    assert (refused.status_code, refused.json()["code"]) == (409, code)
    assert test_db.scalar(select(func.count()).select_from(EmployerApplication)) == 0


def test_an_organisation_with_a_demonstration_member_receives_no_real_application(client, test_db, team, approved):
    """Anyone can open a demonstration person, whatever organisation they are in."""
    visitor = User(email="idris.fenmoor@harbourline.demo.example.com", hashed_password="x", is_active=True,
                   is_verified=True)  # fmt: skip
    test_db.add(visitor)
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=visitor.id, organization_id=team["own"][0], role="recruiter", membership_status="active"
        )
    )
    test_db.commit()
    assert send(client, approved).json()["code"] == "demonstration_vacancy"


def test_another_organisation_and_another_candidate_get_nothing(client, test_db, team, approved, authenticated_client):
    send(client, approved)
    record = received(client, team).json()["items"][0]["id"]
    # The other organisation: its own list is empty, and ids are useless.
    assert received(client, team, who="other", org="other").json()["total"] == 0
    assert received(client, team, who="other", org="other", suffix=f"/{record}").status_code == 404
    assert received(client, team, who="other", org="own", suffix=f"/{record}").status_code == 403
    assert received(client, team, who="other", org="own").status_code == 403
    assert move(client, team, record, "received", "hired", who="other").status_code == 404
    note = client.post(
        f"/api/v1/organizations/{team['other'][0]}/applications/{record}/notes",
        headers=team["other"][1],
        json={"note": "x"},
    )
    assert note.status_code == 404
    # Another candidate, and a candidate asking as an employer.
    _, stranger = authenticated_client(email="stranger@example.org")
    assert client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=stranger).status_code == 404
    assert client.post(f"{ENDPOINT}/{approved[0]}/employer", headers=stranger, json={"content_version": 1}).status_code == 404  # fmt: skip
    own_org = f"/api/v1/organizations/{team['own'][0]}/applications"
    assert client.get(own_org, headers=approved[1]).status_code == 403
    assert client.get(own_org).status_code == 401
    assert test_db.scalar(select(EmployerApplication.stage)) == "received"


def test_the_pipeline_tells_the_candidate_the_stage_but_never_the_notes(client, test_db, team, approved):
    send(client, approved)
    record = received(client, team).json()["items"][0]["id"]
    moved = move(client, team, record, "received", "interview", note="PRIVATE-NOTE strong on SQL")
    assert moved.status_code == 200 and moved.json()["stage"] == "interview"
    assert [e["note"] for e in moved.json()["events"]][0] == "PRIVATE-NOTE strong on SQL"
    noted = client.post(
        f"/api/v1/organizations/{team['own'][0]}/applications/{record}/notes",
        headers=team["own"][1],
        json={"note": "PRIVATE-NOTE call back"},
    )
    assert noted.status_code == 200
    # Someone else moved it first, and moving to the same stage.
    assert move(client, team, record, "received", "offer").json()["code"] == "stage_conflict"
    assert move(client, team, record, "interview", "interview").json()["code"] == "stage_unchanged"
    assert move(client, team, record, "interview", "promoted").status_code == 422

    mine = client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=approved[1])
    assert mine.json()["sent"]["stage"] == "interview" and "PRIVATE-NOTE" not in mine.text
    candidate = test_db.scalar(select(Candidate))
    owner = test_db.get(User, candidate.user_id)
    titles = [n.title for n in build_notifications(test_db, owner, candidate).items]
    assert "Employer update: Interview" in titles
    # The figures and the filter.
    counts = client.get(f"/api/v1/organizations/{team['own'][0]}/insights", headers=team["own"][1]).json()
    assert counts["applications"]["interview"] == 1 and counts["applications"]["received"] == 0
    assert received(client, team, stage="received").json()["total"] == 0
    assert received(client, team, stage="interview").json()["total"] == 1
    # The export is the candidate's right to see everything, without staff names.
    data, _ = account_export.collect(test_db, owner)
    exported = data["applications"][0]["sent_to_employer"]
    assert [e["note"] for e in exported["events"] if e["note"]] == [
        "PRIVATE-NOTE strong on SQL",
        "PRIVATE-NOTE call back",
    ]
    assert "actor_user_id" not in exported["events"][0]
    # The audit trail names records, never what was written.
    audit = test_db.scalars(select(AuditEvent).where(AuditEvent.action.like("application.%"))).all()
    assert [a.action for a in audit] == ["application.sent", "application.stage_changed"]
    assert "PRIVATE-NOTE" not in str([a.details for a in audit])


def test_withdrawing_hides_it_from_the_employer_at_once(client, test_db, team, approved):
    send(client, approved)
    record = received(client, team).json()["items"][0]["id"]
    assert client.post(f"{ENDPOINT}/{approved[0]}/withdraw", headers=approved[1]).status_code == 200
    listed = received(client, team).json()
    assert listed["total"] == 0 and not any(listed["counts"].values())
    assert received(client, team, suffix=f"/{record}").status_code == 404
    assert move(client, team, record, "received", "offer").status_code == 404
    mine = client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=approved[1]).json()
    assert mine["sent"]["withdrawn_at"] is not None


def test_a_scheduled_deletion_hides_it(client, test_db, team, approved):
    send(client, approved)
    record = received(client, team).json()["items"][0]["id"]
    candidate = test_db.scalar(select(Candidate))
    now = datetime.now(timezone.utc)
    test_db.add(
        AccountDeletionRequest(
            user_id=candidate.user_id,
            user_id_snapshot=candidate.user_id,
            status="scheduled",
            requested_at=now,
            scheduled_for=now,
        )
    )
    test_db.commit()
    assert received(client, team).json()["total"] == 0
    assert received(client, team, suffix=f"/{record}").status_code == 404


def test_opening_is_recorded_once_an_hour(client, test_db, team, approved):
    send(client, approved)
    record = received(client, team).json()["items"][0]["id"]
    for _ in range(3):
        received(client, team, suffix=f"/{record}")
    viewed = select(func.count()).select_from(EmployerApplicationEvent).where(EmployerApplicationEvent.kind == "viewed")
    assert test_db.scalar(viewed) == 1


def test_switched_off_nothing_answers(client, test_db, team, approved, monkeypatch):
    send(client, approved)
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", False)
    assert send(client, approved).status_code == 404
    assert client.get(f"{ENDPOINT}/{approved[0]}/employer", headers=approved[1]).status_code == 404
    assert received(client, team).status_code == 404
    assert client.get("/api/v1/config").json()["employer_applications"] is False
    insights = client.get(f"/api/v1/organizations/{team['own'][0]}/insights", headers=team["own"][1]).json()
    assert insights["applications"] is None
