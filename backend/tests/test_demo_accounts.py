"""View-only demo accounts (docs/demo/demo-access-design.md), enforced on
the server: what they can open, and everything they must be refused."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app import models
from app.core import demo_accounts
from app.core.config import settings
from app.core.demo_accounts import DOMAIN, PERSONAS, is_demo_address
from app.integrations import openai_client
from app.models.ai_usage_event import AIUsageEvent
from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.models.user_role import UserRole
from app.services import email as email_service
from app.services.auth import password_reset, refresh
from app.services.auth.password import hash_password, verify_password
from app.services.auth.token import create_access_token
from app.services.processing.recovery import run_recovery_pass
from scripts import demo_credentials, platform_admin_provisioning, seed_demo, seed_showcase
from rag_fakes import FakeEmbedder
from test_role_matrix import observed_routes
from test_seed_showcase import YES, count, run, seeded, seeded_copy, snapshot  # noqa: F401  (fixtures)

PERSONA_IDS = [persona.id for persona in PERSONAS]
EMAIL = {persona.id: persona.email for persona in PERSONAS}
# The only changing requests that need no signed-in account.
WITHOUT_ACCOUNT = {
    "/api/v1/auth/demo",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/register",
    "/api/v1/auth/register/company",
    "/api/v1/auth/resend-verification",
    "/api/v1/auth/registration-invitation/lookup",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/verify-email",
    "/api/v1/invitations/accept-new",
    "/api/v1/invitations/lookup",
}


@pytest.fixture
def open_demo(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)


def account(db, email):
    return db.scalar(select(User).where(User.email == email))


def bearer(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def enter(client, persona):
    response = client.post("/api/v1/auth/demo", json={"persona": persona})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def own_ids(db, user):
    """Path ids of the account's own records, so only the demo rule can refuse."""
    from app.models.organization_membership import OrganizationMembership

    candidate = db.scalar(select(models.Candidate.id).where(models.Candidate.user_id == user.id)) or 0
    organization = (
        db.scalar(
            select(OrganizationMembership.organization_id).where(OrganizationMembership.user_id == user.id).limit(1)
        )
        or 0
    )

    def first(model, *where):
        return db.scalar(select(model.id).where(*where).order_by(model.id).limit(1)) or 1

    job = first(models.JobDescription, models.JobDescription.organization_id == organization)
    Access = models.CandidateOrganizationAccess
    shared = db.scalar(
        select(Access.candidate_id).where(Access.organization_id == organization, Access.access_status == "granted")
    )
    return {
        "candidate_id": candidate or shared or 1,
        "organization_id": organization or 1,
        "user_id": user.id,
        "access_request_id": first(Access, (Access.candidate_id == candidate) | (Access.organization_id == organization)),
        "cv_document_id": first(models.CVDocument, models.CVDocument.candidate_id == candidate),
        "job_description_id": job,
        "job_id": job if organization else first(models.JobDescription, models.JobDescription.visibility_status == "published"),
        "application_id": first(models.JobApplication, models.JobApplication.candidate_id == candidate),
        "event_id": 1,
        "preparation_id": first(models.InterviewPreparation, models.InterviewPreparation.candidate_id == candidate),
        "invitation_id": 1,
        "received_id": first(
            models.EmployerApplication, models.EmployerApplication.organization_id == organization
        ),
        "change_id": 1,
        "session_id": 1,
    }  # fmt: skip


def fill(path, ids):
    for name, value in ids.items():
        path = path.replace("{" + name + "}", str(value))
    assert "{" not in path, path
    return path


# --- Who is a demo account ---


def test_addresses():
    everyone = [*seed_showcase.account_emails(), seed_demo.CANDIDATE_EMAIL, seed_demo.EMPLOYER_EMAIL]
    assert len(everyone) == 15 and all(is_demo_address(email) for email in everyone)
    assert is_demo_address("AMARA.Vossbury@Demo.Example.com ")
    for real in (
        None,
        "",
        "someone@example.com",
        "a@notdemo.example.com",
        "a@demo.example.com.evil.net",
    ):
        assert not is_demo_address(real), real
    assert set(EMAIL.values()) <= set(seed_showcase.account_emails())


