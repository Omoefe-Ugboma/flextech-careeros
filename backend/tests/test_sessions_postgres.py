"""Signed-in devices on PostgreSQL: the migration round trip keeps every
existing session row, the widened CHECK, and "sign out other devices"
racing a password change without deadlock. Synthetic users only; opt-in
through TEST_DATABASE_URL like the other *_postgres tests."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import User
from app.models.refresh_token_family import RefreshTokenFamily
from app.services.auth import refresh as refresh_service
from app.services.auth.password import hash_password
from app.services.auth.password_reset import change_user_password

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine, run_alembic  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

PREVIOUS = "9d3b6f2a8c41"
PASSWORD = "Synthetic-pass-123"


def make_user(factory, email="devices-pg@example.com"):
    with factory() as db:
        user = User(email=email, hashed_password=hash_password(PASSWORD), is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        return user.id


def make_family(conn, user_id, reason=None):
    now = datetime.now(timezone.utc)
    return conn.execute(
        text(
            "INSERT INTO refresh_token_families (user_id, created_at, absolute_expires_at, revoked_at, revoked_reason) "
            "VALUES (:u, :now, :exp, :rev, :reason) RETURNING id"
        ),
        {
            "u": user_id,
            "now": now,
            "exp": now + timedelta(days=30),
            "rev": now if reason else None,
            "reason": reason,
        },
    ).scalar_one()


def columns(engine):
    return {c["name"] for c in inspect(engine).get_columns("refresh_token_families")}


def test_round_trip_keeps_existing_sessions(pg, pg_engine):
    user_id = make_user(pg)
    run_alembic(pg_engine, command.downgrade, PREVIOUS)
    assert {"last_used_at", "device_label"}.isdisjoint(columns(pg_engine))

    old_reasons = (None, "logout", "reuse_rotated", "password_reset", "user_inactive", "migrated")
    with pg_engine.begin() as conn:
        ids = [make_family(conn, user_id, reason) for reason in old_reasons]

    run_alembic(pg_engine, command.upgrade, "head")
    assert {"last_used_at", "device_label"} <= columns(pg_engine)
    with pg_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT revoked_reason, last_used_at, device_label FROM refresh_token_families "
                "WHERE id = ANY(:ids) ORDER BY id"
            ),
            {"ids": ids},
        ).all()
    assert [row.revoked_reason for row in rows] == list(old_reasons)
    assert all(row.last_used_at is None and row.device_label is None for row in rows)


def test_check_accepts_user_revoked_and_still_refuses_unknown_reasons(pg, pg_engine):
    user_id = make_user(pg)
    with pg_engine.begin() as conn:
        make_family(conn, user_id, "user_revoked")
    with pytest.raises(IntegrityError):
        with pg_engine.begin() as conn:
            make_family(conn, user_id, "not_a_reason")


def test_downgrade_refuses_rather_than_rewriting_user_revoked_rows(pg, pg_engine):
    user_id = make_user(pg)
    with pg_engine.begin() as conn:
        family = make_family(conn, user_id, "user_revoked")
    with pytest.raises(IntegrityError):
        run_alembic(pg_engine, command.downgrade, PREVIOUS)
    # The failed downgrade rolled back as a whole: schema and row intact.
    assert {"last_used_at", "device_label"} <= columns(pg_engine)
    with pg_engine.connect() as conn:
        reason = conn.execute(
            text("SELECT revoked_reason FROM refresh_token_families WHERE id = :id"), {"id": family}
        ).scalar_one()
    assert reason == "user_revoked"


def test_sign_out_others_racing_a_password_change_does_not_deadlock(pg):
    user_id = make_user(pg)
    with pg() as db:
        user = db.get(User, user_id)
        sessions = [refresh_service.start_session(db, user_id, user.hashed_password) for _ in range(4)]
    assert len(sessions) == 4
    with pg() as db:
        keep = db.scalars(select(RefreshTokenFamily.id).order_by(RefreshTokenFamily.id)).first()

    errors = []
    barrier = threading.Barrier(2)

    def sign_out_others():
        with pg() as db:
            barrier.wait()
            try:
                refresh_service.revoke_other_sessions(db, user_id, keep)
            except Exception as exc:  # noqa: BLE001 (reported below)
                errors.append(exc)

    def change_password():
        with pg() as db:
            barrier.wait()
            try:
                change_user_password(db, user_id, PASSWORD, "Another-synthetic-pass-456")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    threads = [threading.Thread(target=sign_out_others), threading.Thread(target=change_password)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "a session operation hung"
    # A lock timeout is an acceptable, retryable answer; a deadlock is not.
    assert not [e for e in errors if "deadlock" in str(e).lower()], errors

    with pg() as db:
        # The password change ends every session, whatever ran first.
        active = db.scalar(
            select(text("count(*)")).select_from(RefreshTokenFamily).where(RefreshTokenFamily.revoked_at.is_(None))
        )
    assert active == 0
