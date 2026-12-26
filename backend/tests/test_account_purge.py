"""The unattended purge: what it erases, what it finishes later, and
erasing again after an older database was restored."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models import AccountDeletionRequest, OrganizationInvitation, User
from app.models.legal_hold import LegalHold
from app.models.registration_invitation import RegistrationInvitation
from app.models.second_factor import SecondFactorRecoveryCode, UserSecondFactor
from app.services import account_deletion, erasure_ledger
from app.services.auth.password import hash_password
from scripts import purge_deleted_accounts

from test_account_deletion import (  # noqa: F401  (fixtures)
    PASSWORD,
    cal,
    request_deletion,
    stored_cv,
    user_by_email,
)
from test_consent_and_insights import world  # noqa: F401  (fixture)

LATER = timedelta(days=31)


def now():
    return datetime.now(timezone.utc)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)


@pytest.fixture
def due(client, world, cal, enabled):  # noqa: F811
    """Cal's deletion, due now."""
    assert request_deletion(client, world).status_code == 200
    db = world["test_db"]
    request = db.scalar(select(AccountDeletionRequest))
    request.scheduled_for = now() - timedelta(minutes=1)
    db.commit()
    return request


def run_pass(world):  # noqa: F811
    result = account_deletion.run_purge_pass(session_factory=sessionmaker(bind=world["test_db"].get_bind()))
    world["test_db"].expire_all()
    return result


def test_a_pass_erases_what_is_due_and_records_it(client, world, cal, due, stored_cv):  # noqa: F811
    created = cal.created_at.replace(tzinfo=timezone.utc)
    cal_id = cal.id
    assert run_pass(world) == account_deletion.PurgePass(completed=1, errors=0)
    assert not stored_cv[0].exists()
    assert world["test_db"].get(User, cal_id).is_active is False
    assert erasure_ledger.entries() == [(cal_id, created)]
    # The ledger names nobody.
    line = json.loads(erasure_ledger.LEDGER.read_text())
    assert set(line) == {"user_id", "account_created_at", "erased_at"}
    assert run_pass(world) == account_deletion.PurgePass()
    assert len(erasure_ledger.entries()) == 1


def test_a_pass_that_was_told_to_stop_does_nothing(world, due):  # noqa: F811
    import threading

    stop = threading.Event()
    stop.set()
    factory = sessionmaker(bind=world["test_db"].get_bind())
    assert account_deletion.run_purge_pass(stop_event=stop, session_factory=factory).completed == 0
    world["test_db"].expire_all()
    assert due.status == "scheduled"


def test_a_legal_hold_keeps_the_account(world, cal, due):  # noqa: F811
    db = world["test_db"]
    db.add(LegalHold(user_id=cal.id, user_id_snapshot=cal.id, reason="Synthetic case", placed_at=now()))
    db.commit()
    assert run_pass(world).completed == 0
    assert db.get(User, cal.id).is_active is True and erasure_ledger.entries() == []


def test_a_file_that_cannot_be_removed_is_tried_again(world, cal, due, stored_cv, monkeypatch):  # noqa: F811
    real = Path.unlink

    def busy(self, *args, **kwargs):
        if self.name == "cal.pdf":
            raise PermissionError("in use")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", busy)
    assert run_pass(world).completed == 1
    assert stored_cv[0].exists() and due.purge_summary["unfinished"]["files"]
    assert run_pass(world).errors == 1  # still reported, every pass
    monkeypatch.setattr(Path, "unlink", real)
    assert run_pass(world) == account_deletion.PurgePass()
    assert not stored_cv[0].exists()
    assert due.purge_summary == {"candidates": 1, "cv_documents": 2, "files_removed": 1}
    assert len(erasure_ledger.entries()) == 1


