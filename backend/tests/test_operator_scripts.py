"""Operator scripts that change or check a running system: they refuse
without --confirm, validate, change exactly what they say, and print no
secret. Each runs on the in-memory test database."""

import sys

import pytest
from sqlalchemy.orm import sessionmaker

from app.models.email_verification_token import EmailVerificationToken
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.auth.email_verification import create_verification_token
from app.services.email import EmailDeliveryError
from app.services.processing.recovery import RecoveryResult
from scripts import check_openai_config, recover_processing, transfer_company_admin, update_company_admin_email


@pytest.fixture
def world(test_db, monkeypatch):
    factory = sessionmaker(bind=test_db.get_bind(), autoflush=False)
    sent = []
    for module in (transfer_company_admin, update_company_admin_email):
        monkeypatch.setattr(module, "SessionLocal", factory)
        monkeypatch.setattr(module, "send_verification_email", lambda **kw: sent.append(kw))
    old = User(email="old@example.com", hashed_password="x", is_active=True, is_verified=True)
    new = User(email="new@example.com", hashed_password="x", is_active=True, is_verified=False)
    organization = Organization(
        name="Synthetic Scripts Ltd", company_email="hiring@scripts.example.com", is_active=True, is_verified=False
    )
    test_db.add_all([old, new, organization])
    test_db.flush()
    membership = OrganizationMembership(
        user_id=old.id, organization_id=organization.id, role="company_admin", membership_status="pending"
    )
    test_db.add(membership)
    test_db.commit()
    return {"old": old, "new": new, "organization": organization, "membership": membership, "sent": sent}


def transfer(world, **ids):
    values = {
        "organization_id": world["organization"].id,
        "old_user_id": world["old"].id,
        "new_user_id": world["new"].id,
    }
    return transfer_company_admin.transfer_company_admin(**{**values, **ids})


def test_transfer_moves_the_pending_membership_and_verifies_the_new_admin(world, test_db, capsys):
    assert transfer(world) is True
    test_db.expire_all()
    assert world["membership"].user_id == world["new"].id
    assert world["membership"].membership_status == "pending"  # still needs platform approval
    [message] = world["sent"]
    assert message["recipient"] == "new@example.com"
    assert message["verification_token"] not in capsys.readouterr().out


@pytest.mark.parametrize(
    "problem",
    ["same user", "unknown organisation", "unknown user", "already approved", "inactive", "wrong admin", "is a member"],
)
def test_transfer_refuses_and_changes_nothing(world, test_db, problem):
    ids = {}
    if problem == "same user":
        ids = {"new_user_id": world["old"].id}
    elif problem == "unknown organisation":
        ids = {"organization_id": 9999}
    elif problem == "unknown user":
        ids = {"new_user_id": 9999}
    elif problem == "already approved":
        world["organization"].is_verified = True
    elif problem == "inactive":
        world["new"].is_active = False
    elif problem == "wrong admin":
        world["membership"].role = "recruiter"
    else:
        test_db.add(
            OrganizationMembership(
                user_id=world["new"].id,
                organization_id=world["organization"].id,
                role="recruiter",
                membership_status="pending",
            )
        )
    test_db.commit()
    assert transfer(world, **ids) is False
    test_db.expire_all()
    assert world["membership"].user_id == world["old"].id
    assert world["sent"] == []


def test_transfer_reports_a_failed_email_but_keeps_the_change(world, test_db, monkeypatch, capsys):
    def fail(**kwargs):
        raise EmailDeliveryError("down")

    monkeypatch.setattr(transfer_company_admin, "send_verification_email", fail)
    assert transfer(world) is True
    assert "email delivery failed" in capsys.readouterr().out
    test_db.expire_all()
    assert world["membership"].user_id == world["new"].id


def change_email(world, email="Changed@Example.com", **ids):
    values = {"user_id": world["old"].id, "organization_id": world["organization"].id, "new_email": email}
    return update_company_admin_email.update_company_admin_email(**{**values, **ids})


def test_email_change_requires_new_verification_and_cancels_old_links(world, test_db):
    create_verification_token(test_db, world["old"].id)
    test_db.commit()
    assert change_email(world) is True
    test_db.expire_all()
    assert world["old"].email == "changed@example.com"
    assert world["old"].is_verified is False
    tokens = test_db.query(EmailVerificationToken).filter_by(user_id=world["old"].id).all()
    assert sorted(token.used_at is None for token in tokens) == [False, True]
    assert [m["recipient"] for m in world["sent"]] == ["changed@example.com"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"email": "not-an-address"},
        {"email": "NEW@example.com"},  # belongs to someone else
        {"email": "old@example.com"},  # unchanged
        {"user_id": 9999},
        {"organization_id": 9999},
    ],
)
def test_email_change_refuses_and_changes_nothing(world, test_db, arguments):
    assert change_email(world, **arguments) is False
    test_db.expire_all()
    assert (world["old"].email, world["old"].is_verified) == ("old@example.com", True)
    assert world["sent"] == []


@pytest.mark.parametrize(
    "module, arguments",
    [
        (transfer_company_admin, ["--organization-id", "1", "--old-user-id", "1", "--new-user-id", "2"]),
        (update_company_admin_email, ["--user-id", "1", "--organization-id", "1", "--new-email", "a@example.com"]),
    ],
)
def test_nothing_runs_without_confirm(monkeypatch, module, arguments):
    monkeypatch.setattr(module, "SessionLocal", lambda: pytest.fail("opened the database"))
    monkeypatch.setattr(sys, "argv", ["script", *arguments])
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert stopped.value.code == 2


@pytest.mark.parametrize(
    "result, code",
    [
        (RecoveryResult(scanned=2, recovered=2), 0),
        (RecoveryResult(scanned=2, recovered=1, errors=1), 1),
        (RecoveryResult(cancelled=True), 1),
    ],
)
def test_recover_processing_exit_code(monkeypatch, capsys, result, code):
    monkeypatch.setattr(recover_processing, "configure_logging", lambda *args: None)
    monkeypatch.setattr(recover_processing, "run_recovery_pass", lambda stop_event: result)
    assert recover_processing.main() == code
    assert f"scanned={result.scanned}" in capsys.readouterr().out


def test_recover_processing_hides_error_details(monkeypatch, capsys):
    def broken(stop_event):
        raise RuntimeError("postgresql://user:password@host")

    monkeypatch.setattr(recover_processing, "configure_logging", lambda *args: None)
    monkeypatch.setattr(recover_processing, "run_recovery_pass", broken)
    assert recover_processing.main() == 1
    output = capsys.readouterr().out
    assert "RuntimeError" in output and "password" not in output


def test_config_check_makes_no_call_and_prints_no_key(monkeypatch, capsys):
    monkeypatch.setattr(check_openai_config.settings, "OPENAI_API_KEY", "synthetic-key-value")
    monkeypatch.setattr(check_openai_config, "live_check", lambda: pytest.fail("made a live call"))
    assert check_openai_config.main([]) == 0
    output = capsys.readouterr().out
    assert "key set: yes" in output and "synthetic-key-value" not in output


def test_config_check_refuses_a_live_call_without_a_key(monkeypatch):
    monkeypatch.setattr(check_openai_config.settings, "OPENAI_API_KEY", None)
    monkeypatch.setattr(check_openai_config, "live_check", lambda: pytest.fail("made a live call"))
    assert check_openai_config.main(["--live"]) == 1
