"""Phase 7: the role and permission matrix, enforced for every endpoint.

Every route of the application is listed below with the people allowed to
use it. The test calls every route as every persona and checks:

* a persona that is not allowed is refused (401, 403 or 404) and never
  gets a 2xx, whatever it sends;
* an allowed persona is not refused for its role (no 401/403); it may
  still get 404 or 422 for the deliberately empty request bodies;
* the table covers every route, so a new endpoint fails this test until
  its access is decided and written down here.

Path ids point at resources owned by the candidate persona or by
organisation A, so "allowed" means "the owner", and everyone else (the
other organisation's admin included) must be refused.
"""

import pytest

from app.services.auth.token import create_access_token
from app.core.config import settings
from app.main import app
from app.models.candidate import Candidate
from app.models.candidate_organization_access import CandidateOrganizationAccess
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole

PERSONAS = ("anonymous", "candidate", "recruiter", "company_admin", "other_admin", "platform_admin")
SIGNED_IN = frozenset(PERSONAS) - {"anonymous"}
EVERYONE = frozenset(PERSONAS)
CANDIDATE = frozenset({"candidate"})
ORG_A_MEMBERS = frozenset({"recruiter", "company_admin"})
ORG_A_ADMIN = frozenset({"company_admin"})
PLATFORM_ADMIN = frozenset({"platform_admin"})


def observed_routes():
    from fastapi.routing import APIRoute

    found = []

    def walk(routes):
        for route in routes:
            if isinstance(route, APIRoute):
                found.extend((method, route.path) for method in route.methods)
            elif hasattr(route, "original_router"):
                walk(route.original_router.routes)
            elif hasattr(route, "routes"):
                walk(route.routes)

    walk(app.routes)
    return sorted(found)


@pytest.fixture
def world(test_db, monkeypatch):
    # Switched on, so that who may use it is what decides.
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)

    def user(email, *roles):
        u = User(email=email, hashed_password="x", is_active=True, is_verified=True)
        test_db.add(u)
        test_db.flush()
        for role in roles:
            test_db.add(UserRole(user_id=u.id, role=role))
        return u

    candidate_user = user("candidate@example.com", "job_seeker")
    recruiter = user("recruiter@a.example.com")
    company_admin = user("admin@a.example.com")
    other_admin = user("admin@b.example.com")
    platform_admin = user("ops@example.com", "platform_admin")
    org_a = Organization(name="A", company_email="hr@a.example.com", is_active=True, is_verified=True)
    org_b = Organization(name="B", company_email="hr@b.example.com", is_active=True, is_verified=True)
    test_db.add_all([org_a, org_b])
    test_db.flush()
    for u, org, role in (
        (recruiter, org_a, "recruiter"),
        (company_admin, org_a, "company_admin"),
        (other_admin, org_b, "company_admin"),
    ):
        test_db.add(OrganizationMembership(user_id=u.id, organization_id=org.id, role=role, membership_status="active"))
    candidate = Candidate(user_id=candidate_user.id, full_name="Cara Candidate", email=candidate_user.email)
    test_db.add(candidate)
    test_db.flush()
    # Organisation A asked to see the candidate's profile: only the
    # candidate may decide.
    access_request = CandidateOrganizationAccess(
        candidate_id=candidate.id, organization_id=org_a.id, requested_by_user_id=recruiter.id, access_status="pending"
    )
    test_db.add(access_request)
    test_db.commit()

    users = {
        "candidate": candidate_user,
        "recruiter": recruiter,
        "company_admin": company_admin,
        "other_admin": other_admin,
        "platform_admin": platform_admin,
    }
    headers = {name: {"Authorization": f"Bearer {create_access_token(u.id)}"} for name, u in users.items()}
    headers["anonymous"] = {}
    ids = {
        "candidate_id": candidate.id,
        "organization_id": org_a.id,
        "user_id": recruiter.id,
        # Resources that do not exist: the owner gets 404, everyone else
        # must still be refused.
        "access_request_id": access_request.id,
        "cv_document_id": 9999,
        "job_description_id": 9999,
        "job_id": 9999,
        "application_id": 9999,
        "event_id": 9999,
        "preparation_id": 9999,
        "invitation_id": 9999,
        "change_id": 9999,
        "session_id": 9999,
        "received_id": 9999,
    }
    return headers, ids