# --- Every changing request is refused ---


@pytest.mark.parametrize("email", [*EMAIL.values(), seed_demo.CANDIDATE_EMAIL, seed_demo.EMPLOYER_EMAIL])
def test_every_changing_endpoint_is_refused(run, client, seeded, email, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)
    assert run("seed", YES, script=seed_demo) == 0
    user = account(seeded, email)
    headers, ids, before = bearer(user), own_ids(seeded, user), snapshot(seeded)
    changing = [(m, p) for m, p in observed_routes() if m not in demo_accounts.READING]
    assert WITHOUT_ACCOUNT < {path for _, path in changing} and len(changing) > 50
    for method, path in changing:
        if path in WITHOUT_ACCOUNT:
            continue
        response = client.request(method, fill(path, ids), headers=headers, json={})
        assert (response.status_code, response.json()["code"]) == (403, "demo_view_only"), (method, path)
    seeded.expire_all()
    assert snapshot(seeded) == before


def test_real_changes_are_refused_with_complete_requests(client, seeded):  # noqa: F811
    """The same rule with requests that would otherwise succeed."""
    amara, rosalind = account(seeded, EMAIL["candidate"]), account(seeded, EMAIL["company_admin"])
    ids, team = own_ids(seeded, amara), own_ids(seeded, rosalind)
    before = snapshot(seeded)
    requests = [
        (amara, "post", f"/api/v1/candidates/{ids['candidate_id']}/cv",
         {"files": {"file": ("cv.pdf", b"%PDF-1.4", "application/pdf")}, "data": {"data_acknowledgement": "synthetic_data"}}),
        (amara, "post", "/api/v1/assistant/ask", {"json": {"question": "What experience do I have with Python?"}}),
        (amara, "post", "/api/v1/auth/change-password",
         {"json": {"current_password": "anything-at-all", "new_password": "Another-Long-Pass-2026"}}),
        (amara, "put", f"/api/v1/jobs/{ids['job_id']}/save", {}),
        (rosalind, "post", f"/api/v1/organizations/{team['organization_id']}/invitations",
         {"json": {"email": "a.stranger@outside.example.org"}}),
        (rosalind, "post", "/api/v1/auth/sessions/revoke-others", {}),
    ]  # fmt: skip
    for user, method, path, body in requests:
        response = getattr(client, method)(path, headers=bearer(user), **body)
        assert (response.status_code, response.json()["code"]) == (403, "demo_view_only"), path
    seeded.expire_all()
    assert snapshot(seeded) == before


# --- Reading: works, uses no AI, stays inside the tenant ---


@pytest.fixture
def ai_calls(monkeypatch):
    """AI looks configured; any call that got through is recorded."""
    calls = FakeEmbedder()
    monkeypatch.setattr("app.services.rag.embedder.embed", calls)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "not-a-key")

    def generated(*args, **kwargs):
        calls.calls.append(["generation"])
        raise AssertionError("A demo account reached the AI.")

    monkeypatch.setattr(openai_client, "call_openai", generated, raising=False)
    return calls


