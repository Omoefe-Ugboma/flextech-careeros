"""Password change under real concurrency on PostgreSQL.

change_user_password locks the user row (FOR NO KEY UPDATE) before it
checks the current password, then checks it against that locked,
freshly read row. Two requests that both know the old password are
therefore serialised: the first changes it, the second waits for the
lock and is refused.

Opt-in through TEST_DATABASE_URL, with the same safety-checked harness
as the other *_postgres tests (it refuses anything but a PostgreSQL
database whose name ends in _test and is not the development database,
and rebuilds the schema there with the Alembic migrations). One session
and connection per thread.
"""

import threading

import pytest
from sqlalchemy import select, text

import app.services.auth.password as password_module
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.services.auth.password import hash_password, verify_password
from app.services.auth.password_reset import (
    CurrentPasswordIncorrectError,
    change_user_password,
)
from app.services.auth.refresh import start_session

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

OLD_PASSWORD = "OldStrongPassword123"
OLD_HASH = hash_password(OLD_PASSWORD)
WAIT = 20  # seconds: upper bound for any single wait


def make_user(factory, email) -> int:
    with factory() as db:
        user = User(email=email, hashed_password=OLD_HASH, is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        user_id = user.id
    with factory() as db:
        start_session(db, user_id, OLD_HASH)
    return user_id


def start_thread(name, function):
    result = {}

    def target():
        try:
            result["value"] = function()
        except BaseException as exc:  # reported to the test
            result["error"] = exc

    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    return thread, result


def join(thread):
    thread.join(WAIT)
    assert not thread.is_alive(), f"{thread.name} did not finish"


def change_in(factory, user_id, new_password):
    def run():
        with factory() as db:
            try:
                change_user_password(db, user_id, OLD_PASSWORD, new_password)
                return "changed"
            except CurrentPasswordIncorrectError as exc:
                return exc
    return run


def assert_unlocked(factory, user_id):
    with factory() as db:
        db.execute(text("SET LOCAL lock_timeout = '1s'"))
        db.execute(select(User.id).where(User.id == user_id).with_for_update(nowait=True))
        db.rollback()


def test_second_change_waits_for_the_lock_then_is_refused(pg, monkeypatch):
    """A holds the user lock (paused right after taking it, inside the
    password check); B, with the same old password, must block on the
    lock, then be refused once A has committed."""
    user_id = make_user(pg, "pg-change-race@example.com")

    reached = threading.Event()
    release = threading.Event()
    real_verify = password_module.verify_password

    def verify_pausing_a(plain, hashed):
        if threading.current_thread().name == "change-A" and not reached.is_set():
            reached.set()
            assert release.wait(WAIT), "gate never released"
        return real_verify(plain, hashed)

    monkeypatch.setattr(password_module, "verify_password", verify_pausing_a)

    a, a_result = start_thread("change-A", change_in(pg, user_id, "PasswordChosenByA1"))
    assert reached.wait(WAIT), "A never reached the password check"

    b, b_result = start_thread("change-B", change_in(pg, user_id, "PasswordChosenByB2"))
    b.join(0.7)
    assert b.is_alive(), "B was not blocked by A's lock on the user row"

    release.set()
    join(a)
    join(b)

    assert a_result.get("error") is None and b_result.get("error") is None
    assert a_result["value"] == "changed"
    assert isinstance(b_result["value"], CurrentPasswordIncorrectError)

    with pg() as db:
        user = db.get(User, user_id)
        assert verify_password("PasswordChosenByA1", user.hashed_password)
        assert not verify_password("PasswordChosenByB2", user.hashed_password)
        families = db.scalars(
            select(RefreshTokenFamily).where(RefreshTokenFamily.user_id == user_id)
        ).all()
        assert families and all(f.revoked_reason == "password_reset" for f in families)
    assert_unlocked(pg, user_id)


def test_simultaneous_changes_with_the_same_old_password_succeed_once(pg):
    """Several requests released together: exactly one changes the
    password, every other one is refused, and none deadlocks or errors."""
    for round_number in range(3):
        user_id = make_user(pg, f"pg-change-many-{round_number}@example.com")
        contenders = 4
        barrier = threading.Barrier(contenders)
        passwords = [f"NewStrongPassword{round_number}{i}xx" for i in range(contenders)]

        def contender(password):
            inner = change_in(pg, user_id, password)

            def run():
                barrier.wait(WAIT)
                return inner()
            return run

        threads = [
            start_thread(f"many-{round_number}-{i}", contender(pw))
            for i, pw in enumerate(passwords)
        ]
        for thread, _ in threads:
            join(thread)

        assert [r.get("error") for _, r in threads] == [None] * contenders
        outcomes = [r["value"] for _, r in threads]
        assert outcomes.count("changed") == 1, outcomes
        assert all(isinstance(o, CurrentPasswordIncorrectError) for o in outcomes if o != "changed")

        winner = passwords[outcomes.index("changed")]
        with pg() as db:
            stored = db.get(User, user_id).hashed_password
            assert verify_password(winner, stored)
            assert sum(verify_password(p, stored) for p in passwords) == 1
        assert_unlocked(pg, user_id)