def fill(path, ids):
    for name, value in ids.items():
        path = path.replace("{" + name + "}", str(value))
    assert "{" not in path, path
    return path


BODIES = {
    # Valid bodies where the request is validated before ownership is
    # checked, so the ownership check itself is exercised.
    ("PATCH", "/api/v1/candidate-access/requests/{access_request_id}/decision"): {"json": {"decision": "rejected"}},
    ("POST", "/api/v1/candidate-access/requests/by-email"): {"json": {"email": "someone@example.com"}},
    ("POST", "/api/v1/candidates/{candidate_id}/cv"): {
        "files": {"file": ("cv.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
        "data": {"data_acknowledgement": "synthetic_data"},
    },
    ("PATCH", "/api/v1/organizations/{organization_id}/profile"): {"json": {"description": "Synthetic profile text."}},
    # A wrong password: the matrix must never actually schedule a deletion.
    ("POST", "/api/v1/account/deletion"): {
        "json": {"password": "not-the-password", "confirmation": "DELETE MY ACCOUNT"}
    },
}
# Routes whose owner is not called here (their success path starts
# document processing); the owner's use is covered by test_candidates.
OWNER_NOT_CALLED = {("POST", "/api/v1/candidates/{candidate_id}/cv")}


def call(client, method, path, headers, organization_id, template=None):
    # The organisation-role check reads organization_id from the query
    # string; it is always organisation A's.
    kwargs = {"headers": headers, "params": {"organization_id": organization_id}}
    if (method, template) in BODIES:
        kwargs.update(BODIES[(method, template)])
    elif method in ("POST", "PUT", "PATCH"):
        kwargs["json"] = {}
    return client.request(method, path, **kwargs)


def route(method, path, allowed):
    return (
        method,
        "/api/v1" + path if path.startswith("/") and path not in ("/", "/health", "/health/ready") else path,
        allowed,
    )


MATRIX = [
    # Public: no account needed.
    route("GET", "/", EVERYONE),
    route("GET", "/health", EVERYONE),
    route("GET", "/health/ready", EVERYONE),
    route("GET", "/config", EVERYONE),
    *[
        route("POST", "/auth/" + p, EVERYONE)
        for p in (
            "register",
            "register/company",
            "verify-email",
            "resend-verification",
            "forgot-password",
            "reset-password",
            "login",
            "logout",
            "demo",
        )
    ],
    # Needs the refresh cookie, which a bearer token does not replace: no
    # persona here has one, so everyone is refused (cookie rules are
    # tested in test_refresh_protocol).
    route("POST", "/auth/refresh", frozenset()),
    route("POST", "/invitations/lookup", EVERYONE),
    route("POST", "/invitations/accept-new", EVERYONE),
    route("POST", "/auth/registration-invitation/lookup", EVERYONE),
    # Any signed-in person, for their own account only.
    route("GET", "/auth/me", SIGNED_IN),
    route("POST", "/auth/change-password", SIGNED_IN),
    route("GET", "/auth/sessions", SIGNED_IN),
    route("DELETE", "/auth/sessions/{session_id}", SIGNED_IN),
    route("POST", "/auth/sessions/revoke-others", SIGNED_IN),
    # Their own second factor; only a platform administrator can set one
    # up (tests/test_second_factor.py).
    route("GET", "/auth/second-factor", SIGNED_IN),
    *[
        route("POST", f"/auth/second-factor/{step}", SIGNED_IN)
        for step in ("setup", "confirm", "verify", "recovery-codes", "disable")
    ],
    route("POST", "/account/privacy-notice", SIGNED_IN),
    route("GET", "/me/workspace", SIGNED_IN),
    route("GET", "/me/notifications", SIGNED_IN),
    route("POST", "/me/notifications/read", SIGNED_IN),
    route("GET", "/me/preferences/notifications", SIGNED_IN),
    route("PUT", "/me/preferences/notifications", SIGNED_IN),
    # Own-data summaries: empty for someone with no candidate profile.
    route("GET", "/me/dashboard", SIGNED_IN),
    route("GET", "/me/analytics", SIGNED_IN),
    route("GET", "/me/activity", SIGNED_IN),
    route("GET", "/candidates/me/completeness", SIGNED_IN),
    route("GET", "/candidate-access/requests/mine", SIGNED_IN),
    route("POST", "/invitations/accept", SIGNED_IN),
    # The candidate, on their own data.
    route("POST", "/candidates", CANDIDATE),
    route("GET", "/candidates/me", CANDIDATE),
    route("GET", "/candidates/me/cvs", CANDIDATE),
    route("GET", "/candidates/me/details", CANDIDATE),
    route("POST", "/assistant/ask", CANDIDATE),
    route("GET", "/jobs/{job_id}/evidence", CANDIDATE),
    route("PUT", "/candidates/me/details", CANDIDATE),
    route("GET", "/candidates/me/cvs/{cv_document_id}/download", CANDIDATE),
    route("GET", "/candidates/me/cvs/{cv_document_id}/extraction", CANDIDATE),
    route("POST", "/candidates/me/cvs/{cv_document_id}/retry", CANDIDATE),
    route("DELETE", "/candidates/me/cvs/{cv_document_id}", CANDIDATE),
    route("GET", "/candidates/{candidate_id}", CANDIDATE),
    route("PUT", "/candidates/{candidate_id}", CANDIDATE),
    route("POST", "/candidates/{candidate_id}/cv", CANDIDATE),
    route("GET", "/candidates/{candidate_id}/cv/{cv_document_id}", CANDIDATE),
    route("POST", "/candidates/{candidate_id}/cv/{cv_document_id}/approve", CANDIDATE),
    route("POST", "/candidates/{candidate_id}/cv/{cv_document_id}/activate", CANDIDATE),
    route("PATCH", "/candidate-access/requests/{access_request_id}/decision", CANDIDATE),
    route("GET", "/candidate-access/history/mine", CANDIDATE),
    route("GET", "/account/export", SIGNED_IN),
    route("GET", "/account/ai-usage", SIGNED_IN),
    route("GET", "/account/deletion", SIGNED_IN),
    route("POST", "/account/deletion", SIGNED_IN),
    route("DELETE", "/account/deletion", SIGNED_IN),
    route("GET", "/candidate-job-matches", CANDIDATE),
    route("POST", "/candidate-job-matches", CANDIDATE),
    route("GET", "/me/skill-gap", CANDIDATE),
    *[
        route(m, "/jobs" + p, CANDIDATE)
        for m, p in (
            ("GET", ""),
            ("GET", "/search"),
            ("GET", "/{job_id}"),
            ("PUT", "/{job_id}/save"),
            ("DELETE", "/{job_id}/save"),
        )
    ],
    *[
        route(m, "/job-applications" + p, CANDIDATE)
        for m, p in (
            ("GET", ""),
            ("POST", ""),
            ("GET", "/{application_id}"),
            ("POST", "/{application_id}/generate"),
            ("PUT", "/{application_id}/content"),
            ("POST", "/{application_id}/approve"),
            ("POST", "/{application_id}/withdraw"),
            ("GET", "/{application_id}/history"),
            ("GET", "/{application_id}/employer"),
            ("POST", "/{application_id}/employer"),
            ("GET", "/{application_id}/tracking"),
            ("POST", "/{application_id}/tracking"),
            ("POST", "/{application_id}/tracking/{event_id}/follow-up-done"),
        )
    ],
    *[
        route(m, "/interview-preparations" + p, CANDIDATE)
        for m, p in (
            ("GET", ""),
            ("POST", ""),
            ("GET", "/{preparation_id}"),
            ("PATCH", "/{preparation_id}"),
            ("DELETE", "/{preparation_id}"),
        )
    ],
    # Members (administrator or recruiter) of organisation A.
    *[
        route(m, "/job-descriptions" + p, ORG_A_MEMBERS)
        for m, p in (
            ("GET", ""),
            ("POST", ""),
            ("GET", "/{job_description_id}"),
            ("PATCH", "/{job_description_id}"),
            ("POST", "/{job_description_id}/publish"),
            ("POST", "/{job_description_id}/archive"),
            ("GET", "/{job_description_id}/extraction"),
            ("POST", "/{job_description_id}/retry-extraction"),
        )
    ],
    route("POST", "/candidate-access/requests", ORG_A_MEMBERS),
    route("POST", "/candidate-access/requests/by-email", ORG_A_MEMBERS),
    route("GET", "/candidate-access/requests", ORG_A_MEMBERS),
    route("GET", "/organizations/{organization_id}/insights", ORG_A_MEMBERS),
    *[
        route(m, "/organizations/{organization_id}/applications" + p, ORG_A_MEMBERS)
        for m, p in (
            ("GET", ""),
            ("GET", "/{received_id}"),
            ("POST", "/{received_id}/stage"),
            ("POST", "/{received_id}/notes"),
        )
    ],
    route("GET", "/organizations/{organization_id}/profile", ORG_A_MEMBERS),
    route("GET", "/candidate-access/candidates/{candidate_id}", ORG_A_MEMBERS),
    route("GET", "/candidate-access/candidates/{candidate_id}/cvs", ORG_A_MEMBERS),
    route("GET", "/candidate-access/candidates/{candidate_id}/evidence", ORG_A_MEMBERS),
    # Organisation A's administrator only.
    route("GET", "/candidate-access/history", ORG_A_ADMIN),
    *[
        route(m, "/organizations/{organization_id}" + p, ORG_A_ADMIN)
        for m, p in (
            ("GET", "/invitations"),
            ("POST", "/invitations"),
            ("POST", "/invitations/{invitation_id}/revoke"),
            ("GET", "/members"),
            ("POST", "/members/{user_id}/revoke"),
            ("PATCH", "/profile"),
            ("DELETE", "/profile/pending-change"),
        )
    ],
    # Platform administrators only.
    *[
        route(m, "/admin" + p, PLATFORM_ADMIN)
        for m, p in (
            ("GET", "/organizations"),
            ("POST", "/organizations/{organization_id}/approve"),
            ("POST", "/organizations/{organization_id}/reject"),
            ("POST", "/organizations/{organization_id}/suspend"),
            ("POST", "/organizations/{organization_id}/reactivate"),
            ("GET", "/users"),
            ("GET", "/users/{user_id}"),
            ("POST", "/users/{user_id}/suspend"),
            ("POST", "/users/{user_id}/reactivate"),
            ("GET", "/users/{user_id}/legal-hold"),
            ("POST", "/users/{user_id}/legal-hold"),
            ("POST", "/users/{user_id}/legal-hold/release"),
            ("GET", "/audit-events"),
            ("GET", "/organization-profile-changes"),
            ("POST", "/organization-profile-changes/{change_id}/approve"),
            ("POST", "/organization-profile-changes/{change_id}/reject"),
            ("GET", "/consent-events"),
            ("GET", "/metrics"),
            ("GET", "/registration-invitations"),
            ("POST", "/registration-invitations"),
            ("DELETE", "/registration-invitations/{invitation_id}"),
        )
    ],
]

REFUSED = {401, 403, 404}


def test_every_route_is_in_the_matrix():
    listed = sorted((method, path) for method, path, _ in MATRIX)
    assert len(listed) == len(set(listed)), "a route is listed twice"
    assert listed == observed_routes()


@pytest.mark.parametrize("method, path, allowed", MATRIX, ids=[f"{m} {p}" for m, p, _ in MATRIX])
def test_route_access(client, world, method, path, allowed):
    headers, ids = world
    url = fill(path, ids)
    # Everyone who must be refused goes first, so an allowed call cannot
    # change what they see.
    for persona in sorted(PERSONAS, key=lambda p: p in allowed):
        if persona in allowed and (method, path) in OWNER_NOT_CALLED:
            continue
        status = call(client, method, url, headers[persona], ids["organization_id"], path).status_code
        if persona in allowed:
            assert status not in (401, 403), f"{persona} was refused {method} {path}: {status}"
        else:
            assert status in REFUSED, f"{persona} was not refused {method} {path}: {status}"
