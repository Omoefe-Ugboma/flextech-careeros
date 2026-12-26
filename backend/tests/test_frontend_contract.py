"""Phase 7: the frontend's types match what the API returns.

The TypeScript interfaces the role pages are written against are read
from frontend/src and compared with real responses: every field the
frontend expects must be returned (optional ones may be missing), and
every field returned must be declared, so neither side can drift
silently. Skipped when the frontend sources are not present.
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit
from app.services.auth.token import create_access_token
from app.services.organizations.invitations import hash_invitation_token

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"

pytestmark = pytest.mark.skipif(not FRONTEND.is_dir(), reason="frontend sources not present")


def interfaces(relative_path):
    """{name: {field: (optional, nested)}} for the file's interfaces.
    Nested inline object types ({ ... } or { ... }[]) are parsed too."""
    source = (FRONTEND / relative_path).read_text(encoding="utf-8")
    source = re.sub(r"//[^\n]*", "", source)
    found = {}
    for match in re.finditer(r"export interface (\w+)(?: extends (\w+))?\s*\{", source):
        body, _ = _block(source, match.end())
        fields = _fields(body)
        if match.group(2):
            fields = {**found.get(match.group(2), {}), **fields}
        found[match.group(1)] = fields
    return found


def _block(source, start):
    depth = 1
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index], index + 1
    raise ValueError("unbalanced braces")


def _fields(body):
    fields, index = {}, 0
    pattern = re.compile(r"\s*(\w+)(\?)?:\s*")
    while index < len(body):
        match = pattern.match(body, index)
        if not match:
            index += 1
            continue
        name, optional, index = match.group(1), bool(match.group(2)), match.end()
        nested = None
        if body[index] == "{":
            inner, index = _block(body, index + 1)
            nested = _fields(inner)
        # Skip to the end of this field's type.
        depth = 0
        while index < len(body):
            ch = body[index]
            if ch in "{([<":
                depth += 1
            elif ch in "})]>":
                depth -= 1
            elif ch in ";\n" and depth <= 0:
                break
            index += 1
        fields[name] = (optional, nested)
    return fields


def check(value, fields, where):
    if isinstance(value, list):
        assert value, f"{where}: nothing to check (empty list)"
        for item in value:
            check(item, fields, where + "[]")
        return
    assert isinstance(value, dict), f"{where}: expected an object, got {type(value).__name__}"
    declared = set(fields)
    required = {name for name, (optional, _) in fields.items() if not optional}
    missing = required - set(value)
    undeclared = set(value) - declared
    assert not missing, f"{where}: the frontend expects {sorted(missing)}, the API does not return them"
    assert not undeclared, f"{where}: the API returns {sorted(undeclared)}, the frontend type does not declare them"
    for name, (_, nested) in fields.items():
        if nested and value.get(name) not in (None, []):
            check(value[name], nested, f"{where}.{name}")


@pytest.fixture
def api(client, test_db):
    now = datetime.now(timezone.utc)

    def user(email, *roles, name=None):
        u = User(email=email, full_name=name, hashed_password="x", is_active=True, is_verified=True)
        test_db.add(u)
        test_db.flush()
        for role in roles:
            test_db.add(UserRole(user_id=u.id, role=role))
        return u

    ops = user("ops@example.com", "platform_admin")
    admin = user("admin@a.example.com", name="Ada Admin")
    recruiter = user("rec@a.example.com", name="Rex Recruiter")
    org = Organization(
        name="A",
        company_email="hr@a.example.com",
        contact_phone="+44 20 7946 0002",
        website="https://a.example.com",
        description="Synthetic.",
        is_active=True,
        is_verified=True,
    )
    pending = Organization(name="P", company_email="hr@p.example.com", is_active=True, is_verified=False)
    test_db.add_all([org, pending])
    test_db.flush()
    test_db.add_all(
        [
            OrganizationMembership(
                user_id=admin.id, organization_id=org.id, role="company_admin", membership_status="active"
            ),
            OrganizationMembership(
                user_id=recruiter.id, organization_id=org.id, role="recruiter", membership_status="active"
            ),
            OrganizationInvitation(
                organization_id=org.id,
                email="new@example.com",
                role="recruiter",
                token_hash=hash_invitation_token("contract-test-token-0123456789"),
                invited_by_user_id=admin.id,
                expires_at=now + timedelta(hours=72),
            ),
        ]
    )
    audit.record(
        test_db,
        "organization.approved",
        actor_user_id=ops.id,
        organization_id=org.id,
        subject_user_id=admin.id,
        details={"activated_memberships": 1},
    )
    test_db.commit()

    def get(path, who, **kwargs):
        response = client.get(path, headers={"Authorization": f"Bearer {create_access_token(who.id)}"}, **kwargs)
        assert response.status_code == 200, (path, response.json())
        return response.json()

    return {"get": get, "ops": ops, "admin": admin, "recruiter": recruiter, "org": org, "client": client}


def test_user(api):
    types = interfaces("types/auth.ts")
    check(api["get"]("/api/v1/auth/me", api["admin"]), types["User"], "User")


def test_workspace(api):
    types = interfaces("lib/employerJobs.ts")
    body = api["get"]("/api/v1/me/workspace", api["admin"])
    check(body, types["Workspace"], "Workspace")
    check(body["organizations"], types["WorkspaceOrganization"], "WorkspaceOrganization")


def test_team(api):
    types = interfaces("lib/teamApi.ts")
    base = f"/api/v1/organizations/{api['org'].id}"
    check(api["get"](f"{base}/members", api["admin"]), types["Member"], "Member")
    check(api["get"](f"{base}/invitations", api["admin"]), types["Invitation"], "Invitation")


def test_invitation_lookup(api):
    types = interfaces("lib/invitations.ts")
    response = api["client"].post("/api/v1/invitations/lookup", json={"token": "contract-test-token-0123456789"})
    assert response.status_code == 200
    check(response.json(), types["InvitationSummary"], "InvitationSummary")


def test_platform_admin(api):
    types = interfaces("lib/adminApi.ts")
    get, ops = api["get"], api["ops"]
    check(
        get("/api/v1/admin/organizations", ops, params={"status": "all"}),
        types["AdminOrganization"],
        "AdminOrganization",
    )
    page = get("/api/v1/admin/users", ops)
    check(page, types["UserPage"], "UserPage")
    check(page["users"], types["AdminUser"], "AdminUser")
    audit = get("/api/v1/admin/audit-events", ops)
    check(audit, types["AuditPage"], "AuditPage")
    check(audit["events"], types["AuditEvent"], "AuditEvent")
    check(get("/api/v1/admin/metrics", ops), types["PlatformMetrics"], "PlatformMetrics")


def test_the_parser_reads_nested_and_optional_fields():
    types = interfaces("lib/adminApi.ts")
    admins = types["AdminOrganization"]["administrators"][1]
    assert set(admins) == {"user_id", "email", "full_name", "email_verified", "membership_status"}
    created = interfaces("lib/teamApi.ts")["InvitationCreated"]  # extends Invitation
    assert {"id", "email", "status", "invitation_email_sent"} <= set(created)
    assert interfaces("types/auth.ts")["User"]["full_name"][0] is True  # optional


def test_applications_sent_to_employers(api, test_db, monkeypatch):
    """The recruiter's list, and every declared field of the other answers."""
    from app.api import employer_applications as schemas
    from app.core.config import settings

    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)
    types = interfaces("lib/employerApplications.ts")
    listed = api["get"](f"/api/v1/organizations/{api['org'].id}/applications", api["recruiter"])
    check(listed, types["ReceivedList"], "ReceivedList")
    for name, model in (
        ("SendingStatus", schemas.SendingStatus),
        ("ReceivedApplication", schemas.ReceivedApplication),
        ("ReceivedDetail", schemas.ReceivedApplicationDetail),
    ):
        check(dict.fromkeys(model.model_fields), types[name], name)


