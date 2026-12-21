"""Organisation profile editing (Feature D): immaterial changes apply at
once, name and website wait for platform-admin approval, roles and
organisations are isolated, values are validated, and every step is
audited."""

import pytest
from sqlalchemy import select

from app.models import JobDescription
from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_profile_change import OrganizationProfileChange

from test_consent_and_insights import world  # noqa: F401  (fixture)
from test_consent_history import ops  # noqa: F401  (fixture)


def profile_url(world, org="a"):
    return f"/api/v1/organizations/{world[org]}/profile"


def patch(client, world, body, who="ada", org="a"):
    return client.patch(profile_url(world, org), headers=world[who], params={"organization_id": world[org]}, json=body)


def get(client, world, who="ada", org="a"):
    return client.get(profile_url(world, org), headers=world[who], params={"organization_id": world[org]})


def actions(world):
    db = world["test_db"]
    db.expire_all()
    return [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))]


def org(world, key="a") -> Organization:
    db = world["test_db"]
    db.expire_all()
    return db.get(Organization, world[key])


def review(client, ops, change_id, decision, **body):
    return client.post(
        f"/api/v1/admin/organization-profile-changes/{change_id}/{decision}",
        headers=ops,
        json={"confirm": True, **body},
    )


def test_description_and_phone_apply_at_once_and_are_audited(client, world):
    r = patch(client, world, {"description": "We build synthetic things.", "contact_phone": "+44 20 7946 0000"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] == ["contact_phone", "description"] and body["awaiting_review"] == []
    assert body["profile"]["description"] == "We build synthetic things."
    assert org(world).contact_phone == "+44 20 7946 0000"
    db = world["test_db"]
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "organization.profile_updated"))
    assert event.details == {"fields": ["contact_phone", "description"]}  # names only


def test_name_change_waits_for_approval_then_applies(client, world, ops):
    r = patch(client, world, {"name": "Acme Holdings", "website": "https://acme.example.com"})
    body = r.json()
    assert body["applied"] == [] and body["awaiting_review"] == ["name", "website"]
    assert body["profile"]["name"] == "Acme"  # unchanged until approved
    pending = body["profile"]["pending_change"]
    assert pending["proposed"] == {"name": "Acme Holdings", "website": "https://acme.example.com"}
    assert pending["previous"] == {"name": "Acme", "website": None}
    assert org(world).name == "Acme"

    listed = client.get("/api/v1/admin/organization-profile-changes", headers=ops).json()
    assert [(c["organization_name"], c["status"]) for c in listed] == [("Acme", "pending")]

    assert review(client, ops, pending["id"], "approve").status_code == 200
    assert (org(world).name, org(world).website) == ("Acme Holdings", "https://acme.example.com")
    after = get(client, world).json()
    assert after["pending_change"] is None and after["latest_decision"]["status"] == "approved"
    assert actions(world)[-2:] == ["organization.profile_change_requested", "organization.profile_change_reviewed"]
    event = world["test_db"].scalar(
        select(AuditEvent).where(AuditEvent.action == "organization.profile_change_reviewed")
    )
    assert event.details["decision"] == "approved" and event.details["previous"] == {"name": "Acme", "website": None}


def test_rejection_needs_a_reason_and_keeps_the_old_details(client, world, ops):
    change_id = patch(client, world, {"name": "Totally Different Ltd"}).json()["profile"]["pending_change"]["id"]
    assert review(client, ops, change_id, "reject").status_code == 422  # reason required
    assert review(client, ops, change_id, "reject", reason="Name does not match records").status_code == 200
    assert org(world).name == "Acme"
    latest = get(client, world).json()["latest_decision"]
    assert (latest["status"], latest["review_reason"]) == ("rejected", "Name does not match records")
    assert review(client, ops, change_id, "approve").status_code == 409  # already decided


