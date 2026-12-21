"""Consent history (Feature B): candidate, organisation and platform views.

Privacy rules under test: a candidate sees organisations, not staff;
an organisation sees a candidate's name only while access is granted;
the platform view carries identifiers only; recruiters, other
organisations and other candidates are refused; views are recorded
once per 10 minutes per person; audit rows are never changed.
"""

import pytest
from sqlalchemy import func, select

from app.models import CandidateOrganizationAccess
from app.models.candidate_access_audit_event import CandidateAccessAuditEvent
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.token import create_access_token

from test_consent_and_insights import ask, world  # noqa: F401  (fixture)

MINE = "/api/v1/candidate-access/history/mine"
ORG = "/api/v1/candidate-access/history"
ADMIN = "/api/v1/admin/consent-events"


@pytest.fixture
def ops(world):
    db = world["test_db"]
    admin = User(email="ops@example.com", hashed_password="x", is_active=True, is_verified=True)
    db.add(admin)
    db.flush()
    db.add(UserRole(user_id=admin.id, role="platform_admin"))
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(admin.id)}"}


def access_id(world):
    return world["test_db"].scalar(select(CandidateOrganizationAccess.id))


def decide(client, world, decision, who="cal"):
    r = client.patch(
        f"/api/v1/candidate-access/requests/{access_id(world)}/decision",
        headers=world[who],
        json={"decision": decision},
    )
    assert r.status_code == 200, r.text
    return r


def view_profile(client, world, who="rex"):
    return client.get(
        f"/api/v1/candidate-access/candidates/{world['cal_id']}",
        headers=world[who],
        params={"organization_id": world["a"]},
    )


def org_history(client, world, who="ada", org="a", **params):
    return client.get(ORG, headers=world[who], params={"organization_id": world[org], **params})


def test_candidate_sees_requests_decisions_and_views_with_organisation_only(client, world):
    assert ask(client, world, "rex", "cal@example.com").status_code == 202
    decide(client, world, "granted")
    assert view_profile(client, world).status_code == 200
    decide(client, world, "revoked")

    r = client.get(MINE, headers=world["cal"])
    assert r.status_code == 200
    body = r.json()
    assert [e["event_type"] for e in body["items"]] == ["revoked", "viewed_profile", "granted", "requested"]
    assert body["total"] == 4
    by_type = {e["event_type"]: e for e in body["items"]}
    assert by_type["requested"]["actor_label"] == "Acme team member"
    assert by_type["viewed_profile"]["actor_label"] == "Acme team member"
    assert by_type["granted"]["actor_label"] == "You"
    assert all(e["organization_name"] == "Acme" for e in body["items"])
    assert "Rex" not in r.text and "rex@" not in r.text


def test_candidate_never_sees_another_candidates_history(client, world):
    ask(client, world, "rex", "cal@example.com")
    r = client.get(MINE, headers=world["dee"])
    assert r.status_code == 200 and r.json()["items"] == []


def test_organisation_names_candidate_only_while_sharing(client, world):
    ask(client, world, "rex", "cal@example.com")
    pending = org_history(client, world).json()
    assert pending["items"][0]["candidate_label"].startswith("Candidate not sharing (Request #")
    assert pending["items"][0]["candidate_id"] is None
    assert "Cal" not in str(pending)

    decide(client, world, "granted")
    shared = org_history(client, world).json()
    assert {e["candidate_label"] for e in shared["items"]} == {"Cal Candidate"}
    assert {e["candidate_id"] for e in shared["items"]} == {world["cal_id"]}

    decide(client, world, "revoked")
    revoked = org_history(client, world)
    assert revoked.status_code == 200
    assert "Cal" not in revoked.text and "cal@example.com" not in revoked.text
    assert all(e["candidate_id"] is None for e in revoked.json()["items"])


def test_rejected_request_never_reveals_the_candidate(client, world):
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "rejected")
    r = org_history(client, world)
    assert "Cal" not in r.text
    assert r.json()["items"][0]["actor_label"] == "The candidate"


def test_organisation_shows_its_own_staff_as_actors(client, world):
    ask(client, world, "rex", "cal@example.com")
    item = org_history(client, world).json()["items"][0]
    assert item["event_type"] == "requested" and item["actor_label"] == "Rex Recruiter"


@pytest.mark.parametrize("who", ["rex", "bob", "cal", "pat"])
def test_organisation_history_is_company_admin_of_that_organisation_only(client, world, who):
    ask(client, world, "rex", "cal@example.com")
    assert org_history(client, world, who=who).status_code in (403, 404)


def test_other_organisation_sees_nothing_of_ours(client, world):
    ask(client, world, "rex", "cal@example.com")
    r = org_history(client, world, who="bob", org="b")
    assert r.status_code == 200 and r.json()["items"] == []


def test_views_are_recorded_once_per_window(client, world):
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "granted")
    for _ in range(3):
        assert view_profile(client, world).status_code == 200
    cvs = client.get(
        f"/api/v1/candidate-access/candidates/{world['cal_id']}/cvs",
        headers=world["rex"],
        params={"organization_id": world["a"]},
    )
    assert cvs.status_code == 200
    db = world["test_db"]
    types = db.scalars(select(CandidateAccessAuditEvent.event_type)).all()
    assert types.count("viewed_profile") == 1
    assert types.count("viewed_cvs") == 1


def test_refused_view_records_nothing(client, world):
    ask(client, world, "rex", "cal@example.com")  # pending, not granted
    assert view_profile(client, world).status_code == 404
    db = world["test_db"]
    assert not db.scalar(
        select(func.count())
        .select_from(CandidateAccessAuditEvent)
        .where(CandidateAccessAuditEvent.event_type.like("viewed%"))
    )


def test_platform_view_lists_identifiers_only(client, world, ops):
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "granted")
    r = client.get(ADMIN, headers=ops, params={"organization_id": world["a"]})
    assert r.status_code == 200
    items = r.json()["items"]
    assert {e["candidate_id"] for e in items} == {world["cal_id"]}
    assert "Cal" not in r.text and "cal@example.com" not in r.text
    assert set(items[0]) >= {"organization_name", "actor_user_id", "event_type", "occurred_at"}


@pytest.mark.parametrize("who", ["ada", "rex", "cal"])
def test_platform_view_refuses_everyone_else(client, world, ops, who):
    assert client.get(ADMIN, headers=world[who]).status_code == 403


def test_filters_and_paging(client, world):
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "granted")
    decide(client, world, "revoked")
    only = client.get(MINE, headers=world["cal"], params={"event_type": "granted"}).json()
    assert [e["event_type"] for e in only["items"]] == ["granted"]
    page = client.get(MINE, headers=world["cal"], params={"limit": 1, "offset": 1}).json()
    assert page["total"] == 3 and len(page["items"]) == 1 and page["items"][0]["event_type"] == "granted"
    assert client.get(MINE, headers=world["cal"], params={"event_type": "drop table"}).status_code == 422
    assert client.get(MINE, headers=world["cal"], params={"limit": 1000}).status_code == 422


def test_reading_history_never_changes_audit_rows(client, world, ops):
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "granted")
    db = world["test_db"]
    before = [(e.id, e.event_type, e.new_status) for e in db.scalars(select(CandidateAccessAuditEvent))]
    client.get(MINE, headers=world["cal"])
    org_history(client, world)
    client.get(ADMIN, headers=ops)
    db.expire_all()
    after = [(e.id, e.event_type, e.new_status) for e in db.scalars(select(CandidateAccessAuditEvent))]
    assert before == after
