"""Cross-tenant isolation sweep (Phase 3, P3).

Two complete tenants are seeded: organisation A with its members, a
candidate A who applied to A's job; and organisation B with its admin, a
candidate B who applied to B's job and granted B access. Every text field
a person would see in B's records carries the marker LEAKB.

Then every GET route of the application (from the role matrix) is called
as each of A's people (candidate A, A's recruiter, A's administrator),
with A's real ids, and no response may contain LEAKB. A positive control
checks that the sweep does see A's own data (marker OWNA), so an
endpoint that returns nothing cannot pass by accident.

The role matrix (test_role_matrix.py) checks who may call each route;
this checks what a permitted caller gets back. Synthetic data only.
"""

import pytest
from app.core.config import settings
from app.models.candidate import Candidate
from app.models.candidate_organization_access import CandidateOrganizationAccess
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit
from app.services.auth.token import create_access_token

from test_audit_integrity_postgres import add
from test_role_matrix import MATRIX, fill

LEAK = "LEAKB"
# B's published job: public on the job board by design, so it carries its
# own marker. B's organisation name is LEAKB (the job's company_name is
# the public label).
PUBLIC = "PUBLICB"
OWN = "OWNA"
A_PERSONAS = ("candidate", "recruiter", "company_admin")


@pytest.fixture
def tenants(test_db, monkeypatch):
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)
    db = test_db

    def user(email, name, *roles):
        u = User(email=email, full_name=name, hashed_password="x", is_active=True, is_verified=True)
        db.add(u)
        db.flush()
        for role in roles:
            db.add(UserRole(user_id=u.id, role=role))
        return u

    people = {
        "candidate": user("own-a.candidate@example.com", f"{OWN} Candidate", "job_seeker"),
        "recruiter": user("own-a.recruiter@a.example.com", f"{OWN} Recruiter"),
        "company_admin": user("own-a.admin@a.example.com", f"{OWN} Admin"),
        "candidate_b": user("leakb.candidate@example.com", f"{LEAK} Candidate", "job_seeker"),
        "admin_b": user("leakb.admin@b.example.com", f"{LEAK} Admin"),
    }
    org_a = Organization(name=f"{OWN} Org", company_email="hr@own-a.example.com", is_active=True, is_verified=True)
    org_b = Organization(name=f"{LEAK} Org", company_email="hr@leakb.example.com", is_active=True, is_verified=True)
    db.add_all([org_a, org_b])
    db.flush()
    for name, org, role in (
        ("recruiter", org_a, "recruiter"),
        ("company_admin", org_a, "company_admin"),
        ("admin_b", org_b, "company_admin"),
    ):
        db.add(
            OrganizationMembership(
                user_id=people[name].id, organization_id=org.id, role=role, membership_status="active"
            )
        )
    db.flush()

    conn = db.connection()
    ids = {}
    for tag, owner, org, marker, job_marker in (
        ("a", "candidate", org_a, OWN, OWN),
        ("b", "candidate_b", org_b, LEAK, PUBLIC),
    ):
        cand = Candidate(
            user_id=people[owner].id,
            full_name=f"{marker} Person",
            email=people[owner].email,
            location=f"{marker} Town",
            professional_headline=f"{marker} headline",
            professional_summary=f"{marker} summary",
        )
        db.add(cand)
        db.flush()
        cv = add(
            conn,
            "cv_documents",
            candidate_id=cand.id,
            original_filename=f"{marker}-cv.pdf",
            extracted_data={"full_name": f"{marker} Person", "skills": [f"{marker} skill"]},
            approved_data={"full_name": f"{marker} Person", "skills": [f"{marker} skill"]},
        )
        job = add(
            conn,
            "job_descriptions",
            organization_id=org.id,
            job_title=f"{job_marker} Engineer",
            original_description=f"{job_marker} job description text",
            company_name=f"{job_marker} Org",
            location=f"{job_marker} City",
            extracted_data={"job_title": f"{job_marker} Engineer", "required_skills": [f"{job_marker} skill"]},
            processing_status="processed",
            visibility_status="published",
        )
        application = add(
            conn,
            "job_applications",
            candidate_id=cand.id,
            cv_document_id=cv,
            job_description_id=job,
            cv_snapshot={"skills": [f"{marker} skill"]},
        )
        approval = add(
            conn,
            "job_application_approvals",
            application_id=application,
            application_id_snapshot=application,
            actor_user_id_snapshot=people[owner].id,
            approved_content={"cover_letter": f"{marker} letter", "fit_points": []},
        )
        received = add(
            conn, "employer_applications", application_id=application, approval_id=approval, organization_id=org.id
        )
        add(conn, "employer_application_events", employer_application_id=received, kind="note", note=f"{marker} note")
        match = add(
            conn,
            "candidate_job_matches",
            candidate_id=cand.id,
            cv_document_id=cv,
            job_description_id=job,
            match_results={"summary": f"{marker} match summary"},
        )
        db.add(
            CandidateOrganizationAccess(
                candidate_id=cand.id,
                organization_id=org.id,
                requested_by_user_id=people["recruiter" if tag == "a" else "admin_b"].id,
                access_status="granted",
            )
        )
        audit.record(
            db,
            "job.created",
            actor_user_id=people["recruiter" if tag == "a" else "admin_b"].id,
            organization_id=org.id,
            details={"title": f"{marker} Engineer"},
        )
        ids[tag] = {
            "candidate_id": cand.id,
            "organization_id": org.id,
            "cv_document_id": cv,
            "job_description_id": job,
            "job_id": job,
            "application_id": application,
            "match_id": match,
            "received_id": received,
        }
    db.commit()

    a = ids["a"]
    path_ids = {
        **a,
        "user_id": people["recruiter"].id,
        "access_request_id": 9999,
        "event_id": 9999,
        "preparation_id": 9999,
        "invitation_id": 9999,
        "change_id": 9999,
        "session_id": 9999,
    }
    headers = {name: {"Authorization": f"Bearer {create_access_token(u.id)}"} for name, u in people.items()}
    return headers, path_ids


