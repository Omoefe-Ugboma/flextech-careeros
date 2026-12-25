"""Candidate consent by email, the organisation's request list, and
organisation insights: success paths, uniform answers, isolation."""

import pytest
from sqlalchemy import func, select

from app.models import Candidate, CandidateOrganizationAccess, JobDescription
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services import candidate_access_service
from app.services.auth.token import create_access_token


@pytest.fixture
def world(test_db):
    def user(email, *roles, name=None):
        u = User(email=email, full_name=name, hashed_password="x", is_active=True, is_verified=True)
        test_db.add(u)
        test_db.flush()
        for role in roles:
            test_db.add(UserRole(user_id=u.id, role=role))
        return u

    a = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
    b = Organization(name="Beta", company_email="hr@beta.example.com", is_active=True, is_verified=True)
    pending = Organization(name="Pending", company_email="hr@p.example.com", is_active=True, is_verified=False)
    test_db.add_all([a, b, pending])
    test_db.flush()
    rex = user("rex@acme.example.com", name="Rex Recruiter")
    ada = user("ada@acme.example.com", name="Ada Admin")
    bob = user("bob@beta.example.com", name="Bob Beta")
    pat = user("pat@p.example.com", name="Pat Pending")
    cal = user("cal@example.com", "job_seeker", name="Cal Candidate")
    dee = user("dee@example.com", "job_seeker", name="Dee Candidate")
    for u, org, role in [
        (rex, a, "recruiter"),
        (ada, a, "company_admin"),
        (bob, b, "company_admin"),
        (pat, pending, "company_admin"),
    ]:
        test_db.add(OrganizationMembership(user_id=u.id, organization_id=org.id, role=role, membership_status="active"))
    cal_profile = Candidate(
        user_id=cal.id, full_name="Cal Candidate", email="cal@example.com", professional_headline="Data analyst"
    )
    dee_profile = Candidate(user_id=dee.id, full_name="Dee Candidate", email="dee@example.com")
    test_db.add_all([cal_profile, dee_profile])
    test_db.commit()
    h = lambda u: {"Authorization": f"Bearer {create_access_token(u.id)}"}  # noqa: E731
    return {
        "a": a.id,
        "b": b.id,
        "pending": pending.id,
        "rex": h(rex),
        "ada": h(ada),
        "bob": h(bob),
        "pat": h(pat),
        "cal": h(cal),
        "dee": h(dee),
        "cal_id": cal_profile.id,
        "test_db": test_db,
    }


def ask(client, w, who, email, org="a"):
    return client.post(
        "/api/v1/candidate-access/requests/by-email",
        headers=w[who],
        params={"organization_id": w[org]},
        json={"email": email},
    )


def access_rows(test_db):
    return test_db.scalar(select(func.count()).select_from(CandidateOrganizationAccess))


def test_same_answer_whether_or_not_a_candidate_exists(client, world):
    real = ask(client, world, "rex", "cal@example.com")
    unknown = ask(client, world, "rex", "nobody@example.com")
    again = ask(client, world, "rex", "CAL@example.com")  # already pending
    staff = ask(client, world, "rex", "ada@acme.example.com")  # an account, but no candidate profile
    assert {r.status_code for r in (real, unknown, again, staff)} == {202}
    assert real.json() == unknown.json() == again.json() == staff.json()
    assert access_rows(world["test_db"]) == 1


def test_unknown_fields_are_refused(client, world):
    r = client.post(
        "/api/v1/candidate-access/requests/by-email",
        headers=world["rex"],
        params={"organization_id": world["a"]},
        json={"email": "cal@example.com", "candidate_id": 1},
    )
    assert r.status_code == 422


def test_candidate_is_identified_to_the_organisation_only_while_granted(client, world):
    ask(client, world, "rex", "cal@example.com")
    listed = client.get(
        "/api/v1/candidate-access/requests", headers=world["ada"], params={"organization_id": world["a"]}
    ).json()
    assert [(r["access_status"], r["candidate_id"], r["candidate_name"], r["requested_by"]) for r in listed] == [
        ("pending", None, None, "Rex Recruiter")
    ]

    mine = client.get("/api/v1/candidate-access/requests/mine", headers=world["cal"]).json()
    assert [(m["organization_name"], m["access_status"]) for m in mine] == [("Acme", "pending")]
    decide = client.patch(
        f"/api/v1/candidate-access/requests/{mine[0]['id']}/decision",
        headers=world["cal"],
        json={"decision": "granted"},
    )
    assert decide.status_code == 200

    listed = client.get(
        "/api/v1/candidate-access/requests", headers=world["rex"], params={"organization_id": world["a"]}
    ).json()
    assert (listed[0]["candidate_id"], listed[0]["candidate_name"], listed[0]["candidate_headline"]) == (
        world["cal_id"],
        "Cal Candidate",
        "Data analyst",
    )
    profile = client.get(
        f"/api/v1/candidate-access/candidates/{world['cal_id']}",
        headers=world["rex"],
        params={"organization_id": world["a"]},
    )
    assert profile.status_code == 200

    client.patch(
        f"/api/v1/candidate-access/requests/{mine[0]['id']}/decision",
        headers=world["cal"],
        json={"decision": "revoked"},
    )
    listed = client.get(
        "/api/v1/candidate-access/requests", headers=world["rex"], params={"organization_id": world["a"]}
    ).json()
    assert (listed[0]["access_status"], listed[0]["candidate_name"]) == ("revoked", None)
    profile = client.get(
        f"/api/v1/candidate-access/candidates/{world['cal_id']}",
        headers=world["rex"],
        params={"organization_id": world["a"]},
    )
    assert profile.status_code == 404


