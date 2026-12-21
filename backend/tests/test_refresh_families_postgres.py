"""
Phase 3.7 Stage 3: refresh-token families on PostgreSQL (plan V6, 10.2).

Real row locks, real concurrency (one session and connection per
thread), real cascades, the lock timeout, and the migration's backfill
and downgrade. Opt-in through TEST_DATABASE_URL; the harness imported
from test_processing_postgres refuses any database that isn't a
PostgreSQL *_test database other than the development one, and
rebuilds the schema with the Alembic migrations.

Pauses are made with hooks on module-level functions of the refresh
service: _set_lock_timeout runs after the unlocked lookup and before
the family lock; _pending_children runs after the lock is held.
"""

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.main import app
from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.schemas.auth import UserLogin
from app.services.auth import refresh
from app.services.auth.login import authenticate_user
from app.services.auth.password import hash_password, verify_password
from app.services.auth.password_reset import (
    InvalidPasswordResetTokenError,
    create_password_reset_token,
    reset_user_password,
)
from app.services.auth.refresh import (
    RefreshRejected,
    SessionCredentialsChanged,
    SessionStateError,
    end_session,
    hash_refresh_token,
    refresh_session,
    start_session,
)

# The safety-checked PostgreSQL harness (fixtures included).
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_client,
    pg_engine,
    run_alembic,
)
from test_refresh_protocol import (
    assert_invariant,
    inject,
    is_token_revocation,
    snapshot,
)


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

PASSWORD = "StrongPassword123"
PASSWORD_HASH = hash_password(PASSWORD)
NEW_PASSWORD = "NewStrongPassword456"
PRE_FAMILIES_REVISION = "e6505354ac56"
HEAD_REVISION = "e7a99196dc73"
EMAIL = "pg-session@example.com"
WAIT = 20  # seconds: generous upper bound for any single wait


# --- Helpers ------------------------------------------------------------------


def make_user(factory, email=EMAIL) -> int:
    with factory() as db:
        user = User(email=email, hashed_password=PASSWORD_HASH, is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        return user.id


def sign_in(factory, user_id) -> str:
    with factory() as db:
        return start_session(db, user_id, PASSWORD_HASH)[1]


def refresh_in(factory, raw):
    with factory() as db:
        return refresh_session(db, raw)


def reason_in(factory, raw) -> str:
    with factory() as db:
        with pytest.raises(RefreshRejected) as rejected:
            refresh_session(db, raw)
        return rejected.value.reason


def token_of(factory, raw):
    with factory() as db:
        return db.execute(
            select(
                RefreshToken.id,
                RefreshToken.family_id,
                RefreshToken.state,
                RefreshToken.is_revoked,
                RefreshToken.expires_at,
            ).where(RefreshToken.token_hash == hash_refresh_token(raw))
        ).one_or_none()


def family_of(factory, raw):
    with factory() as db:
        return (
            db.execute(
                select(RefreshTokenFamily)
                .join(RefreshToken, RefreshToken.family_id == RefreshTokenFamily.id)
                .where(RefreshToken.token_hash == hash_refresh_token(raw))
            )
            .scalars()
            .one()
        )


def count(factory, model) -> int:
    with factory() as db:
        return db.scalar(select(func.count()).select_from(model))


def check_invariant(factory) -> None:
    with factory() as db:
        assert_invariant(db)


def state_snapshot(factory):
    with factory() as db:
        return snapshot(db)


def none_usable(factory, raws) -> None:
    for raw in raws:
        with factory() as db:
            with pytest.raises(RefreshRejected):
                refresh_session(db, raw)


class Gate:
    """Pause one named thread inside a refresh-service function."""

    def __init__(self):
        self.reached = threading.Event()
        self.release = threading.Event()


def pause_in(monkeypatch, function_name, gate, thread_name):
    real = getattr(refresh, function_name)

    def wrapper(*args, **kwargs):
        if threading.current_thread().name == thread_name and not gate.reached.is_set():
            gate.reached.set()
            assert gate.release.wait(WAIT), "gate never released"
        return real(*args, **kwargs)

    monkeypatch.setattr(refresh, function_name, wrapper)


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


def still_blocked(thread, seconds=0.7) -> bool:
    thread.join(seconds)
    return thread.is_alive()


def refresh_in_thread(factory, raw):
    def run():
        try:
            return refresh_in(factory, raw)
        except RefreshRejected as exc:
            return exc

    return run


# --- Schema on PostgreSQL --------------------------------------------------------


def test_one_active_index_is_partial_and_unique(pg_engine):
    with pg_engine.connect() as connection:
        definition = connection.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_refresh_tokens_one_active_per_family'")
        ).scalar_one()
    assert "UNIQUE" in definition
    assert "WHERE" in definition and "'active'" in definition