GET_ROUTES = [(path, allowed) for method, path, allowed in MATRIX if method == "GET"]


def test_no_route_shows_tenant_b_data_to_tenant_a(client, tenants):
    headers, ids = tenants
    leaks, own_seen, called = [], set(), 0
    for path, allowed in GET_ROUTES:
        url = fill(path, ids)
        for persona in A_PERSONAS:
            if persona not in allowed:
                continue
            response = client.get(
                url,
                headers=headers[persona],
                params={"organization_id": ids["organization_id"], "job_id": ids["job_id"]},
            )
            called += 1
            body = response.text
            if LEAK in body:
                leaks.append(f"{persona} GET {path} ({response.status_code})")
            if OWN in body and response.status_code == 200:
                own_seen.add(path)
    assert leaks == [], "tenant B data shown to tenant A:\n" + "\n".join(leaks)
    # Published jobs are public: candidate A sees B's on the job board.
    board = client.get("/api/v1/jobs", headers=headers["candidate"]).text
    assert PUBLIC in board and LEAK not in board
    # Positive control: the sweep reached real data of A's.
    assert called > 30
    assert len(own_seen) >= 8, sorted(own_seen)


@pytest.mark.parametrize(
    "persona, template",
    [
        ("candidate", "/api/v1/candidates/{candidate_id}"),
        ("candidate", "/api/v1/candidates/{candidate_id}/cv/{cv_document_id}"),
        ("candidate", "/api/v1/candidates/me/cvs/{cv_document_id}/extraction"),
        ("candidate", "/api/v1/candidates/me/cvs/{cv_document_id}/download"),
        ("recruiter", "/api/v1/candidate-access/candidates/{candidate_id}"),
        ("recruiter", "/api/v1/candidate-access/candidates/{candidate_id}/cvs"),
        ("company_admin", "/api/v1/candidate-access/candidates/{candidate_id}/evidence"),
        ("recruiter", "/api/v1/jobs/{job_id}/evidence"),
        ("company_admin", "/api/v1/organizations/{organization_id}/insights"),
        ("recruiter", "/api/v1/organizations/{organization_id}/applications"),
    ],
)
def test_tenant_b_ids_give_tenant_a_nothing(client, test_db, tenants, persona, template):
    """Guessing B's ids gives A nothing: refused, never B's record."""
    from sqlalchemy import select

    from app.models import CVDocument, JobDescription

    headers, ids = tenants
    assert template in {path for path, _ in GET_ROUTES}, template
    b_ids = {
        "candidate_id": test_db.scalar(select(Candidate.id).where(Candidate.full_name == f"{LEAK} Person")),
        "cv_document_id": test_db.scalar(select(CVDocument.id).where(CVDocument.original_filename == f"{LEAK}-cv.pdf")),
        "job_id": test_db.scalar(select(JobDescription.id).where(JobDescription.job_title == f"{PUBLIC} Engineer")),
        "organization_id": test_db.scalar(select(Organization.id).where(Organization.name == f"{LEAK} Org")),
    }
    url = fill(template, b_ids)
    # The organisation-role check reads A's organisation from the query.
    response = client.get(
        url, headers=headers[persona], params={"organization_id": ids["organization_id"], "job_id": ids["job_id"]}
    )
    assert response.status_code in (403, 404), (response.status_code, response.text[:200])
    assert LEAK not in response.text
