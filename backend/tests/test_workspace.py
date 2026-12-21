"""GET /api/v1/me/workspace: roles and organisations of the signed-in user."""

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership

URL = "/api/v1/me/workspace"


def add_membership(test_db, user, *, name, role="company_admin", status="active", verified=True, active=True):
    organization = Organization(
        name=name,
        company_email=f"{name.lower().replace(' ', '-')}@example.com",
        is_verified=verified,
        is_active=active,
    )
    test_db.add(organization)
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            role=role,
            membership_status=status,
        )
    )
    test_db.commit()
    return organization


def test_requires_sign_in(client):
    assert client.get(URL).status_code == 401


def test_job_seeker_has_role_and_no_organisations(client, authenticated_client):
    _, headers = authenticated_client()
    response = client.get(URL, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"roles": ["job_seeker"], "organizations": []}


def test_lists_only_own_organisations_with_manage_flag(client, authenticated_client, test_db):
    user, headers = authenticated_client(email="admin@example.com", role="company_admin")
    other, _ = authenticated_client(email="other@example.com", role="company_admin")
    verified = add_membership(test_db, user, name="Alpha Ltd")
    add_membership(test_db, user, name="Beta Ltd", verified=False)
    add_membership(test_db, user, name="Gamma Ltd", role="recruiter", status="suspended")
    add_membership(test_db, other, name="Not Mine Ltd")

    body = client.get(URL, headers=headers).json()
    assert body["roles"] == ["company_admin"]
    names = [o["name"] for o in body["organizations"]]
    assert names == ["Alpha Ltd", "Beta Ltd", "Gamma Ltd"]
    flags = {o["name"]: o["can_manage_jobs"] for o in body["organizations"]}
    assert flags == {"Alpha Ltd": True, "Beta Ltd": False, "Gamma Ltd": False}
    assert body["organizations"][0]["id"] == verified.id


def test_manage_flag_agrees_with_job_endpoint_access(client, authenticated_client, test_db):
    user, headers = authenticated_client(email="recruiter@example.com", role="company_admin")
    allowed = add_membership(test_db, user, name="Allowed Ltd", role="recruiter")
    blocked = add_membership(test_db, user, name="Blocked Ltd", verified=False)
    flags = {o["id"]: o["can_manage_jobs"] for o in client.get(URL, headers=headers).json()["organizations"]}
    for org, expected in ((allowed, True), (blocked, False)):
        status = client.get(
            "/api/v1/job-descriptions",
            params={"organization_id": org.id},
            headers=headers,
        ).status_code
        assert flags[org.id] is expected
        assert (status == 200) is expected
