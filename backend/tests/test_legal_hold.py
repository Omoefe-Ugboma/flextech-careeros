"""Legal holds: a platform administrator pauses erasure of an account.

The purge (enabled here only because APP_ENV=test) skips a held account
whose deletion is due, and proceeds once the hold is released. Placing
and releasing are audited; only platform administrators can do either;
the user is not told. Synthetic data only."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import AccountDeletionRequest, User, UserRole
from app.models.audit_event import AuditEvent
from app.models.legal_hold import LegalHold
from app.services import account_deletion, legal_hold
from app.services.auth.token import create_access_token

from test_account_deletion import PASSWORD, cal, request_deletion  # noqa: F401  (fixture)
from test_consent_and_insights import world  # noqa: F401  (fixture)

LATER = timedelta(days=31)


@pytest.fixture
def ops(world):
    db = world["test_db"]
    user = User(email="ops@platform.example.com", hashed_password="x", is_active=True, is_verified=True)
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role="platform_admin"))
    db.commit()
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


def hold_url(user_id):
    return f"/api/v1/admin/users/{user_id}/legal-hold"


def place(client, headers, user_id, reason="Synthetic litigation notice 42"):
    return client.post(hold_url(user_id), headers=headers, json={"confirm": True, "reason": reason})


def release(client, headers, user_id, reason="Synthetic matter closed"):
    return client.post(hold_url(user_id) + "/release", headers=headers, json={"confirm": True, "reason": reason})


def test_place_view_and_release_are_audited(client, world, cal, ops):
    admin, headers = ops
    assert client.get(hold_url(cal.id), headers=headers).json() == {"hold": None}

    placed = place(client, headers, cal.id)
    assert placed.status_code == 200
    hold = placed.json()["hold"]
    assert hold["reason"] == "Synthetic litigation notice 42" and hold["placed_by_user_id"] == admin.id
    assert client.get(hold_url(cal.id), headers=headers).json()["hold"]["id"] == hold["id"]

    released = release(client, headers, cal.id)
    assert released.status_code == 200 and released.json() == {"hold": None}

    db = world["test_db"]
    trail = db.scalars(select(AuditEvent).where(AuditEvent.action.like("user.legal_hold_%")).order_by(AuditEvent.id))
    assert [(e.action, e.actor_user_id, e.subject_user_id, e.details["reason"]) for e in trail] == [
        ("user.legal_hold_placed", admin.id, cal.id, "Synthetic litigation notice 42"),
        ("user.legal_hold_released", admin.id, cal.id, "Synthetic matter closed"),
    ]
    # The released hold is kept as a record.
    record = db.scalar(select(LegalHold))
    assert record.released_at is not None and record.release_reason == "Synthetic matter closed"


def test_confirmation_reason_and_conflicts(client, world, cal, ops):
    admin, headers = ops
    assert client.post(hold_url(cal.id), headers=headers, json={"confirm": True}).status_code == 422
    assert client.post(hold_url(cal.id), headers=headers, json={"reason": "x"}).status_code == 422
    assert place(client, headers, cal.id).status_code == 200
    assert place(client, headers, cal.id).status_code == 409  # one active hold
    assert place(client, headers, admin.id).status_code == 409  # not on yourself
    assert place(client, headers, 999_999).status_code == 404
    assert client.get(hold_url(999_999), headers=headers).status_code == 404
    assert release(client, headers, cal.id).status_code == 200
    assert release(client, headers, cal.id).status_code == 409  # nothing to release


def test_only_platform_admins_can_see_or_change_holds(client, world, cal):
    for who in ("cal", "rex"):
        assert client.get(hold_url(cal.id), headers=world[who]).status_code == 403
        assert place(client, world[who], cal.id).status_code == 403
        assert release(client, world[who], cal.id).status_code == 403
    assert client.get(hold_url(cal.id)).status_code == 401


def test_purge_skips_a_held_account_and_proceeds_after_release(client, world, cal, ops, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    _, headers = ops
    db = world["test_db"]
    assert request_deletion(client, world).status_code == 200
    assert place(client, headers, cal.id).status_code == 200
    later = datetime.now(timezone.utc) + LATER

    dry = account_deletion.purge(db, execute=False, now=later)
    assert (dry.due, dry.held) == (1, 1)

    report = account_deletion.purge(db, execute=True, now=later)
    assert report.completed == [] and list(report.skipped.values()) == ["legal_hold"]
    db.expire_all()
    user = db.get(User, cal.id)
    assert user.is_active is True and user.email == "cal@example.com"
    assert db.scalar(select(AccountDeletionRequest)).status == "scheduled"

    assert release(client, headers, cal.id).status_code == 200
    report = account_deletion.purge(db, execute=True, now=later)
    assert len(report.completed) == 1
    db.expire_all()
    assert "cal" not in db.get(User, cal.id).email


def test_the_user_is_not_told_and_can_still_cancel(client, world, cal, ops):
    _, headers = ops
    assert request_deletion(client, world).status_code == 200
    assert place(client, headers, cal.id).status_code == 200
    login = client.post("/api/v1/auth/login", json={"email": "cal@example.com", "password": PASSWORD})
    assert login.status_code == 200
    mine = {"Authorization": f"Bearer {login.json()['access_token']}"}
    status_body = client.get("/api/v1/account/deletion", headers=mine).json()
    assert "hold" not in json.dumps(status_body).lower()
    assert client.delete("/api/v1/account/deletion", headers=mine).status_code == 200


def test_a_hold_placed_before_any_deletion_request_still_applies(client, world, cal, ops, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    _, headers = ops
    assert place(client, headers, cal.id).status_code == 200
    assert request_deletion(client, world).status_code == 200
    report = account_deletion.purge(world["test_db"], execute=True, now=datetime.now(timezone.utc) + LATER)
    assert list(report.skipped.values()) == ["legal_hold"]


def test_service_is_held_helper(world, cal, ops):
    admin, _ = ops
    db = world["test_db"]
    assert legal_hold.is_held(db, cal.id) is False
    legal_hold.place_hold(db, cal.id, admin, "Synthetic")
    db.commit()
    assert legal_hold.is_held(db, cal.id) is True


def test_script_json_line_reports_counts_only(monkeypatch, capsys):
    from scripts import purge_deleted_accounts

    from test_account_deletion import _NullSession

    monkeypatch.setattr(
        purge_deleted_accounts.account_deletion,
        "purge",
        lambda db, execute: account_deletion.PurgeReport(due=3, held=1),
    )
    monkeypatch.setattr(purge_deleted_accounts, "SessionLocal", lambda: _NullSession())
    monkeypatch.setattr(purge_deleted_accounts.retention, "apply", lambda db, execute: {})
    assert purge_deleted_accounts.main(["--json"]) == 0
    line = json.loads(capsys.readouterr().out.strip())
    assert {k: line[k] for k in ("event", "mode", "due", "held", "completed", "skipped")} == {
        "event": "account_purge",
        "mode": "dry_run",
        "due": 3,
        "held": 1,
        "completed": [],
        "skipped": {},
    }
    assert purge_deleted_accounts.main(["--json", "--execute"]) == 2
    out = capsys.readouterr().out
    assert json.loads(out.strip())["outcome"] == "refused_locked"

    assert purge_deleted_accounts.main([]) == 0
    assert "1 of them under a legal hold" in capsys.readouterr().out