@pytest.mark.parametrize("persona", PERSONA_IDS)
def test_reading_never_uses_ai_or_reaches_administration(client, seeded, ai_calls, persona, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "EMPLOYER_APPLICATIONS_ENABLED", True)
    user = account(seeded, EMAIL[persona])
    headers, ids = bearer(user), own_ids(seeded, user)
    refused, opened = [], 0
    for method, path in observed_routes():
        if method != "GET" or not path.startswith("/api/v1/"):
            continue
        query = {"organization_id": ids["organization_id"], "job_id": ids["job_id"]}
        response = client.get(fill(path, ids), headers=headers, params=query)
        assert response.status_code < 500, (path, response.text)
        opened += response.status_code == 200
        if path.startswith("/api/v1/admin/"):
            assert response.status_code == 403, path
        elif response.status_code == 403 and response.json()["code"] == "demo_view_only":
            refused.append(path)
    assert ai_calls.calls == [] and count(seeded, AIUsageEvent) == 0
    assert "/api/v1/account/export" in refused
    evidence = [path for path in refused if path.endswith("/evidence")]
    # Jonah has no approved CV yet, and an administrator may read shared evidence too.
    assert len(evidence) == (0 if persona == "new_candidate" else 1), refused
    assert opened >= 12


def test_other_tenants_stay_closed(client, seeded):  # noqa: F811
    amara, jonah = account(seeded, EMAIL["candidate"]), account(seeded, EMAIL["new_candidate"])
    theirs = own_ids(seeded, amara)
    for path in (
        f"/api/v1/candidates/{theirs['candidate_id']}",
        f"/api/v1/job-applications/{theirs['application_id']}",
        f"/api/v1/interview-preparations/{theirs['preparation_id']}",
        f"/api/v1/candidates/me/cvs/{theirs['cv_document_id']}/extraction",
    ):
        assert client.get(path, headers=bearer(amara)).status_code == 200, path
        assert client.get(path, headers=bearer(jonah)).status_code in (403, 404), path
    idris, rosalind = account(seeded, EMAIL["recruiter"]), account(seeded, EMAIL["company_admin"])
    meadowgate = own_ids(seeded, rosalind)["organization_id"]
    for page in ("insights", "profile"):
        path = f"/api/v1/organizations/{meadowgate}/{page}"
        assert client.get(path, headers=bearer(rosalind)).status_code == 200
        assert client.get(path, headers=bearer(idris)).status_code == 403


def test_a_platform_role_gives_a_demo_account_nothing(client, seeded, open_demo):  # noqa: F811
    amara = account(seeded, EMAIL["candidate"])
    seeded.add(UserRole(user_id=amara.id, role="platform_admin"))
    seeded.commit()
    assert client.get("/api/v1/admin/users", headers=bearer(amara)).status_code == 403
    assert client.post("/api/v1/auth/demo", json={"persona": "candidate"}).status_code == 404
    with pytest.raises(platform_admin_provisioning.ProvisioningRefused, match="demo account"):
        platform_admin_provisioning.grant(seeded, EMAIL["recruiter"], "a long enough reason", "Operator")


# --- Opening the demo ---


def test_switched_off_by_default(client, seeded, monkeypatch):  # noqa: F811
    assert type(settings).model_fields["DEMO_LOGIN_ENABLED"].default is False
    assert client.get("/api/v1/config").json()["demo_personas"] == []
    assert client.post("/api/v1/auth/demo", json={"persona": "candidate"}).status_code == 404
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)
    monkeypatch.setattr(settings, "DATA_MODE", "live")
    assert client.post("/api/v1/auth/demo", json={"persona": "candidate"}).status_code == 404


@pytest.mark.parametrize("persona", PERSONA_IDS)
def test_opens_a_short_view_only_session(client, seeded, open_demo, persona):  # noqa: F811
    offered = client.get("/api/v1/config").json()["demo_personas"]
    assert [p["id"] for p in offered] == PERSONA_IDS and "email" not in offered[0]
    response = client.post("/api/v1/auth/demo", json={"persona": persona})
    cookie = response.headers["set-cookie"]
    assert "Max-Age=7200" in cookie and "HttpOnly" in cookie
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["email"] == EMAIL[persona] and me["is_demo"] is True
    assert client.get("/api/v1/me/workspace", headers=headers).status_code == 200
    family = seeded.scalar(select(RefreshTokenFamily).order_by(RefreshTokenFamily.id.desc()).limit(1))
    assert family.absolute_expires_at - family.created_at == timedelta(hours=2)
    assert client.post("/api/v1/auth/refresh").status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_only_the_four_people_can_be_opened(client, seeded, open_demo):  # noqa: F811
    for other in ("tomasz", "admin", EMAIL["candidate"], "demo.candidate@example.com", "CANDIDATE"):
        assert client.post("/api/v1/auth/demo", json={"persona": other}).status_code == 404, other
    for field, value in (("is_active", False), ("is_verified", False)):
        seeded.execute(update(User).where(User.email == EMAIL["recruiter"]).values(**{field: value}))
        seeded.commit()
        assert client.post("/api/v1/auth/demo", json={"persona": "recruiter"}).status_code == 404
        seeded.execute(update(User).values(is_active=True, is_verified=True))
        seeded.commit()