def test_database_rejects_second_active_bad_state_and_bad_reason(pg):
    user_id = make_user(pg)
    raw = sign_in(pg, user_id)
    family_id = token_of(pg, raw).family_id
    now = datetime.now(timezone.utc)

    with pg() as db:
        db.add(
            RefreshToken(
                user_id=user_id,
                family_id=family_id,
                state="active",
                token_hash="second-active",
                expires_at=now + timedelta(days=1),
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()

    with pg() as db:
        db.add(
            RefreshToken(
                user_id=user_id,
                family_id=family_id,
                state="bogus",
                token_hash="bad-state",
                expires_at=now + timedelta(days=1),
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()

    with pg() as db:
        with pytest.raises(IntegrityError):
            db.execute(update(RefreshTokenFamily).values(revoked_at=now, revoked_reason="bogus"))
            db.commit()


def test_user_deletion_cascades_and_parent_deletion_sets_null(pg):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    child = refresh_in(pg, parent).new_refresh_token

    with pg() as db:
        db.execute(delete(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(parent)))
        db.commit()
    with pg() as db:
        parent_id = db.scalar(
            select(RefreshToken.parent_id).where(RefreshToken.token_hash == hash_refresh_token(child))
        )
    assert parent_id is None

    with pg() as db:
        db.execute(delete(User).where(User.id == user_id))
        db.commit()
    assert count(pg, RefreshTokenFamily) == 0
    assert count(pg, RefreshToken) == 0


# --- 1: concurrent refreshes with the same cookie ----------------------------------


def test_concurrent_refreshes_issue_at_most_k_children(pg):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    contenders = 6
    barrier = threading.Barrier(contenders)

    def contender():
        barrier.wait(WAIT)
        return refresh_in(pg, parent)

    threads = [start_thread(f"refresh-{i}", contender) for i in range(contenders)]
    for thread, _ in threads:
        join(thread)
    outcomes = [result for _, result in threads]

    assert all("error" not in r for r in outcomes), [r.get("error") for r in outcomes]
    children = [r["value"].new_refresh_token for r in outcomes if r["value"].new_refresh_token]
    assert len(children) == settings.REFRESH_MAX_PENDING
    assert len(set(children)) == len(children)
    assert sum(1 for r in outcomes if r["value"].new_refresh_token is None) == contenders - len(children)
    assert family_of(pg, parent).revoked_at is None
    with pg() as db:
        actives = db.scalar(select(func.count()).select_from(RefreshToken).where(RefreshToken.state == "active"))
    assert actives == 1
    check_invariant(pg)


# --- 2, 3: re-read after the lock; siblings at the same moment ------------------------


def test_refresh_rereads_token_after_waiting_for_the_lock(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    first = refresh_in(pg, parent).new_refresh_token
    second = refresh_in(pg, parent).new_refresh_token
    gate = Gate()
    pause_in(monkeypatch, "_set_lock_timeout", gate, "late")

    thread, result = start_thread("late", refresh_in_thread(pg, first))
    assert gate.reached.wait(WAIT)  # looked up 'first' as pending, no lock yet
    refresh_in(pg, second)  # another transaction confirms the sibling
    tokens_before = count(pg, RefreshToken)
    gate.release.set()
    join(thread)

    assert isinstance(result["value"], RefreshRejected)
    assert result["value"].reason == "reuse_superseded"
    assert family_of(pg, parent).revoked_reason == "reuse_superseded"
    assert count(pg, RefreshToken) == tokens_before  # no child issued
    check_invariant(pg)


def test_two_siblings_presented_at_once_confirm_exactly_one(pg):
    for attempt in range(5):
        user_id = make_user(pg, email=f"siblings-{attempt}@example.com")
        parent = sign_in(pg, user_id)
        first = refresh_in(pg, parent).new_refresh_token
        second = refresh_in(pg, parent).new_refresh_token
        barrier = threading.Barrier(2)

        def present(raw):
            def run():
                barrier.wait(WAIT)
                return refresh_in_thread(pg, raw)()

            return run

        threads = [start_thread(f"sibling-{i}", present(raw)) for i, raw in enumerate((first, second))]
        for thread, _ in threads:
            join(thread)
        values = [result["value"] for _, result in threads]

        successes = [v for v in values if not isinstance(v, RefreshRejected)]
        rejections = [v for v in values if isinstance(v, RefreshRejected)]
        assert len(successes) == 1 and len(rejections) == 1
        assert rejections[0].reason == "reuse_superseded"
        assert family_of(pg, parent).revoked_reason == "reuse_superseded"
        none_usable(pg, [parent, first, second, successes[0].new_refresh_token])
        check_invariant(pg)


# --- 4, 5: logout or password reset racing a refresh ----------------------------------


@pytest.mark.parametrize("first", ["logout", "refresh"])
def test_logout_and_refresh_race_leaves_nothing_usable(pg, monkeypatch, first):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    gate = Gate()
    paused = "refresh" if first == "logout" else "logout"
    pause_in(monkeypatch, "_set_lock_timeout", gate, paused)

    def do_logout():
        with pg() as db:
            return end_session(db, parent)

    if first == "logout":
        thread, result = start_thread("refresh", refresh_in_thread(pg, parent))
        assert gate.reached.wait(WAIT)
        assert do_logout() is True
    else:
        thread, result = start_thread("logout", do_logout)
        assert gate.reached.wait(WAIT)
        outcome = refresh_in(pg, parent)
        issued = outcome.new_refresh_token
    gate.release.set()
    join(thread)

    assert family_of(pg, parent).revoked_reason == "logout"
    raws = [parent] + ([] if first == "logout" else [issued])
    if first == "logout":
        assert isinstance(result["value"], RefreshRejected)
    none_usable(pg, raws)
    check_invariant(pg)


def _reset_token(factory, user_id) -> str:
    with factory() as db:
        raw = create_password_reset_token(db, user_id)
        db.commit()
        return raw


def _reset(factory, raw):
    def run():
        with factory() as db:
            reset_user_password(db, raw, NEW_PASSWORD)

    return run


def test_password_reset_before_waiting_refresh_leaves_nothing_usable(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    reset = _reset_token(pg, user_id)
    gate = Gate()
    pause_in(monkeypatch, "_set_lock_timeout", gate, "refresh")

    thread, result = start_thread("refresh", refresh_in_thread(pg, parent))
    assert gate.reached.wait(WAIT)
    _reset(pg, reset)()
    gate.release.set()
    join(thread)

    assert isinstance(result["value"], RefreshRejected)
    assert result["value"].reason == "family_ended"
    none_usable(pg, [parent])
    check_invariant(pg)


def test_password_reset_waits_for_refresh_holding_the_lock(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    reset = _reset_token(pg, user_id)
    gate = Gate()
    pause_in(monkeypatch, "_pending_children", gate, "refresh")  # after the lock

    refresher, refreshed = start_thread("refresh", refresh_in_thread(pg, parent))
    assert gate.reached.wait(WAIT)
    resetter, reset_result = start_thread("reset", _reset(pg, reset))
    assert still_blocked(resetter)  # waits for the family lock
    gate.release.set()
    join(refresher)
    join(resetter)

    assert "error" not in reset_result
    child = refreshed["value"].new_refresh_token
    assert child is not None
    assert family_of(pg, parent).revoked_reason == "password_reset"
    none_usable(pg, [parent, child])
    check_invariant(pg)


def test_same_reset_token_used_twice_at_once_is_consumed_once(pg, monkeypatch):
    """Two requests with one reset token, both past the token lookup
    before either takes the user lock: exactly one resets the password,
    the other is refused, and nothing is left half done or locked."""
    import app.services.auth.password_reset as password_reset_service
    from app.models.password_reset_token import PasswordResetToken

    real_hash = password_reset_service.hash_password
    for round_number in range(3):
        user_id = make_user(pg, email=f"double-reset-{round_number}@example.com")
        session_raw = sign_in(pg, user_id)
        raw = _reset_token(pg, user_id)
        both_looked_up = threading.Barrier(2)

        def hash_after_both_looked_up(password):
            # Runs after each request's unlocked token lookup and before
            # its user lock: both requests are in flight at this point.
            both_looked_up.wait(WAIT)
            return real_hash(password)

        monkeypatch.setattr(password_reset_service, "hash_password", hash_after_both_looked_up)
        passwords = ["FirstNewPassword789", "SecondNewPassword789"]

        def reset_with(password):
            def run():
                with pg() as db:
                    try:
                        reset_user_password(db, raw, password)
                        return "reset"
                    except InvalidPasswordResetTokenError as exc:
                        return exc

            return run

        threads = [start_thread(f"reset-{round_number}-{i}", reset_with(pw)) for i, pw in enumerate(passwords)]
        for thread, _ in threads:
            join(thread)
        monkeypatch.setattr(password_reset_service, "hash_password", real_hash)

        # No deadlock or other database error: each request ended cleanly.
        assert [r.get("error") for _, r in threads] == [None, None]
        outcomes = [r["value"] for _, r in threads]
        assert outcomes.count("reset") == 1, outcomes
        refused = [o for o in outcomes if o != "reset"]
        assert len(refused) == 1 and isinstance(refused[0], InvalidPasswordResetTokenError)
        winner = passwords[outcomes.index("reset")]
        loser = passwords[1 - outcomes.index("reset")]

        with pg() as db:
            user = db.get(User, user_id)
            assert verify_password(winner, user.hashed_password)
            assert not verify_password(loser, user.hashed_password)
            tokens = db.scalars(select(PasswordResetToken).where(PasswordResetToken.user_id == user_id)).all()
            assert len(tokens) == 1 and tokens[0].used_at is not None
            families = db.scalars(select(RefreshTokenFamily).where(RefreshTokenFamily.user_id == user_id)).all()
            assert [f.revoked_reason for f in families] == ["password_reset"]
            # Nothing is still locked: no transaction was left open.
            db.execute(text("SET LOCAL lock_timeout = '1s'"))
            db.execute(select(User.id).where(User.id == user_id).with_for_update(nowait=True))
            db.execute(
                select(PasswordResetToken.id).where(PasswordResetToken.user_id == user_id).with_for_update(nowait=True)
            )
            db.rollback()
        none_usable(pg, [session_raw])
        check_invariant(pg)


# --- 6: lock timeout ------------------------------------------------------------------------


def test_lock_timeout_returns_503_refresh_busy_and_changes_nothing(pg, pg_client, monkeypatch):
    monkeypatch.setattr(settings, "REFRESH_LOCK_TIMEOUT_SECONDS", 0.5)
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    before = state_snapshot(pg)

    holder = pg()
    holder.execute(select(RefreshTokenFamily).with_for_update())  # holds every family lock
    try:
        with TestClient(app) as client:
            client.cookies.set("refresh_token", parent)
            started = time.monotonic()
            response = client.post("/api/v1/auth/refresh")
            elapsed = time.monotonic() - started
    finally:
        holder.rollback()
        holder.close()

    assert response.status_code == 503
    assert response.json()["code"] == "refresh_busy"
    assert response.headers["retry-after"] == "1"
    assert "set-cookie" not in response.headers
    assert 0.4 <= elapsed < 5
    assert state_snapshot(pg) == before
    assert refresh_in(pg, parent).new_refresh_token  # still usable afterwards


# --- 7: migration backfill and downgrade --------------------------------------------------


def _insert_old_token(connection, user_id, raw, *, created_at, expires_at, revoked):
    connection.execute(
        text(
            "INSERT INTO refresh_tokens (user_id, token_hash, expires_at, is_revoked, created_at) "
            "VALUES (:user_id, :hash, :expires_at, :revoked, :created_at)"
        ),
        {
            "user_id": user_id,
            "hash": hash_refresh_token(raw),
            "expires_at": expires_at,
            "revoked": revoked,
            "created_at": created_at,
        },
    )


def test_upgrade_backfills_valid_revoked_and_expired_tokens(pg, pg_engine):
    user_id = make_user(pg)
    run_alembic(pg_engine, command.downgrade, PRE_FAMILIES_REVISION)
    try:
        with pg_engine.begin() as connection:
            now = connection.execute(text("SELECT now()")).scalar_one()
            old_expiry = now + timedelta(days=3)
            recent_expiry = now + timedelta(days=6)
            _insert_old_token(
                connection,
                user_id,
                "old-valid",
                created_at=now - timedelta(days=40),
                expires_at=old_expiry,
                revoked=False,
            )
            _insert_old_token(
                connection,
                user_id,
                "recent-valid",
                created_at=now - timedelta(days=1),
                expires_at=recent_expiry,
                revoked=False,
            )
            _insert_old_token(
                connection,
                user_id,
                "revoked",
                created_at=now - timedelta(days=2),
                expires_at=now + timedelta(days=5),
                revoked=True,
            )
            _insert_old_token(
                connection,
                user_id,
                "expired",
                created_at=now - timedelta(days=9),
                expires_at=now - timedelta(days=2),
                revoked=False,
            )

        with pg_engine.connect() as connection:
            before = connection.execute(text("SELECT now()")).scalar_one()
        run_alembic(pg_engine, command.upgrade, "head")
        with pg_engine.connect() as connection:
            after = connection.execute(text("SELECT now()")).scalar_one()
    finally:
        run_alembic(pg_engine, command.upgrade, "head")

    absolutes = set()
    for raw, expiry in (("old-valid", old_expiry), ("recent-valid", recent_expiry)):
        token = token_of(pg, raw)
        family = family_of(pg, raw)
        assert (token.state, token.is_revoked) == ("active", False)
        assert token.expires_at == expiry  # idle expiry unchanged
        assert family.revoked_at is None
        assert before + timedelta(days=30) <= family.absolute_expires_at <= after + timedelta(days=30)
        absolutes.add(family.absolute_expires_at)
    assert len(absolutes) == 1  # one migration time for every row
    migrated_at = absolutes.pop() - timedelta(days=30)

    for raw in ("revoked", "expired"):
        token = token_of(pg, raw)
        family = family_of(pg, raw)
        assert (token.state, token.is_revoked) == ("rotated", True)
        assert (family.revoked_at, family.revoked_reason) == (migrated_at, "migrated")
        assert family.absolute_expires_at == migrated_at
        assert reason_in(pg, raw) in ("family_ended",)

    # The token created 40 days ago keeps working, within the new limit.
    outcome = refresh_in(pg, "old-valid")
    child = token_of(pg, outcome.new_refresh_token)
    expected = min(datetime.now(timezone.utc) + timedelta(days=7), migrated_at + timedelta(days=30))
    assert abs((child.expires_at - expected).total_seconds()) < 5
    assert child.expires_at <= migrated_at + timedelta(days=30)
    check_invariant(pg)

    # New families get ids after the backfilled ones (sequence moved on).
    new_raw = sign_in(pg, user_id)
    assert token_of(pg, new_raw).family_id > max(token_of(pg, r).family_id for r in ("old-valid", "expired"))


def test_downgrade_leaves_only_the_active_token_usable(pg, pg_engine):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    superseded = refresh_in(pg, parent).new_refresh_token
    active = refresh_in(pg, parent).new_refresh_token
    pending = refresh_in(pg, active).new_refresh_token  # confirms `active`
    other = sign_in(pg, user_id)
    with pg() as db:
        end_session(db, other)  # a revoked family
    assert [token_of(pg, r).state for r in (parent, superseded, active, pending)] == [
        "rotated",
        "superseded",
        "active",
        "pending",
    ]

    run_alembic(pg_engine, command.downgrade, PRE_FAMILIES_REVISION)
    try:
        with pg_engine.connect() as connection:
            usable = set(
                connection.execute(
                    text("SELECT token_hash FROM refresh_tokens WHERE is_revoked = false AND expires_at > now()")
                ).scalars()
            )
            tables = set(
                connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars()
            )
        # The pre-3.7 validation (unrevoked and unexpired) accepts only the active token.
        assert usable == {hash_refresh_token(active)}
        assert "refresh_token_families" not in tables
    finally:
        run_alembic(pg_engine, command.upgrade, "head")

    # Re-upgraded: the active token is the only usable one, in a live family.
    assert token_of(pg, active).state == "active"
    for raw in (parent, superseded, pending, other):
        assert token_of(pg, raw).is_revoked is True
        assert reason_in(pg, raw) == "family_ended"
    assert refresh_in(pg, active).new_refresh_token
    check_invariant(pg)


def test_migration_head_is_the_family_revision(pg_engine):
    # Phase 3.8 compatibility: later migrations may follow, so check that the
    # family revision is in the applied history (the applied revision itself
    # or one of its ancestors), not that it is the latest revision.
    from alembic.script import ScriptDirectory

    from test_processing_postgres import alembic_config

    with pg_engine.connect() as connection:
        applied = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    script = ScriptDirectory.from_config(alembic_config(None))
    history = [revision.revision for revision in script.iterate_revisions(applied, "base")]
    assert HEAD_REVISION in history


# --- 8: failure injection with real locks ------------------------------------------------


def test_reset_failure_on_second_family_rolls_everything_back(pg, monkeypatch):
    user_id = make_user(pg)
    sessions = [sign_in(pg, user_id) for _ in range(3)]
    reset = _reset_token(pg, user_id)
    before = state_snapshot(pg)

    db = pg()
    inject(monkeypatch, db, is_token_revocation, error=RuntimeError("second family"), nth=2)
    with pytest.raises(RuntimeError):
        reset_user_password(db, reset, NEW_PASSWORD)
    db.close()

    assert state_snapshot(pg) == before
    with pg() as check:
        user = check.get(User, user_id)
        assert verify_password(PASSWORD, user.hashed_password)
    # Locks were released: a refresh of each session works straight away.
    for raw in sessions:
        assert refresh_in(pg, raw).new_refresh_token


def test_revoke_rowcount_mismatch_rolls_back_with_real_locks(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    child = refresh_in(pg, parent).new_refresh_token
    refresh_in(pg, child)
    before = state_snapshot(pg)

    db = pg()
    inject(monkeypatch, db, is_token_revocation, rowcount_delta=-1)
    with pytest.raises(SessionStateError):
        refresh_session(db, parent)
    db.close()

    assert state_snapshot(pg) == before
    with pg() as other:  # the family lock was released by the rollback
        other.execute(text("SET LOCAL lock_timeout = '1s'"))
        other.execute(select(RefreshTokenFamily).with_for_update()).all()
        other.rollback()


# --- 9: login racing a password reset ---------------------------------------------------


def test_login_resuming_after_reset_in_same_session_is_refused(pg):
    user_id = make_user(pg)
    reset = _reset_token(pg, user_id)

    login_session = pg()
    authenticated = authenticate_user(login_session, UserLogin(email=EMAIL, password=PASSWORD))
    assert authenticated.user in login_session

    thread, result = start_thread("reset", _reset(pg, reset))
    join(thread)
    assert "error" not in result

    with pytest.raises(SessionCredentialsChanged):
        start_session(login_session, user_id, authenticated.verified_hash)
    login_session.close()

    assert count(pg, RefreshTokenFamily) == 0
    assert count(pg, RefreshToken) == 0


def test_reset_waits_for_login_holding_for_share_then_revokes_it(pg, monkeypatch):
    user_id = make_user(pg)
    reset = _reset_token(pg, user_id)
    gate = Gate()
    pause_in(monkeypatch, "_create_family", gate, "login")  # FOR SHARE already held

    def login():
        with pg() as db:
            authenticated = authenticate_user(db, UserLogin(email=EMAIL, password=PASSWORD))
            return start_session(db, user_id, authenticated.verified_hash)

    login_thread, login_result = start_thread("login", login)
    assert gate.reached.wait(WAIT)
    reset_thread, reset_result = start_thread("reset", _reset(pg, reset))
    assert still_blocked(reset_thread)  # FOR UPDATE waits for FOR SHARE
    gate.release.set()
    join(login_thread)
    join(reset_thread)

    assert "error" not in reset_result
    _, raw = login_result["value"]
    assert family_of(pg, raw).revoked_reason == "password_reset"
    none_usable(pg, [raw])


def test_logins_refreshes_and_resets_together_never_deadlock(pg):
    expected = (RefreshRejected, SessionCredentialsChanged, InvalidPasswordResetTokenError)
    for run in range(4):
        user_id = make_user(pg, email=f"mix-{run}@example.com")
        raws = [sign_in(pg, user_id) for _ in range(2)]
        resets = [_reset_token(pg, user_id) for _ in range(2)]
        current_hash = PASSWORD_HASH
        jobs = []
        for i in range(3):
            jobs.append(lambda: start_session(pg(), user_id, current_hash))
        for raw in raws:
            jobs.append(lambda raw=raw: refresh_in(pg, raw))
            jobs.append(lambda raw=raw: refresh_in(pg, raw))
        for raw in resets:
            jobs.append(_reset(pg, raw))
        barrier = threading.Barrier(len(jobs))

        def wrap(job):
            def run():
                barrier.wait(WAIT)
                try:
                    return job()
                except expected as exc:
                    return exc

            return run

        threads = [start_thread(f"mix-{run}-{i}", wrap(job)) for i, job in enumerate(jobs)]
        for thread, _ in threads:
            join(thread)
        errors = [r["error"] for _, r in threads if "error" in r]
        assert errors == [], [type(e).__name__ for e in errors]
        check_invariant(pg)


# --- 10: account deletion, real cascade ---------------------------------------------------


def test_deletion_committed_before_lock_gives_session_gone(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    gate = Gate()
    pause_in(monkeypatch, "_set_lock_timeout", gate, "refresh")

    thread, result = start_thread("refresh", refresh_in_thread(pg, parent))
    assert gate.reached.wait(WAIT)
    with pg() as db:
        db.execute(delete(User).where(User.id == user_id))  # cascades
        db.commit()
    gate.release.set()
    join(thread)

    assert isinstance(result["value"], RefreshRejected)
    assert result["value"].reason == "session_gone"
    assert count(pg, RefreshTokenFamily) == 0 and count(pg, RefreshToken) == 0


def test_deletion_waits_for_refresh_holding_the_lock(pg, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    gate = Gate()
    pause_in(monkeypatch, "_pending_children", gate, "refresh")

    refresher, refreshed = start_thread("refresh", refresh_in_thread(pg, parent))
    assert gate.reached.wait(WAIT)

    def delete_user():
        with pg() as db:
            db.execute(delete(User).where(User.id == user_id))
            db.commit()

    deleter, deleted = start_thread("delete", delete_user)
    assert still_blocked(deleter)  # waits for the refresh (user KEY SHARE, family lock)
    gate.release.set()
    join(refresher)
    join(deleter)

    assert refreshed["value"].new_refresh_token  # the refresh committed first
    assert "error" not in deleted
    assert count(pg, RefreshTokenFamily) == 0 and count(pg, RefreshToken) == 0


def test_refresh_api_after_concurrent_deletion_is_401(pg, pg_client, monkeypatch):
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    real = refresh._set_lock_timeout

    def delete_then_continue(db):
        with pg() as other:
            other.execute(delete(User).where(User.id == user_id))
            other.commit()
        real(db)

    monkeypatch.setattr(refresh, "_set_lock_timeout", delete_then_continue)
    with TestClient(app) as client:
        client.cookies.set("refresh_token", parent)
        response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 401
    assert response.json()["detail"] == "Refresh token is missing or invalid."
    assert "max-age=0" in response.headers["set-cookie"].lower()


# --- 11: pending children read fresh (same-session stale object) -----------------------------


def _preloaded(pg, monkeypatch, k=None):
    if k is not None:
        monkeypatch.setattr(settings, "REFRESH_MAX_PENDING", k)
    user_id = make_user(pg)
    parent = sign_in(pg, user_id)
    child = refresh_in(pg, parent).new_refresh_token
    session = pg()
    preloaded = session.get(RefreshToken, token_of(pg, child).id)
    assert preloaded.state == "pending"
    return session, parent, preloaded


def _change_child(pg, child_id, **values):
    with pg() as db:
        db.execute(update(RefreshToken).where(RefreshToken.id == child_id).values(**values))
        db.commit()


@pytest.mark.parametrize("case", ["window", "limit"])
def test_pending_children_read_fresh_after_pause(pg, monkeypatch, case):
    session, parent, preloaded = _preloaded(pg, monkeypatch, k=1 if case == "limit" else None)
    gate = Gate()
    pause_in(monkeypatch, "_set_lock_timeout", gate, "refresh")

    def run():
        try:
            return refresh_session(session, parent)
        except RefreshRejected as exc:
            return exc

    thread, result = start_thread("refresh", run)
    assert gate.reached.wait(WAIT)
    if case == "window":
        _change_child(pg, preloaded.id, created_at=datetime.now(timezone.utc) - timedelta(seconds=200))
    else:
        _change_child(pg, preloaded.id, state="superseded", superseded_at=datetime.now(timezone.utc), is_revoked=True)
    gate.release.set()
    join(thread)
    session.close()

    if case == "window":
        assert result["value"].reason == "reuse_stale_parent"
    else:
        assert result["value"].new_refresh_token is not None
    check_invariant(pg)


def test_pending_child_changed_while_waiting_for_lock_is_seen(pg, monkeypatch):
    session, parent, preloaded = _preloaded(pg, monkeypatch)
    holder = pg()
    holder.execute(select(RefreshTokenFamily).with_for_update()).all()

    def run():
        try:
            return refresh_session(session, parent)
        except RefreshRejected as exc:
            return exc

    thread, result = start_thread("refresh", run)
    assert still_blocked(thread)  # waiting for the family lock
    holder.execute(
        update(RefreshToken)
        .where(RefreshToken.id == preloaded.id)
        .values(created_at=datetime.now(timezone.utc) - timedelta(seconds=200))
    )
    holder.commit()
    holder.close()
    join(thread)
    session.close()

    assert isinstance(result["value"], RefreshRejected)
    assert result["value"].reason == "reuse_stale_parent"
    check_invariant(pg)
