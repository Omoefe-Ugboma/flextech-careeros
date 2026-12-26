"""Withdrawals repeated after a restore (services/choice_ledger.py), CVs
under a legal hold, and the other retention periods (services/retention.py).
Synthetic data only."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models import CandidateOrganizationAccess, CVDocument, JobDescription, User
from app.models.email_outbox import EmailOutbox
from app.models.legal_hold import LegalHold
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.registration_invitation import RegistrationInvitation
from app.services import account_deletion, audit, choice_ledger, retention
from scripts import reapply_choices

from test_job_applications import ENDPOINT, create, job_seeker, make_cv  # noqa: F401  (fixtures)

NOW = datetime.now(timezone.utc)


@pytest.fixture
def person(client, test_db, job_seeker):  # noqa: F811
    user, headers, candidate, cv, job = job_seeker
    org = Organization(name="Synthetic Org", company_email="hr@org.example.org", is_active=True, is_verified=True)
    test_db.add(org)
    test_db.flush()
    access = CandidateOrganizationAccess(
        candidate_id=candidate.id,
        organization_id=org.id,
        requested_by_user_id=user.id,
        access_status="granted",
        requested_at=NOW - timedelta(days=9),
        granted_at=NOW - timedelta(days=8),
    )
    test_db.add(access)
    test_db.commit()
    return SimpleNamespace(user=user, headers=headers, candidate=candidate, cv=cv, job=job, access=access, org=org)


def stop_sharing(client, person):
    answer = client.patch(
        f"/api/v1/candidate-access/requests/{person.access.id}/decision",
        headers=person.headers,
        json={"decision": "revoked"},
    )
    assert answer.status_code == 200, answer.text


def test_a_restored_database_gets_the_withdrawals_back(client, test_db, person, monkeypatch, capsys):
    monkeypatch.setattr(reapply_choices, "SessionLocal", sessionmaker(bind=test_db.get_bind()))
    application_id = create(client, person.headers, person.job.id).json()["id"]
    assert client.post(f"{ENDPOINT}/{application_id}/withdraw", headers=person.headers).status_code == 200
    stop_sharing(client, person)
    assert choice_ledger.undone(test_db) == []
    text = choice_ledger.LEDGER.read_text()
    assert person.user.email not in text and person.candidate.full_name not in text

    # The older backup: both are as they were.
    person.access.access_status, person.access.revoked_at = "granted", None
    from app.models import JobApplication

    application = test_db.get(JobApplication, application_id)
    application.status, application.withdrawn_at = "draft", None
    test_db.commit()

    assert reapply_choices.main([]) == 0
    assert "Nothing was changed" in capsys.readouterr().out
    test_db.expire_all()
    assert person.access.access_status == "granted"
    assert reapply_choices.main(["--execute"]) == 0
    test_db.expire_all()
    assert (person.access.access_status, application.status) == ("revoked", "withdrawn")
    assert choice_ledger.undone(test_db) == []


def test_a_deleted_cv_is_deleted_again_with_its_file(client, test_db, person, tmp_path, monkeypatch):
    monkeypatch.setattr(account_deletion, "CV_STORAGE_DIR", tmp_path)
    second = make_cv(test_db, person.candidate, active=False)
    created, row = second.created_at, {c.key: getattr(second, c.key) for c in CVDocument.__table__.columns}
    assert client.delete(f"/api/v1/candidates/me/cvs/{second.id}", headers=person.headers).status_code == 204
    file = tmp_path / "back.pdf"
    file.write_bytes(b"synthetic")
    test_db.add(CVDocument(**{**row, "file_path": str(file), "created_at": created}))
    test_db.commit()
    done, left = choice_ledger.reapply(test_db)
    assert (done, left) == ([("cv_deleted", row["id"])], {})
    assert test_db.get(CVDocument, row["id"]) is None and not file.exists()


def test_a_later_decision_or_a_new_record_is_left_alone(client, test_db, person):
    stop_sharing(client, person)
    person.access.access_status, person.access.granted_at = "granted", datetime.now(timezone.utc) + timedelta(minutes=1)
    test_db.commit()
    assert choice_ledger.undone(test_db) == []  # shared again afterwards
    person.access.granted_at = NOW - timedelta(days=8)
    person.access.requested_at = NOW - timedelta(days=2)
    test_db.commit()
    assert choice_ledger.undone(test_db) == []  # another record with the same number


def test_a_damaged_line_stops_and_a_full_disk_does_not_block_a_withdrawal(client, person, test_db, monkeypatch):
    choice_ledger.LEDGER.parent.mkdir(parents=True, exist_ok=True)
    choice_ledger.LEDGER.write_text("not json\n")
    with pytest.raises(ValueError, match="Line 1"):
        choice_ledger.undone(test_db)

    def full(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(choice_ledger.os, "fsync", full)
    stop_sharing(client, person)
    test_db.expire_all()
    assert person.access.access_status == "revoked"


def test_a_cv_cannot_be_deleted_during_a_legal_hold(client, test_db, person):
    second = make_cv(test_db, person.candidate, active=False)
    hold = LegalHold(user_id=person.user.id, user_id_snapshot=person.user.id, reason="synthetic", placed_at=NOW,
                     placed_by_user_id=person.user.id)  # fmt: skip
    test_db.add(hold)
    test_db.commit()
    address = f"/api/v1/candidates/me/cvs/{second.id}"
    refused = client.delete(address, headers=person.headers)
    assert refused.status_code == 409 and "hold" not in refused.json()["detail"]
    hold.released_at = NOW
    test_db.commit()
    assert client.delete(address, headers=person.headers).status_code == 204


def test_only_records_past_their_period_are_removed(test_db, person, monkeypatch):
    org, user = person.org.id, person.user.id
    old = NOW - timedelta(days=800)

    def job(title, archived_at, visibility="archived"):
        row = JobDescription(organization_id=org, job_title=title, original_description="x", visibility_status=visibility,
                             processing_status="processed")  # fmt: skip
        test_db.add(row)
        test_db.flush()
        audit.record(
            test_db, "job.archived", organization_id=org, details={"job_description_id": row.id}, now=archived_at
        )
        return row

    gone, recent = job("gone", old), job("recent", NOW - timedelta(days=5))
    again = job("published again", old, visibility="published")
    kept = job("has an application", old)
    from app.models import SavedJob

    test_db.add(SavedJob(candidate_id=person.candidate.id, job_description_id=kept.id))
    for name, status, when in (("a", "failed", old), ("b", "failed", NOW), ("c", "pending", old)):
        test_db.add(EmailOutbox(event="x", organization_id=org, user_id=user, idempotency_key=name, status=status,
                                created_at=when, next_attempt_at=when))  # fmt: skip
    for name, expires, accepted in (("old", old, None), ("new", NOW, None), ("joined", old, old)):
        test_db.add(RegistrationInvitation(email=f"{name}@example.org", kind="candidate", token_hash=name * 3,
                                           expires_at=expires, accepted_at=accepted))  # fmt: skip
        test_db.add(OrganizationInvitation(organization_id=org, email=f"{name}@example.org", role="recruiter",
                                           token_hash=name * 3, expires_at=expires, accepted_at=accepted))  # fmt: skip
    test_db.commit()
    names = {j.id: j.job_title for j in (gone, recent, again, kept)}
    expected = {"undelivered_notices": 1, "registration_invitations": 2, "recruiter_invitations": 1, "archived_jobs": 1}
    assert retention.apply(test_db, execute=False) == expected
    with pytest.raises(account_deletion.PurgeLocked):
        retention.apply(test_db, execute=True)
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    assert retention.apply(test_db, execute=True) == expected
    left = set(test_db.scalars(select(JobDescription.id).where(JobDescription.id.in_(names))))
    assert {names[i] for i in left} == {"recent", "published again", "has an application"}
    assert set(test_db.scalars(select(EmailOutbox.idempotency_key))) == {"b", "c"}
    assert set(retention.apply(test_db, execute=False).values()) == {0}
    assert test_db.get(User, user) is not None