def test_not_seeded_is_a_plain_404(client, open_demo):
    assert client.post("/api/v1/auth/demo", json={"persona": "candidate"}).status_code == 404


def test_visitors_do_not_see_or_end_each_others_sessions(client, seeded, open_demo):  # noqa: F811
    first = enter(client, "candidate")
    second = enter(client, "candidate")
    for headers in (first, second):
        sessions = client.get("/api/v1/auth/sessions", headers=headers).json()
        assert [s["current"] for s in sessions] == [True]
    client.post("/api/v1/auth/logout")  # the second visitor's cookie
    assert client.get("/api/v1/auth/me", headers=second).status_code == 401
    assert client.get("/api/v1/auth/me", headers=first).status_code == 200


def test_opening_is_limited(client, seeded, open_demo, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.services.auth.demo.ENTRIES_PER_DAY", 2)
    enter(client, "candidate")
    enter(client, "recruiter")
    response = client.post("/api/v1/auth/demo", json={"persona": "candidate"})
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 80000


def test_one_visitor_is_limited(client, seeded, open_demo, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.services.auth.demo.ENTRIES_PER_VISITOR_PER_HOUR", 1)
    monkeypatch.setattr("app.services.auth.rate_limits.visitor_address", lambda request: request.headers["x-test"])
    body = {"persona": "candidate"}
    assert client.post("/api/v1/auth/demo", json=body, headers={"x-test": "203.0.113.5"}).status_code == 200
    assert client.post("/api/v1/auth/demo", json=body, headers={"x-test": "203.0.113.5"}).status_code == 429
    assert client.post("/api/v1/auth/demo", json=body, headers={"x-test": "198.51.100.7"}).status_code == 200


def test_locking_out_a_demo_address_does_not_close_the_demo(client, seeded, open_demo):  # noqa: F811
    for _ in range(settings.LOGIN_MAX_ACCOUNT_FAILURES + 1):
        wrong = {"email": EMAIL["candidate"], "password": "a-wrong-password"}
        assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
    enter(client, "candidate")


# --- Email, registration and passwords ---


def test_no_email_goes_to_a_demo_address(client, seeded, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(settings, "EMAIL_SINK_DIR", str(tmp_path / "mail"))
    # The real senders, as far as the file that stands in for the provider.
    monkeypatch.setattr("app.api.auth.send_password_reset_email", email_service.send_password_reset_email)
    monkeypatch.setattr("app.api.auth.send_verification_email", email_service.send_verification_email)
    known = client.post("/api/v1/auth/forgot-password", json={"email": EMAIL["candidate"]})
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    client.post("/api/v1/auth/resend-verification", json={"email": EMAIL["recruiter"]})
    for address in (*EMAIL.values(), *demo_accounts.OLDER_ADDRESSES):
        email_service.send_email(recipient=address, subject="x", html_content="x")
    assert count(seeded, PasswordResetToken) == 0 and not (tmp_path / "mail").exists()
    email_service.send_email(recipient="someone@example.com", subject="x", html_content="x")
    assert len(list((tmp_path / "mail").iterdir())) == 1


def test_demo_addresses_cannot_be_registered(client, seeded):  # noqa: F811
    before = snapshot(seeded)
    password = "A-Long-Enough-Pass-2026"
    for email in (EMAIL["candidate"], f"newcomer@{DOMAIN}", seed_demo.EMPLOYER_EMAIL):
        body = {"email": email, "password": password, "full_name": "New Comer"}
        answer = client.post("/api/v1/auth/register", json=body)
        assert answer.status_code == 400 and "reserved" in answer.json()["detail"], answer.text
    company = {"company_name": "Newco", "company_email": seed_demo.ORGANIZATION_EMAIL, "admin_email": "a@newco.example.org",
               "password": password, "admin_full_name": "New Comer", "contact_phone": "01632 960199"}  # fmt: skip
    answer = client.post("/api/v1/auth/register/company", json=company)
    assert answer.status_code == 400 and "reserved" in answer.json()["detail"], answer.text
    after = snapshot(seeded)
    assert after["users"] == before["users"] and after["organizations"] == before["organizations"]


def test_an_existing_reset_link_no_longer_works(client, seeded):  # noqa: F811
    amara = account(seeded, EMAIL["candidate"])
    raw = password_reset.create_password_reset_token(seeded, amara.id)
    seeded.commit()
    body = {"token": raw, "new_password": "Another-Long-Pass-2026"}
    assert client.post("/api/v1/auth/reset-password", json=body).status_code == 400
    seeded.expire_all()
    assert not verify_password("Another-Long-Pass-2026", account(seeded, EMAIL["candidate"]).hashed_password)


def test_every_account_has_its_own_password(seeded, capsys):  # noqa: F811
    hashes = [account(seeded, email).hashed_password for email in seed_showcase.account_emails()]
    assert len(set(hashes)) == 13 and all(h.startswith("$argon2") for h in hashes)
    assert capsys.readouterr().out == ""


def test_seeding_needs_and_shows_no_password(run, test_db, monkeypatch, capsys):  # noqa: F811
    made = []
    monkeypatch.setattr(demo_credentials, "new_password", lambda: made.append(f"secret-{len(made)}-value") or made[-1])
    assert run("seed", YES, password="") == 0
    output = capsys.readouterr().out
    assert len(made) == 13 and not any(password in output for password in made)
    assert verify_password(made[0], account(test_db, "helena.crosswaite@harbourline.demo.example.com").hashed_password)


def test_close_gives_every_demo_account_a_new_password(run, seeded, capsys):  # noqa: F811
    assert run("seed", YES, script=seed_demo, password="the-old-shared-password") == 0
    genuine = User(email="genuine@example.com", hashed_password=hash_password("genuine-password-1"), is_verified=True)
    seeded.add(genuine)
    # As in production today: the employer has the shared password too.
    employer = account(seeded, seed_demo.EMPLOYER_EMAIL)
    employer.hashed_password = hash_password("the-old-shared-password")
    seeded.commit()
    refresh.start_session(seeded, employer.id, employer.hashed_password)
    before = dict(seeded.execute(select(User.email, User.hashed_password)).all())

    def close(*args, password):
        return run("close", *args, script=demo_credentials, password=password)

    assert close(password="the-new-release-password") == 0
    assert dict(seeded.execute(select(User.email, User.hashed_password)).all()) == before
    assert close("--execute", password="the-new-release-password") == 0
    after = dict(seeded.execute(select(User.email, User.hashed_password)).all())
    assert after.pop("genuine@example.com") == before["genuine@example.com"]
    assert len(set(after.values())) == 15 and not set(after.values()) & set(before.values())
    assert verify_password("the-new-release-password", after[seed_demo.CANDIDATE_EMAIL])
    assert not verify_password("the-old-shared-password", after[seed_demo.EMPLOYER_EMAIL])
    assert seeded.scalar(select(func.count(RefreshTokenFamily.id)).where(RefreshTokenFamily.revoked_at.is_(None))) == 0
    assert "the-new-release-password" not in capsys.readouterr().out
    assert close("--execute", password="") == 0
    assert not verify_password("the-new-release-password", account(seeded, seed_demo.CANDIDATE_EMAIL).hashed_password)


def test_issue_shows_one_password_once_on_a_terminal_only(run, client, seeded, monkeypatch, capsys):  # noqa: F811
    email = EMAIL["recruiter"]
    before = account(seeded, email).hashed_password
    assert run("issue", email, script=demo_credentials) == 2
    assert account(seeded, email).hashed_password == before
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    capsys.readouterr()
    assert run("issue", email, script=demo_credentials) == 0
    password = capsys.readouterr().out.split("shown once: ")[1].split()[0]
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200 and "Max-Age=7200" in login.headers["set-cookie"]
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.post("/api/v1/auth/sessions/revoke-others", headers=headers).json()["code"] == "demo_view_only"
    assert run("issue", "genuine@example.com", script=demo_credentials) == 1


# --- Crash recovery ---


def test_recovery_ends_demo_work_without_ai(seeded, monkeypatch):  # noqa: F811
    """An interrupted seed can leave a CV or job half-made."""

    def reached(*args, **kwargs):
        raise AssertionError("Recovery would have used paid AI for a demo account.")

    monkeypatch.setattr("app.services.cv.processing.extract_candidate_information", reached)
    monkeypatch.setattr("app.services.job_description.processing.extract_job_requirements", reached)
    old = datetime.now(timezone.utc) - timedelta(hours=1)
    cv = seeded.scalar(select(models.CVDocument).where(models.CVDocument.processing_status == "processed").limit(1))
    job = seeded.scalar(select(models.JobDescription).limit(1))
    for record, status in ((cv, "text_extracted"), (job, "pending")):
        record.processing_status, record.processing_token = status, "abandoned"
        record.processing_started_at, record.processing_attempts = old, 1
    seeded.commit()
    from sqlalchemy.orm import sessionmaker

    result = run_recovery_pass(session_factory=sessionmaker(bind=seeded.get_bind(), autoflush=False))
    seeded.expire_all()
    assert (result.finalized, result.recovered, result.errors) == (2, 0, 0)
    assert {cv.processing_status, job.processing_status} == {"extraction_failed"}
    assert count(seeded, AIUsageEvent) == 0


# --- Everyone else ---


def test_an_ordinary_account_is_not_restricted(client, seeded):  # noqa: F811
    user = User(email="someone@example.com", hashed_password="x", is_active=True, is_verified=True)
    seeded.add(user)
    seeded.flush()
    seeded.add_all([UserRole(user_id=user.id, role="job_seeker"),
                    models.Candidate(user_id=user.id, full_name="Some One", email=user.email)])  # fmt: skip
    seeded.commit()
    job = seeded.scalar(
        select(models.JobDescription.id).where(models.JobDescription.visibility_status == "published").limit(1)
    )
    assert client.get("/api/v1/auth/me", headers=bearer(user)).json()["is_demo"] is False
    assert client.put(f"/api/v1/jobs/{job}/save", headers=bearer(user)).status_code < 300
    _, raw = refresh.start_session(seeded, user.id, "x")
    family = seeded.scalar(select(RefreshTokenFamily).where(RefreshTokenFamily.user_id == user.id))
    assert family.absolute_expires_at - family.created_at == timedelta(days=settings.REFRESH_FAMILY_MAX_DAYS)


def test_nothing_is_audited_as_a_demo_change(client, seeded, open_demo):  # noqa: F811
    before = count(seeded, AuditEvent)
    headers = enter(client, "company_admin")
    organization = seeded.scalar(select(Organization.id).limit(1))
    client.post(f"/api/v1/organizations/{organization}/invitations", headers=headers, json={"email": "x@example.org"})
    assert count(seeded, AuditEvent) == before