def test_a_ledger_that_cannot_be_written_is_tried_again(world, cal, due, monkeypatch):  # noqa: F811
    real = erasure_ledger.add
    monkeypatch.setattr(erasure_ledger, "add", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert run_pass(world).completed == 1
    assert "unfinished" in due.purge_summary and erasure_ledger.entries() == []
    monkeypatch.setattr(erasure_ledger, "add", real)
    assert run_pass(world).errors == 0
    assert "unfinished" not in due.purge_summary and len(erasure_ledger.entries()) == 1


def test_one_failure_does_not_stop_the_others(client, world, cal, due, monkeypatch, log_capture):  # noqa: F811
    db = world["test_db"]
    rex = user_by_email(db, "rex@acme.example.com")
    rex.hashed_password = hash_password(PASSWORD)
    db.commit()
    assert request_deletion(client, world, who="rex").status_code == 200
    for request in db.scalars(select(AccountDeletionRequest)):
        request.scheduled_for = now() - timedelta(minutes=1)
    db.commit()
    real, cal_id = account_deletion._purge_one, cal.id

    def fails_for_cal(session, request, at):
        if request.user_id == cal_id:
            raise RuntimeError("cal@example.com broke it")
        return real(session, request, at)

    monkeypatch.setattr(account_deletion, "_purge_one", fails_for_cal)
    assert run_pass(world) == account_deletion.PurgePass(completed=1, errors=1)
    assert db.get(User, cal_id).email == "cal@example.com"
    assert "RuntimeError" in log_capture.text and "cal@example.com" not in log_capture.text


def test_second_factor_and_invitation_addresses_go_too(world, cal, due):  # noqa: F811
    db = world["test_db"]
    db.add_all(
        [
            UserSecondFactor(user_id=cal.id, salt="s", created_at=now()),
            SecondFactorRecoveryCode(user_id=cal.id, code_hash="h" * 64),
            RegistrationInvitation(
                email=cal.email, kind="candidate", token_hash="t" * 64, created_at=now(), expires_at=now()
            ),
            OrganizationInvitation(
                organization_id=world["a"], email=cal.email, role="recruiter", token_hash="u" * 64, expires_at=now()
            ),
        ]
    )
    db.commit()
    assert run_pass(world).completed == 1
    assert db.scalars(select(UserSecondFactor)).all() == db.scalars(select(SecondFactorRecoveryCode)).all() == []
    for model in (RegistrationInvitation, OrganizationInvitation):
        addresses = db.scalars(select(model.email)).all()
        assert addresses and all(a.startswith("deleted-user-") for a in addresses)


# --- after a restore -------------------------------------------------------


def restored(world, cal, ledger_created_at):  # noqa: F811
    """As if a backup from before the erasure had been restored."""
    erasure_ledger.add(cal.id, ledger_created_at, now())


def test_a_restored_account_is_erased_again(world, cal, enabled, stored_cv):  # noqa: F811
    db = world["test_db"]
    restored(world, cal, cal.created_at)
    dry = account_deletion.reapply(db, execute=False)
    assert (dry.due, dry.completed) == (1, []) and cal.email == "cal@example.com"
    assert len(account_deletion.reapply(db, execute=True).completed) == 1
    db.expire_all()
    assert db.get(User, cal.id).email.startswith("deleted-user-") and not stored_cv[0].exists()
    assert account_deletion.reapply(db, execute=True).due == 0  # repeatable


def test_a_new_account_that_received_the_same_id_is_left_alone(world, cal, enabled):  # noqa: F811
    restored(world, cal, cal.created_at - timedelta(days=90))
    assert account_deletion.reapply(world["test_db"], execute=True).due == 0
    assert user_by_email(world["test_db"], "cal@example.com").is_active is True


def test_reapply_is_locked_like_the_purge(world, cal):  # noqa: F811
    restored(world, cal, cal.created_at)
    with pytest.raises(account_deletion.PurgeLocked):
        account_deletion.reapply(world["test_db"], execute=True)


def test_a_damaged_ledger_stops_instead_of_skipping(world, cal, enabled):  # noqa: F811
    restored(world, cal, cal.created_at)
    with erasure_ledger.LEDGER.open("a", encoding="utf-8") as file:
        file.write("not json\n")
    with pytest.raises(ValueError, match="Line 2"):
        account_deletion.reapply(world["test_db"], execute=True)


def test_the_script_reapplies(world, cal, enabled, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(purge_deleted_accounts, "SessionLocal", sessionmaker(bind=world["test_db"].get_bind()))
    restored(world, cal, cal.created_at)
    assert purge_deleted_accounts.main(["--reapply"]) == 0
    assert "1 erased account(s) are back" in capsys.readouterr().out
    assert purge_deleted_accounts.main(["--reapply", "--execute"]) == 0
    world["test_db"].expire_all()
    assert user_by_email(world["test_db"], "cal@example.com") is None