def test_consent_and_insights(api, test_db):
    from app.models import Candidate

    types = interfaces("lib/consentApi.ts")
    client, org = api["client"], api["org"]
    cal = User(email="cal@example.com", full_name="Cal", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(cal)
    test_db.flush()
    test_db.add(UserRole(user_id=cal.id, role="job_seeker"))
    test_db.add(Candidate(user_id=cal.id, full_name="Cal", email="cal@example.com", professional_headline="Analyst"))
    test_db.commit()
    recruiter = {"Authorization": f"Bearer {create_access_token(api['recruiter'].id)}"}
    sent = client.post(
        "/api/v1/candidate-access/requests/by-email",
        headers=recruiter,
        params={"organization_id": org.id},
        json={"email": "cal@example.com"},
    )
    assert sent.status_code == 202
    check(sent.json(), types["AccessRequestSent"], "AccessRequestSent")

    mine = api["get"]("/api/v1/candidate-access/requests/mine", cal)
    check(mine, types["CandidateAccessRequest"], "CandidateAccessRequest")
    cal_h = {"Authorization": f"Bearer {create_access_token(cal.id)}"}
    assert (
        client.patch(
            f"/api/v1/candidate-access/requests/{mine[0]['id']}/decision", headers=cal_h, json={"decision": "granted"}
        ).status_code
        == 200
    )

    listed = api["get"]("/api/v1/candidate-access/requests", api["recruiter"], params={"organization_id": org.id})
    check(listed, types["OrganizationAccessRequest"], "OrganizationAccessRequest")
    candidate_id = listed[0]["candidate_id"]
    check(
        api["get"](
            f"/api/v1/candidate-access/candidates/{candidate_id}", api["recruiter"], params={"organization_id": org.id}
        ),
        types["SharedCandidate"],
        "SharedCandidate",
    )
    check(
        api["get"](f"/api/v1/organizations/{org.id}/insights", api["recruiter"]),
        types["OrganizationInsights"],
        "OrganizationInsights",
    )


def test_document_assistant(api, test_db, monkeypatch):
    """Grounded answers and evidence: the shapes the frontend reads."""
    from app.models import Candidate, CVDocument, JobDescription
    from app.schemas.assistant import GroundedAnswerOutput
    from app.services.rag import answering, embedder
    from tests.rag_fakes import FakeEmbedder

    monkeypatch.setattr(embedder, "embed", FakeEmbedder())
    monkeypatch.setattr(
        answering,
        "_generate",
        lambda q, sources: GroundedAnswerOutput(
            answer="Yes.", source_ids=[sources[0]["id"]], insufficient_evidence=False
        ),
    )
    types = interfaces("lib/assistantApi.ts")
    cal = User(email="cal@example.com", full_name="Cal", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(cal)
    test_db.flush()
    test_db.add(UserRole(user_id=cal.id, role="job_seeker"))
    candidate = Candidate(user_id=cal.id, full_name="Cal", email="cal@example.com")
    test_db.add(candidate)
    test_db.flush()
    test_db.add(
        CVDocument(
            candidate_id=candidate.id,
            is_active=True,
            original_filename="cv.pdf",
            stored_filename="s.pdf",
            file_path="storage/s.pdf",
            file_type="pdf",
            file_size=1,
            processing_status="processed",
            review_status="approved",
            approved_data={"skills": ["Python", "SQL"]},
        )
    )
    job = JobDescription(
        job_title="Analyst",
        original_description="Python and SQL analysis work. " * 3,
        processing_status="processed",
        visibility_status="published",
        extracted_data={
            "required_skills": ["Python"],
            "preferred_skills": ["Tableau"],
            "qualifications": [],
            "responsibilities": [],
        },
    )
    test_db.add(job)
    test_db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(cal.id)}"}

    answer = api["client"].post("/api/v1/assistant/ask", headers=headers, json={"question": "Have I used Python?"})
    assert answer.status_code == 200
    check(answer.json(), types["Answer"], "Answer")
    check(answer.json()["sources"], types["AnswerSource"], "AnswerSource")
    evidence = api["get"](f"/api/v1/jobs/{job.id}/evidence", cal)
    check(evidence, types["JobEvidence"], "JobEvidence")
    check(evidence["requirements"], types["RequirementEvidence"], "RequirementEvidence")
    check([e for r in evidence["requirements"] for e in r["evidence"]], types["EvidenceItem"], "EvidenceItem")


def test_every_audit_action_has_a_label_in_the_admin_audit_page():
    """The admin audit page labels each action it may show. A new backend
    action without a label would appear as a raw code to administrators."""
    source = (FRONTEND / "lib" / "adminApi.ts").read_text(encoding="utf-8")
    block = source.split("export const AUDIT_ACTIONS", 1)[1].split("};", 1)[0]
    labelled = set(re.findall(r'"([a-z_]+\.[a-z_]+)":', block))
    assert labelled == set(audit.AUDIT_ACTIONS)
