"""Staged account deletion (Feature H): password and phrase required,
sessions revoked, organisations stop seeing the candidate at once and
see them again after a cancel, admins refused, purge locked and, where
enabled (tests only), erasing personal data while keeping audit."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings, settings
from app.models import (
    AccountDeletionRequest,
    Candidate,
    CandidateOrganizationAccess,
    CVDocument,
    OrganizationMembership,
    RefreshTokenFamily,
    User,
    UserRole,
)
from app.models.audit_event import AuditEvent
from app.models.candidate_access_audit_event import CandidateAccessAuditEvent
from app.services import account_deletion
from app.services.auth.password import hash_password
from app.services.auth.refresh import start_session

from test_consent_and_insights import ask, world  # noqa: F401  (fixture)
from test_consent_history import decide, view_profile

DELETION = "/api/v1/account/deletion"
PASSWORD = "Synthetic-pass-123"
PHRASE = "DELETE MY ACCOUNT"


def user_by_email(db, email):
    return db.scalar(select(User).where(User.email == email))


@pytest.fixture
def cal(world):
    db = world["test_db"]
    user = user_by_email(db, "cal@example.com")
    user.hashed_password = hash_password(PASSWORD)
    db.commit()
    return user


def request_deletion(client, world, who="cal", password=PASSWORD, confirmation=PHRASE):
    return client.post(DELETION, headers=world[who], json={"password": password, "confirmation": confirmation})


def granted(client, world):
    assert ask(client, world, "rex", "cal@example.com").status_code == 202
    decide(client, world, "granted")


def test_status_before_any_request(client, world, cal):
    r = client.get(DELETION, headers=world["cal"])
    assert r.status_code == 200
    assert r.json() == {
        "status": "none",
        "requested_at": None,
        "scheduled_for": None,
        "grace_days": settings.ACCOUNT_DELETION_GRACE_DAYS,
        "can_request": True,
        "blocked_reason": None,
    }


def test_requires_password_and_exact_phrase(client, world, cal):
    wrong = request_deletion(client, world, password="not-the-password")
    assert wrong.status_code == 400 and wrong.json()["detail"] == "Your password is not correct."
    phrase = request_deletion(client, world, confirmation="delete my account")
    assert phrase.status_code == 400
    extra = client.post(
        DELETION, headers=world["cal"], json={"password": PASSWORD, "confirmation": PHRASE, "now": True}
    )
    assert extra.status_code == 422
    assert world["test_db"].scalar(select(func.count()).select_from(AccountDeletionRequest)) == 0


def test_request_schedules_revokes_sessions_and_audits(client, world, cal):
    db = world["test_db"]
    start_session(db, cal.id, cal.hashed_password)
    db.commit()
    before = datetime.now(timezone.utc)
    r = request_deletion(client, world)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "scheduled" and body["can_request"] is False
    scheduled = datetime.fromisoformat(body["scheduled_for"].replace("Z", "+00:00"))
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=timezone.utc)
    assert scheduled - before >= timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS) - timedelta(minutes=1)
    db.expire_all()
    assert (
        db.scalar(select(func.count()).select_from(RefreshTokenFamily).where(RefreshTokenFamily.revoked_at.is_(None)))
        == 0
    )
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "user.deletion_requested"))
    assert event.subject_user_id == cal.id and event.details["sessions_revoked"] == 1
    # Nothing is erased: the account is still active (so it can cancel).
    assert db.get(User, cal.id).is_active is True
    assert db.scalar(select(func.count()).select_from(Candidate).where(Candidate.user_id == cal.id)) == 1
    again = request_deletion(client, world)
    assert again.status_code == 409


def test_organisations_stop_seeing_the_candidate_and_sharing_resumes_on_cancel(client, world, cal):
    granted(client, world)
    assert view_profile(client, world).status_code == 200
    assert request_deletion(client, world).status_code == 200

    assert view_profile(client, world).status_code == 404
    cvs = client.get(
        f"/api/v1/candidate-access/candidates/{world['cal_id']}/cvs",
        headers=world["rex"],
        params={"organization_id": world["a"]},
    )
    assert cvs.status_code == 404
    [row] = client.get(
        "/api/v1/candidate-access/requests", headers=world["rex"], params={"organization_id": world["a"]}
    ).json()
    assert row["access_status"] == "paused"
    assert row["candidate_id"] is None and row["candidate_name"] is None and row["candidate_headline"] is None
    history = client.get(
        "/api/v1/candidate-access/history", headers=world["ada"], params={"organization_id": world["a"]}
    ).json()
    assert "Cal" not in str(history)
    insights = client.get(
        f"/api/v1/organizations/{world['a']}/insights", headers=world["ada"], params={"organization_id": world["a"]}
    )
    assert insights.status_code == 200, insights.text
    assert "Cal Candidate" not in insights.text
    # Stored consent is unchanged...
    db = world["test_db"]
    assert db.scalar(select(CandidateOrganizationAccess.access_status)) == "granted"

    # ...so cancelling restores sharing exactly as it was.
    cancel = client.delete(DELETION, headers=world["cal"])
    assert cancel.status_code == 200 and cancel.json()["status"] == "none"
    assert view_profile(client, world).status_code == 200
    assert (
        db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "user.deletion_cancelled"))
        == 1
    )
    assert client.delete(DELETION, headers=world["cal"]).status_code == 404


def test_a_paused_candidate_cannot_be_reached_by_new_requests(client, world, cal):
    assert request_deletion(client, world).status_code == 200
    assert ask(client, world, "bob", "cal@example.com", org="b").status_code == 202  # same answer as for anyone
    by_id = client.post(
        "/api/v1/candidate-access/requests",
        headers=world["bob"],
        params={"organization_id": world["b"]},
        json={"candidate_id": world["cal_id"]},
    )
    assert by_id.status_code == 202
    assert world["test_db"].scalar(select(func.count()).select_from(CandidateOrganizationAccess)) == 0


def test_other_candidates_are_unaffected(client, world, cal):
    assert request_deletion(client, world).status_code == 200
    assert ask(client, world, "rex", "dee@example.com").status_code == 202
    decide(client, world, "granted", who="dee")
    [row] = client.get(
        "/api/v1/candidate-access/requests", headers=world["rex"], params={"organization_id": world["a"]}
    ).json()
    assert row["candidate_name"] == "Dee Candidate" and row["access_status"] == "granted"


def test_platform_admins_and_sole_company_admins_are_refused(client, world):
    db = world["test_db"]
    bob = user_by_email(db, "bob@beta.example.com")
    bob.hashed_password = hash_password(PASSWORD)
    db.commit()
    status = client.get(DELETION, headers=world["bob"]).json()
    assert status["can_request"] is False and status["blocked_reason"] == "sole_company_admin"
    assert request_deletion(client, world, who="bob").status_code == 409

    db.add(UserRole(user_id=bob.id, role="platform_admin"))
    db.commit()
    assert client.get(DELETION, headers=world["bob"]).json()["blocked_reason"] == "platform_admin"
    assert request_deletion(client, world, who="bob").status_code == 409
    assert db.scalar(select(func.count()).select_from(AccountDeletionRequest)) == 0


def test_a_company_admin_with_a_co_admin_and_a_recruiter_may_request(client, world):
    db = world["test_db"]
    rex = user_by_email(db, "rex@acme.example.com")
    rex.hashed_password = hash_password(PASSWORD)
    db.commit()
    assert client.get(DELETION, headers=world["rex"]).json()["can_request"] is True
    assert request_deletion(client, world, who="rex").status_code == 200


def test_unauthenticated_requests_are_refused(client):
    assert client.get(DELETION).status_code == 401
    assert client.post(DELETION, json={"password": "x", "confirmation": PHRASE}).status_code == 401
    assert client.delete(DELETION).status_code == 401


# --- purge -----------------------------------------------------------------


def test_purge_is_locked_outside_test_and_by_default():
    with pytest.raises(ValidationError):
        Settings(APP_ENV="production", ACCOUNT_PURGE_ENABLED=True)
    assert settings.ACCOUNT_PURGE_ENABLED is False


def test_purge_execute_refused_while_locked(client, world, cal):
    assert request_deletion(client, world).status_code == 200
    db = world["test_db"]
    with pytest.raises(account_deletion.PurgeLocked):
        account_deletion.purge(db, execute=True, now=datetime.now(timezone.utc) + timedelta(days=400))
    dry = account_deletion.purge(db, execute=False, now=datetime.now(timezone.utc) + timedelta(days=400))
    assert dry.due == 1 and dry.completed == []
    assert db.scalar(select(AccountDeletionRequest.status)) == "scheduled"


def test_nothing_is_due_before_the_grace_period_ends(client, world, cal, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    assert request_deletion(client, world).status_code == 200
    report = account_deletion.purge(world["test_db"], execute=True)
    assert report.due == 0 and report.completed == []


@pytest.fixture
def stored_cv(world, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = Path("storage/cvs")
    folder.mkdir(parents=True)
    (folder / "cal.pdf").write_bytes(b"%PDF-1.4 synthetic")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"keep me")
    db = world["test_db"]
    for name, path in (("cal.pdf", str(folder / "cal.pdf")), ("odd.pdf", str(outside))):
        db.add(
            CVDocument(
                candidate_id=world["cal_id"],
                original_filename=name,
                stored_filename=name,
                file_path=path,
                file_type="pdf",
                file_size=10,
                extracted_text="Cal Candidate, synthetic.",
                processing_status="processed",
            )
        )
    db.commit()
    return folder / "cal.pdf", outside


def test_purge_erases_personal_data_and_keeps_audit(client, world, cal, stored_cv, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    cv_file, outside = stored_cv
    granted(client, world)
    assert request_deletion(client, world).status_code == 200
    db = world["test_db"]
    report = account_deletion.purge(db, execute=True, now=datetime.now(timezone.utc) + timedelta(days=31))
    assert report.due == 1 and len(report.completed) == 1
    db.expire_all()

    user = db.get(User, cal.id)
    assert user.is_active is False and user.full_name is None and "cal" not in user.email
    assert db.scalar(select(func.count()).select_from(Candidate).where(Candidate.full_name == "Cal Candidate")) == 0
    # (The database cascades from the candidate - CVs, consent rows,
    # applications - are proven on PostgreSQL in
    # test_account_deletion_postgres.py; SQLite here has no FK actions.)
    assert db.scalar(select(func.count()).select_from(UserRole).where(UserRole.user_id == cal.id)) == 0
    assert not cv_file.exists()
    assert outside.exists()  # never deleted outside the CV store
    # The consent audit trail stays, with ids only.
    events = db.scalars(select(CandidateAccessAuditEvent)).all()
    assert {e.event_type for e in events} >= {"requested", "granted"}
    assert all(e.candidate_id_snapshot == world["cal_id"] for e in events)
    request = db.scalar(select(AccountDeletionRequest))
    assert request.status == "completed" and request.purge_summary == {
        "candidates": 1,
        "cv_documents": 2,
        "files_removed": 1,
    }
    done = db.scalar(select(AuditEvent).where(AuditEvent.action == "user.deletion_completed"))
    assert "Cal" not in str(done.details) and "cal@" not in str(done.details)
    # The old password no longer signs in.
    login = client.post("/api/v1/auth/login", json={"email": "cal@example.com", "password": PASSWORD})
    assert login.status_code in (400, 401)
    # Idempotent: a second run finds nothing due.
    again = account_deletion.purge(db, execute=True, now=datetime.now(timezone.utc) + timedelta(days=31))
    assert again.due == 0


def test_purge_skips_a_cancelled_request_and_an_account_that_became_sole_admin(client, world, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    db = world["test_db"]
    rex = user_by_email(db, "rex@acme.example.com")
    rex.hashed_password = hash_password(PASSWORD)
    db.commit()
    assert request_deletion(client, world, who="rex").status_code == 200
    # Since the request, Rex became Acme's only admin.
    for m in db.scalars(select(OrganizationMembership).where(OrganizationMembership.organization_id == world["a"])):
        m.role = "company_admin" if m.user_id == rex.id else "recruiter"
    db.commit()
    report = account_deletion.purge(db, execute=True, now=datetime.now(timezone.utc) + timedelta(days=31))
    assert report.completed == [] and list(report.skipped.values()) == ["sole_company_admin"]
    assert db.get(User, rex.id).is_active is True


def test_the_script_is_a_dry_run_by_default_and_refuses_execute(monkeypatch, capsys):
    from scripts import purge_deleted_accounts

    monkeypatch.setattr(
        purge_deleted_accounts.account_deletion, "purge", lambda db, execute: account_deletion.PurgeReport(due=2)
    )
    monkeypatch.setattr(purge_deleted_accounts, "SessionLocal", lambda: _NullSession())
    monkeypatch.setattr(purge_deleted_accounts.retention, "apply", lambda db, execute: {})
    assert purge_deleted_accounts.main([]) == 0
    assert "Dry run: 2" in capsys.readouterr().out
    assert purge_deleted_accounts.main(["--execute"]) == 2
    assert "locked" in capsys.readouterr().err


class _NullSession:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
