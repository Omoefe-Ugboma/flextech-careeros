"""Legal holds on PostgreSQL: migration round trip, the one-active-hold
partial unique index, and two administrators placing a hold at once
(exactly one wins). Synthetic users; opt-in through TEST_DATABASE_URL."""

import threading

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import User, UserRole
from app.models.legal_hold import LegalHold
from app.services import legal_hold

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine, run_alembic  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

PREVIOUS = "b3e8f1c6a2d9"


def make_user(factory, email, admin=False):
    with factory() as db:
        user = User(email=email, hashed_password="not-a-real-hash", is_active=True, is_verified=True)
        db.add(user)
        db.flush()
        if admin:
            db.add(UserRole(user_id=user.id, role="platform_admin"))
        db.commit()
        return user.id


def test_round_trip(pg, pg_engine):
    user_id = make_user(pg, "held@example.com")
    ops = make_user(pg, "ops@example.com", admin=True)
    with pg() as db:
        legal_hold.place_hold(db, user_id, db.get(User, ops), "Synthetic")
        db.commit()
    run_alembic(pg_engine, command.downgrade, PREVIOUS)
    assert "legal_holds" not in inspect(pg_engine).get_table_names()
    run_alembic(pg_engine, command.upgrade, "head")
    assert "legal_holds" in inspect(pg_engine).get_table_names()


def test_one_active_hold_per_user_but_released_holds_are_kept(pg, pg_engine):
    user_id = make_user(pg, "held@example.com")
    insert = text(
        "INSERT INTO legal_holds (user_id, user_id_snapshot, reason, released_at) VALUES (:u, :u, 'Synthetic', :rel)"
    )
    with pg_engine.begin() as conn:
        conn.execute(insert, {"u": user_id, "rel": None})
    with pytest.raises(IntegrityError):
        with pg_engine.begin() as conn:
            conn.execute(insert, {"u": user_id, "rel": None})
    with pg_engine.begin() as conn:
        conn.execute(text("UPDATE legal_holds SET released_at = now() WHERE user_id = :u"), {"u": user_id})
        conn.execute(insert, {"u": user_id, "rel": None})
    with pg() as db:
        assert db.scalar(select(text("count(*)")).select_from(LegalHold)) == 2


def test_two_admins_placing_at_once_one_wins(pg):
    user_id = make_user(pg, "held@example.com")
    admins = [make_user(pg, f"ops{i}@example.com", admin=True) for i in range(2)]
    barrier = threading.Barrier(2)
    outcomes = []

    def place(admin_id):
        with pg() as db:
            actor = db.get(User, admin_id)
            barrier.wait()
            try:
                legal_hold.place_hold(db, user_id, actor, f"Synthetic by {admin_id}")
                db.commit()
                outcomes.append("placed")
            except legal_hold.HoldConflict:
                db.rollback()
                outcomes.append("conflict")

    threads = [threading.Thread(target=place, args=(a,)) for a in admins]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["conflict", "placed"]
    with pg() as db:
        assert db.scalar(select(text("count(*)")).select_from(LegalHold)) == 1