def test_a_new_request_supersedes_the_pending_one(client, world, ops):
    first = patch(client, world, {"name": "Acme One"}).json()["profile"]["pending_change"]["id"]
    second = patch(client, world, {"name": "Acme Two"}).json()["profile"]["pending_change"]["id"]
    db = world["test_db"]
    db.expire_all()
    assert db.get(OrganizationProfileChange, first).status == "superseded"
    assert review(client, ops, first, "approve").status_code == 409
    assert review(client, ops, second, "approve").status_code == 200
    assert org(world).name == "Acme Two"


def test_withdrawing_a_pending_change(client, world):
    patch(client, world, {"website": "https://acme.example.com"})
    url = f"/api/v1/organizations/{world['a']}/profile/pending-change"
    assert client.delete(url, headers=world["ada"], params={"organization_id": world["a"]}).status_code == 204
    assert get(client, world).json()["pending_change"] is None
    assert client.delete(url, headers=world["ada"], params={"organization_id": world["a"]}).status_code == 404
    assert "organization.profile_change_withdrawn" in actions(world)


def test_unchanged_values_do_nothing(client, world):
    r = patch(client, world, {"name": "Acme", "website": ""})
    assert r.json()["applied"] == [] and r.json()["awaiting_review"] == []
    assert actions(world) == []


def test_recruiters_can_read_but_not_change(client, world):
    r = get(client, world, who="rex")
    assert r.status_code == 200 and r.json()["can_edit"] is False and r.json()["name"] == "Acme"
    assert get(client, world).json()["can_edit"] is True
    assert patch(client, world, {"description": "x"}, who="rex").status_code == 403
    assert org(world).description is None


@pytest.mark.parametrize("who", ["bob", "cal"])
def test_other_organisations_and_candidates_are_refused(client, world, who):
    assert get(client, world, who=who).status_code in (403, 404)
    assert patch(client, world, {"description": "hijack"}, who=who).status_code in (403, 404)
    assert org(world).description is None


def test_unverified_organisation_cannot_edit(client, world):
    assert patch(client, world, {"description": "x"}, who="pat", org="pending").status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"website": "javascript:alert(1)"},
        {"website": "http://acme.example.com"},
        {"website": "https://user:pass@acme.example.com"},
        {"website": "https://localhost"},
        {"name": "x" * 201},
        {"name": "  "},
        {"name": None},
        {"contact_phone": "call me"},
        {"description": "d" * 5001},
        {"company_email": "new@acme.example.com"},
        {"is_verified": True},
        {},
    ],
)
def test_invalid_values_are_refused(client, world, body):
    r = patch(client, world, body)
    assert r.status_code == 422, (body, r.text)
    assert org(world).name == "Acme" and org(world).is_verified is True


def test_blank_optional_values_clear_them(client, world):
    patch(client, world, {"description": "Something", "contact_phone": "+44 20 7946 0000"})
    r = patch(client, world, {"description": "  ", "contact_phone": ""})
    assert r.status_code == 200
    assert (org(world).description, org(world).contact_phone) == (None, None)


def test_admin_review_endpoints_refuse_non_admins(client, world):
    for who in ("ada", "rex", "cal"):
        assert client.get("/api/v1/admin/organization-profile-changes", headers=world[who]).status_code == 403


def test_approved_name_shows_on_the_organisations_job_postings(client, world, ops):
    db = world["test_db"]
    mine = JobDescription(
        organization_id=world["a"], job_title="Analyst", company_name="Acme", original_description="d" * 60
    )
    theirs = JobDescription(
        organization_id=world["b"], job_title="Analyst", company_name="Beta", original_description="d" * 60
    )
    db.add_all([mine, theirs])
    db.commit()
    change_id = patch(client, world, {"name": "Acme Holdings"}).json()["profile"]["pending_change"]["id"]
    db.expire_all()
    assert db.get(JobDescription, mine.id).company_name == "Acme"  # not before approval
    review(client, ops, change_id, "approve")
    db.expire_all()
    assert db.get(JobDescription, mine.id).company_name == "Acme Holdings"
    assert db.get(JobDescription, theirs.id).company_name == "Beta"