def test_organisations_never_see_each_others_requests(client, world):
    ask(client, world, "rex", "cal@example.com")
    assert (
        client.get(
            "/api/v1/candidate-access/requests", headers=world["bob"], params={"organization_id": world["b"]}
        ).json()
        == []
    )
    # Naming the other organisation is refused outright.
    assert (
        client.get(
            "/api/v1/candidate-access/requests", headers=world["bob"], params={"organization_id": world["a"]}
        ).status_code
        == 403
    )
    assert ask(client, world, "bob", "cal@example.com", org="a").status_code == 403
    # Another candidate never sees Cal's request.
    assert client.get("/api/v1/candidate-access/requests/mine", headers=world["dee"]).json() == []


@pytest.mark.parametrize("who, org", [("cal", "a"), ("pat", "pending")])
def test_candidates_and_unapproved_organisations_cannot_request(client, world, who, org):
    assert ask(client, world, who, "cal@example.com", org=org).status_code == 403
    assert (
        client.get(
            "/api/v1/candidate-access/requests", headers=world[who], params={"organization_id": world[org]}
        ).status_code
        == 403
    )
    assert access_rows(world["test_db"]) == 0


def test_daily_limit_counts_every_request(client, world, monkeypatch):
    """Counting only those that reach someone would reveal which did."""
    monkeypatch.setattr(candidate_access_service, "ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY", 2)
    assert ask(client, world, "rex", "nobody@example.com").status_code == 202
    assert ask(client, world, "rex", "cal@example.com").status_code == 202
    assert ask(client, world, "ada", "dee@example.com").status_code == 429  # the organisation's limit, not the person's
    assert ask(client, world, "bob", "dee@example.com", org="b").status_code == 202
    assert access_rows(world["test_db"]) == 2


# --- Insights -----------------------------------------------------------


def test_insights_count_real_data_and_name_only_sharing_candidates(client, world):
    ask(client, world, "rex", "cal@example.com")
    ask(client, world, "ada", "dee@example.com")
    cal_request = client.get("/api/v1/candidate-access/requests/mine", headers=world["cal"]).json()[0]
    client.patch(
        f"/api/v1/candidate-access/requests/{cal_request['id']}/decision",
        headers=world["cal"],
        json={"decision": "granted"},
    )
    db = world["test_db"]
    for status in ("draft", "published", "published", "archived"):
        db.add(
            JobDescription(
                organization_id=world["a"],
                job_title="Analyst",
                original_description="Synthetic.",
                processing_status="processed",
                visibility_status=status,
            )
        )
    db.add(
        JobDescription(
            organization_id=world["b"],
            job_title="Other org",
            original_description="Synthetic.",
            processing_status="processed",
            visibility_status="published",
        )
    )
    db.commit()

    body = client.get(f"/api/v1/organizations/{world['a']}/insights", headers=world["rex"]).json()
    assert body["candidate_access"] == {"pending": 1, "granted": 1, "rejected": 0, "revoked": 0}
    assert body["team"] == {"administrators": 1, "recruiters": 1, "pending_invitations": 0}
    assert body["jobs"] == {"draft": 1, "published": 2, "archived": 1}  # organisation B's job not counted
    names = {item["candidate_name"] for item in body["activity"]}
    assert "Cal Candidate" in names and "Dee Candidate" not in names
    granted = [i for i in body["activity"] if i["label"] == "Candidate granted access"]
    assert granted and granted[0]["actor"] is None  # the candidate acted; no staff name


@pytest.mark.parametrize(
    "who, org, expected", [("bob", "a", 403), ("cal", "a", 403), ("pat", "pending", 403), (None, "a", 401)]
)
def test_insights_are_for_the_organisations_own_members(client, world, who, org, expected):
    headers = world[who] if who else {}
    assert client.get(f"/api/v1/organizations/{world[org]}/insights", headers=headers).status_code == expected


def test_activity_times_always_carry_a_time_zone(client, world):
    ask(client, world, "rex", "cal@example.com")
    activity = client.get(f"/api/v1/organizations/{world['a']}/insights", headers=world["ada"]).json()["activity"]
    assert activity and all(a["occurred_at"].endswith(("Z", "+00:00")) for a in activity)
