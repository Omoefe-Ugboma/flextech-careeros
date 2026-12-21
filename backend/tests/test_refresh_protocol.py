"""
Phase 3.7 Stage 2: the refresh-session protocol on SQLite (plan V6, 10.1).

The service clock (refresh.utc_now) is replaced by a controllable clock.
Tests that need separate connections (one session acting as "another
transaction") use a file-backed SQLite database; SQLite tests don't
enforce foreign keys, so "account deletion" removes rows directly.
Real locking and cascades are covered on PostgreSQL (Stage 3).
"""

import inspect as pyinspect
import logging
import random
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api import auth as auth_api
from app.core.config import settings
from app.core.database import Base
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.schemas.auth import UserLogin
from app.services.auth import refresh
from app.services.auth.login import authenticate_user
from app.services.auth.password import hash_password, verify_password
from app.services.auth.password_reset import (
    create_password_reset_token,
    reset_user_password,
)
from app.services.auth.refresh import (
    RefreshBusy,
    RefreshRejected,
    SessionCredentialsChanged,
    SessionStateError,
    end_session,
    hash_refresh_token,
    refresh_session,
    revoke_user_sessions,
    start_session,
)


PASSWORD = "StrongPassword123"
PASSWORD_HASH = hash_password(PASSWORD)  # hashed once: Argon2 is slow
REFRESH_URL = "/api/v1/auth/refresh"
INVALID_BODY = "Refresh token is missing or invalid."


# --- Fixtures and helpers ----------------------------------------------------


class Clock:
    def __init__(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(refresh, "utc_now", lambda: c.now)
    return c


@pytest.fixture
def file_sessions(tmp_path):
    """A file-backed SQLite database: separate sessions use separate connections."""
    engine = create_engine(f"sqlite:///{tmp_path / 'protocol.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


def make_user(db, email="session-user@example.com", **values) -> User:
    user = User(
        email=email,
        hashed_password=PASSWORD_HASH,
        is_active=values.pop("is_active", True),
        is_verified=values.pop("is_verified", True),
    )
    db.add(user)
    db.commit()
    return user


def sign_in(db, user) -> str:
    return start_session(db, user.id, user.hashed_password)[1]


def token_row(db, raw) -> RefreshToken:
    return db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw))
        .execution_options(populate_existing=True)
    )


def family_of(db, raw) -> RefreshTokenFamily:
    return db.scalar(
        select(RefreshTokenFamily)
        .where(RefreshTokenFamily.id == token_row(db, raw).family_id)
        .execution_options(populate_existing=True)
    )


def snapshot(db):
    """Every token's (id, state, is_revoked) and every family's revocation."""
    tokens = db.execute(
        select(RefreshToken.id, RefreshToken.state, RefreshToken.is_revoked).order_by(RefreshToken.id)
    ).all()
    families = db.execute(
        select(RefreshTokenFamily.id, RefreshTokenFamily.revoked_at, RefreshTokenFamily.revoked_reason).order_by(
            RefreshTokenFamily.id
        )
    ).all()
    return [tuple(t) for t in tokens], [tuple(f) for f in families]


def assert_invariant(db) -> None:
    """is_revoked is false iff the token is active or pending in a live family."""
    rows = db.execute(
        select(RefreshToken.family_id, RefreshToken.state, RefreshToken.is_revoked, RefreshTokenFamily.revoked_at).join(
            RefreshTokenFamily, RefreshToken.family_id == RefreshTokenFamily.id
        )
    ).all()
    active = {}
    for family_id, state, is_revoked, family_revoked_at in rows:
        usable = state in ("active", "pending") and family_revoked_at is None
        assert is_revoked == (not usable), (family_id, state, is_revoked, family_revoked_at)
        if state == "active":
            active[family_id] = active.get(family_id, 0) + 1
    assert all(count == 1 for count in active.values())


def reject_reason(db, raw) -> str:
    with pytest.raises(RefreshRejected) as rejected:
        refresh_session(db, raw)
    return rejected.value.reason


class RowCountProxy:
    def __init__(self, rowcount):
        self.rowcount = rowcount


def inject(monkeypatch, db, matches, *, rowcount_delta=None, error=None, nth=1):
    """Wrap db.execute: on the nth statement for which matches(sql) is true,
    raise error, or report rowcount + rowcount_delta."""
    real = db.execute
    seen = {"count": 0}

    def wrapped(statement, *args, **kwargs):
        if matches(str(statement)):
            seen["count"] += 1
            if seen["count"] == nth:
                if error is not None:
                    raise error
                result = real(statement, *args, **kwargs)
                return RowCountProxy(result.rowcount + rowcount_delta)
        return real(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", wrapped)
    return seen


def is_token_revocation(sql: str) -> bool:
    return sql.startswith("UPDATE refresh_tokens SET is_revoked=") and "family_id" in sql


def is_family_revocation(sql: str) -> bool:
    return sql.startswith("UPDATE refresh_token_families SET revoked_at=")


def is_sibling_supersede(sql: str) -> bool:
    return sql.startswith("UPDATE refresh_tokens SET state=:state") and "superseded_at" in sql


def api_login(client, db, email="api-session@example.com"):
    make_user(db, email=email)
    client.cookies.clear()
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    return response.cookies.get("refresh_token")


def use_cookie(client, raw) -> None:
    """Send exactly this refresh token next (the jar may hold the server's cookie)."""
    client.cookies.clear()
    client.cookies.set("refresh_token", raw)


# --- 1, 2: sign-in and confirmation -----------------------------------------


def test_login_creates_family_with_one_active_token(test_db, clock):
    user = make_user(test_db)
    raw = sign_in(test_db, user)

    token = token_row(test_db, raw)
    family = family_of(test_db, raw)
    assert (token.state, token.is_revoked, token.parent_id) == ("active", False, None)
    assert family.revoked_at is None
    assert refresh._aware(family.absolute_expires_at) == clock.now + timedelta(days=30)
    assert_invariant(test_db)


def test_first_use_confirms_child_rotates_parent_supersedes_siblings(test_db, clock):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    first = refresh_session(test_db, parent).new_refresh_token
    second = refresh_session(test_db, parent).new_refresh_token
    third = refresh_session(test_db, parent).new_refresh_token
    for raw in (first, second, third):
        assert (token_row(test_db, raw).state, token_row(test_db, raw).is_revoked) == ("pending", False)

    outcome = refresh_session(test_db, second)

    assert (token_row(test_db, second).state, token_row(test_db, second).is_revoked) == ("active", False)
    assert token_row(test_db, second).confirmed_at is not None
    assert (token_row(test_db, parent).state, token_row(test_db, parent).is_revoked) == ("rotated", True)
    for raw in (first, third):
        row = token_row(test_db, raw)
        assert (row.state, row.is_revoked) == ("superseded", True)
        assert row.superseded_at is not None
    # The confirmed token got its own pending child.
    assert token_row(test_db, outcome.new_refresh_token).parent_id == token_row(test_db, second).id
    assert_invariant(test_db)


# --- 3, 4: the repeat window and the pending limit ---------------------------


def test_repeat_presentations_issue_at_most_k_distinct_children(test_db, clock):
    user = make_user(test_db)
    parent = sign_in(test_db, user)

    outcomes = [refresh_session(test_db, parent) for _ in range(5)]
    children = [o.new_refresh_token for o in outcomes[:3]]

    assert len(set(children)) == 3 and parent not in children
    assert all(o.access_token for o in outcomes)
    assert [o.new_refresh_token for o in outcomes[3:]] == [None, None]
    assert test_db.scalar(select(func.count()).select_from(RefreshToken)) == 4  # 1 + K
    # Every one of the 1 + K tokens is still usable.
    assert_invariant(test_db)


def test_k_reached_returns_access_token_without_set_cookie(client, test_db, clock):
    parent = api_login(client, test_db)

    for _ in range(settings.REFRESH_MAX_PENDING):
        use_cookie(client, parent)
        assert "set-cookie" in client.post(REFRESH_URL).headers

    use_cookie(client, parent)
    response = client.post(REFRESH_URL)

    assert response.status_code == 200
    assert response.json()["access_token"]
    assert "set-cookie" not in response.headers


def test_lost_response_within_window_then_stale_parent_revokes(test_db, clock):
    user = make_user(test_db)
    parent = sign_in(test_db, user)

    first = refresh_session(test_db, parent).new_refresh_token  # "lost"
    clock.advance(60)
    second = refresh_session(test_db, parent).new_refresh_token  # retry within W
    assert second not in (None, first)

    clock.advance(61)  # the oldest pending child is now 121 s old
    assert reject_reason(test_db, parent) == "reuse_stale_parent"
    assert family_of(test_db, parent).revoked_reason == "reuse_stale_parent"
    for raw in (parent, first, second):
        assert token_row(test_db, raw).is_revoked is True
    assert_invariant(test_db)


# --- 5, 6: reuse --------------------------------------------------------------


def test_rotated_token_reuse_revokes_family_and_all_tokens(test_db, clock):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    child = refresh_session(test_db, parent).new_refresh_token
    grandchild = refresh_session(test_db, child).new_refresh_token

    assert reject_reason(test_db, parent) == "reuse_rotated"
    assert family_of(test_db, parent).revoked_reason == "reuse_rotated"
    for raw in (child, grandchild):
        assert reject_reason(test_db, raw) == "family_ended"
    assert_invariant(test_db)


def test_superseded_token_reuse_revokes_family(test_db, clock):
    """The delayed Set-Cookie case: asserted as a sign-out."""
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    lost = refresh_session(test_db, parent).new_refresh_token
    kept = refresh_session(test_db, parent).new_refresh_token
    refresh_session(test_db, kept)

    assert reject_reason(test_db, lost) == "reuse_superseded"
    assert family_of(test_db, lost).revoked_reason == "reuse_superseded"
    assert reject_reason(test_db, kept) == "family_ended"
    assert_invariant(test_db)


# --- 7: expiry ----------------------------------------------------------------


def test_idle_expiry_refuses_without_revoking(test_db, clock):
    user = make_user(test_db)
    raw = sign_in(test_db, user)

    clock.advance(7 * 86400)

    assert reject_reason(test_db, raw) == "idle_expired"
    assert family_of(test_db, raw).revoked_at is None
    assert token_row(test_db, raw).is_revoked is False


def test_absolute_expiry_refuses(test_db, clock):
    user = make_user(test_db)
    raw = sign_in(test_db, user)
    test_db.execute(update(RefreshTokenFamily).values(absolute_expires_at=clock.now - timedelta(seconds=1)))
    test_db.commit()

    assert reject_reason(test_db, raw) == "family_ended"


def test_child_expiry_capped_at_absolute_expiry(test_db, clock):
    user = make_user(test_db)
    raw = sign_in(test_db, user)
    cap = clock.now + timedelta(days=1)
    test_db.execute(update(RefreshTokenFamily).values(absolute_expires_at=cap))
    test_db.commit()

    outcome = refresh_session(test_db, raw)

    assert outcome.refresh_expires_at == cap
    assert refresh._aware(token_row(test_db, outcome.new_refresh_token).expires_at) == cap


def test_session_cannot_outlive_absolute_lifetime_by_refreshing(test_db, clock):
    user = make_user(test_db)
    raw = sign_in(test_db, user)

    raw = refresh_session(test_db, raw).new_refresh_token
    for _ in range(4):  # use each new token every 6 days (never idle-expired)
        clock.advance(6 * 86400)
        raw = refresh_session(test_db, raw).new_refresh_token

    clock.advance(6 * 86400)  # day 30: the absolute lifetime has passed
    assert reject_reason(test_db, raw) == "family_ended"


# --- 8: inactive or unverified user (D3) ---------------------------------------


@pytest.mark.parametrize("field", ["is_active", "is_verified"])
def test_inactive_or_unverified_user_revokes_family(test_db, clock, field):
    user = make_user(test_db)
    raw = sign_in(test_db, user)
    setattr(user, field, False)
    test_db.commit()

    assert reject_reason(test_db, raw) == "user_inactive"
    assert family_of(test_db, raw).revoked_reason == "user_inactive"
    assert_invariant(test_db)


# --- 9: logout ----------------------------------------------------------------


@pytest.mark.parametrize("presented", ["active", "pending", "rotated", "superseded"])
def test_logout_revokes_family_whatever_the_token_state(test_db, clock, presented):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    lost = refresh_session(test_db, parent).new_refresh_token
    child = refresh_session(test_db, parent).new_refresh_token
    tokens = {"active": parent, "pending": child}
    if presented in ("rotated", "superseded"):
        refresh_session(test_db, child)
        tokens = {"rotated": parent, "superseded": lost}
    assert token_row(test_db, tokens[presented]).state == presented

    assert end_session(test_db, tokens[presented]) is True

    assert family_of(test_db, parent).revoked_reason == "logout"
    assert_invariant(test_db)


def test_logout_api_unknown_missing_or_repeated_cookie_gives_204(client, test_db, clock):
    assert client.post("/api/v1/auth/logout").status_code == 204

    use_cookie(client, "unknown")
    assert client.post("/api/v1/auth/logout").status_code == 204

    raw = api_login(client, test_db)
    assert client.post("/api/v1/auth/logout").status_code == 204
    use_cookie(client, raw)
    assert client.post("/api/v1/auth/logout").status_code == 204  # already revoked
    assert family_of(test_db, raw).revoked_reason == "logout"


# --- 10: password reset ----------------------------------------------------------


def test_password_reset_revokes_every_family(test_db, clock):
    user = make_user(test_db)
    sessions = [sign_in(test_db, user) for _ in range(3)]
    reset = create_password_reset_token(test_db, user.id)
    test_db.commit()

    reset_user_password(test_db, reset, "NewStrongPassword456")

    for raw in sessions:
        assert family_of(test_db, raw).revoked_reason == "password_reset"
        assert reject_reason(test_db, raw) == "family_ended"
    assert_invariant(test_db)


# --- 11, 17: property test -----------------------------------------------------


@pytest.mark.parametrize("seed", range(8))
def test_random_operation_sequences_keep_invariants(test_db, clock, seed):
    rng = random.Random(seed)
    user = make_user(test_db)
    issued = [sign_in(test_db, user)]

    for _ in range(60):
        action = rng.random()
        if action < 0.75:
            raw = rng.choice(issued)
            try:
                outcome = refresh_session(test_db, raw)
                if outcome.new_refresh_token:
                    issued.append(outcome.new_refresh_token)
            except RefreshRejected:
                pass
        elif action < 0.9:
            clock.advance(rng.choice([1, 30, 90, 150]))
        elif action < 0.95:
            issued.append(sign_in(test_db, user))
        else:
            end_session(test_db, rng.choice(issued))

        assert len(set(issued)) == len(issued)
        assert_invariant(test_db)
        valid = test_db.execute(
            select(RefreshToken.family_id, func.count())
            .where(RefreshToken.is_revoked.is_(False))
            .group_by(RefreshToken.family_id)
        ).all()
        assert all(count <= 1 + settings.REFRESH_MAX_PENDING for _, count in valid)


# --- 12: responses -------------------------------------------------------------


def test_every_refusal_has_the_same_body_and_deletes_the_cookie(client, test_db, clock):
    responses = [client.post(REFRESH_URL)]  # missing cookie

    use_cookie(client, "unknown")
    responses.append(client.post(REFRESH_URL))

    parent = api_login(client, test_db)
    child = client.post(REFRESH_URL).cookies.get("refresh_token")
    use_cookie(client, child)
    client.post(REFRESH_URL)  # confirm child, parent rotated
    use_cookie(client, parent)
    responses.append(client.post(REFRESH_URL))  # reuse

    for response in responses:
        assert response.status_code == 401
        body = response.json()
        assert (body["detail"], body["code"]) == (INVALID_BODY, "unauthorized")
        header = response.headers.get("set-cookie", "").lower()
        assert header.startswith("refresh_token=") and "max-age=0" in header
        assert "path=/api/v1/auth" in header and "httponly" in header


def test_busy_lock_gives_503_refresh_busy_and_keeps_cookie(client, test_db, clock, monkeypatch):
    api_login(client, test_db)

    def busy(db, raw):
        raise RefreshBusy()

    monkeypatch.setattr(auth_api, "refresh_session", busy)
    response = client.post(REFRESH_URL)

    assert response.status_code == 503
    assert response.json()["code"] == "refresh_busy"
    assert response.headers["retry-after"] == "1"
    assert "set-cookie" not in response.headers


class _LockError(Exception):
    def __init__(self, sqlstate):
        self.sqlstate = sqlstate


def test_lock_timeout_sqlstate_maps_to_refresh_busy(test_db, clock, monkeypatch):
    user = make_user(test_db)
    raw = sign_in(test_db, user)
    before = snapshot(test_db)

    def timeout(db, raw_token, now):
        raise OperationalError("SELECT ... FOR UPDATE", {}, _LockError("55P03"))

    monkeypatch.setattr(refresh, "_decide", timeout)
    with pytest.raises(RefreshBusy):
        refresh_session(test_db, raw)

    def other(db, raw_token, now):
        raise OperationalError("SELECT 1", {}, _LockError("08006"))

    monkeypatch.setattr(refresh, "_decide", other)
    with pytest.raises(OperationalError):
        refresh_session(test_db, raw)
    assert snapshot(test_db) == before


def test_refresh_cookie_max_age_matches_child_expiry(client, test_db, clock):
    api_login(client, test_db)

    response = client.post(REFRESH_URL)

    header = response.headers["set-cookie"].lower()
    assert f"max-age={7 * 86400}" in header
    assert "httponly" in header and "samesite=lax" in header and "path=/api/v1/auth" in header


# --- 13: logging -----------------------------------------------------------------


def _all_log_text(records) -> str:
    return "\n".join(f"{r.getMessage()} {r.__dict__}" for r in records)


def test_logs_contain_ids_and_reasons_only(test_db, clock, caplog):
    caplog.set_level(logging.INFO, logger="app.services.auth.refresh")
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    child = refresh_session(test_db, parent).new_refresh_token
    refresh_session(test_db, child)
    reject_reason(test_db, parent)
    reject_reason(test_db, "not-a-real-token")

    text = _all_log_text(caplog.records)
    for raw in (parent, child, "not-a-real-token"):
        assert raw not in text
        assert hash_refresh_token(raw) not in text

    warnings = [r for r in caplog.records if r.getMessage() == "Refresh session revoked"]
    assert len(warnings) == 1
    assert warnings[0].reason == "reuse_rotated"
    assert warnings[0].family_id == token_row(test_db, parent).family_id
    assert warnings[0].interval_bucket == "under_2m"


# --- 16: transaction ownership (failure injection) -------------------------------


def _rotated_family(test_db):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    child = refresh_session(test_db, parent).new_refresh_token
    refresh_session(test_db, child)
    return user, parent


def test_revocation_failure_after_family_update_commits_nothing(client, test_db, clock, monkeypatch, caplog):
    user, parent = _rotated_family(test_db)
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_token_revocation, error=RuntimeError("injected"))

    use_cookie(client, parent)
    response = client.post(REFRESH_URL)

    assert response.status_code == 500
    assert "injected" not in response.text
    monkeypatch.undo()
    assert snapshot(test_db) == before
    assert not [r for r in caplog.records if r.getMessage() == "Refresh session revoked"]


def test_family_already_revoked_rowcount_rolls_back(test_db, clock, monkeypatch):
    user, parent = _rotated_family(test_db)
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_family_revocation, rowcount_delta=-1)

    with pytest.raises(SessionStateError):
        refresh_session(test_db, parent)

    monkeypatch.undo()
    assert snapshot(test_db) == before


def test_token_revocation_rowcount_mismatch_rolls_back_everything(client, test_db, clock, monkeypatch, caplog):
    user, parent = _rotated_family(test_db)
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_token_revocation, rowcount_delta=-1)

    use_cookie(client, parent)
    response = client.post(REFRESH_URL)

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not refresh the session."
    monkeypatch.undo()
    tokens, families = snapshot(test_db)
    assert (tokens, families) == before
    assert all(revoked_at is None and reason is None for _, revoked_at, reason in families)
    assert not [r for r in caplog.records if r.getMessage() == "Refresh session revoked"]


def test_password_reset_token_rowcount_mismatch_rolls_back_reset(test_db, clock, monkeypatch):
    user = make_user(test_db)
    sign_in(test_db, user)
    reset = create_password_reset_token(test_db, user.id)
    test_db.commit()
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_token_revocation, rowcount_delta=-1)

    with pytest.raises(SessionStateError):
        reset_user_password(test_db, reset, "NewStrongPassword456")

    monkeypatch.undo()
    assert snapshot(test_db) == before
    test_db.refresh(user)
    assert verify_password(PASSWORD, user.hashed_password)


def test_confirmation_with_parent_no_longer_active_rolls_back(client, test_db, clock):
    parent = api_login(client, test_db)
    child = client.post(REFRESH_URL).cookies.get("refresh_token")
    # Test-only corruption: the parent is no longer active.
    test_db.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(parent))
        .values(state="rotated", is_revoked=True)
    )
    test_db.commit()
    before = snapshot(test_db)

    use_cookie(client, child)
    response = client.post(REFRESH_URL)

    assert response.status_code == 500
    assert "access_token" not in response.text
    assert "set-cookie" not in response.headers
    assert snapshot(test_db) == before
    assert token_row(test_db, child).state == "pending"


def test_sibling_count_mismatch_rolls_back_confirmation(test_db, clock, monkeypatch):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    refresh_session(test_db, parent)
    child = refresh_session(test_db, parent).new_refresh_token
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_sibling_supersede, rowcount_delta=-1)

    with pytest.raises(SessionStateError):
        refresh_session(test_db, child)

    monkeypatch.undo()
    assert snapshot(test_db) == before
    assert_invariant(test_db)


def test_issue_failure_rolls_back_the_confirmation(test_db, clock, monkeypatch):
    user = make_user(test_db)
    parent = sign_in(test_db, user)
    child = refresh_session(test_db, parent).new_refresh_token
    before = snapshot(test_db)

    def fail(*args, **kwargs):
        raise RuntimeError("insert failed")

    monkeypatch.setattr(refresh, "_issue_child", fail)
    with pytest.raises(RuntimeError):
        refresh_session(test_db, child)

    assert snapshot(test_db) == before
    assert token_row(test_db, child).state == "pending"
    assert token_row(test_db, parent).state == "active"


def test_password_reset_across_families_is_all_or_nothing(test_db, clock, monkeypatch):
    user = make_user(test_db)
    sessions = [sign_in(test_db, user) for _ in range(3)]
    reset = create_password_reset_token(test_db, user.id)
    other_reset = create_password_reset_token(test_db, user.id)
    test_db.commit()
    before = snapshot(test_db)
    inject(monkeypatch, test_db, is_token_revocation, error=RuntimeError("second family"), nth=2)

    with pytest.raises(RuntimeError):
        reset_user_password(test_db, reset, "NewStrongPassword456")

    monkeypatch.undo()
    assert snapshot(test_db) == before
    test_db.refresh(user)
    assert verify_password(PASSWORD, user.hashed_password)
    assert (
        test_db.scalar(
            select(func.count()).select_from(PasswordResetToken).where(PasswordResetToken.used_at.is_not(None))
        )
        == 0
    )
    assert other_reset  # untouched, still unused (counted above)

    reset_user_password(test_db, reset, "NewStrongPassword456")
    assert all(family_of(test_db, raw).revoked_reason == "password_reset" for raw in sessions)


HELPERS = {
    "_confirm",
    "_revoke",
    "_revoke_family_rows",
    "_issue_child",
    "_insert_token",
    "_create_family",
    "revoke_user_sessions",
    "_decide",
}


def test_helpers_never_commit_and_operations_commit_once(test_db, clock, monkeypatch):
    user = make_user(test_db)
    callers = []
    real_commit = test_db.commit

    def commit():
        callers.append(pyinspect.stack()[1].function)
        assert callers[-1] not in HELPERS
        real_commit()

    monkeypatch.setattr(test_db, "commit", commit)

    parent = sign_in(test_db, user)
    assert callers == ["start_session"]
    child = refresh_session(test_db, parent).new_refresh_token
    refresh_session(test_db, child)
    reject_reason(test_db, parent)  # revocation: one commit
    assert callers[1:] == ["refresh_session"] * 3

    callers.clear()
    second = sign_in(test_db, user)
    end_session(test_db, second)
    assert callers == ["start_session", "end_session"]

    callers.clear()
    sign_in(test_db, user)
    reset = create_password_reset_token(test_db, user.id)
    real_commit()
    callers.clear()
    reset_user_password(test_db, reset, "NewStrongPassword456")
    assert callers == ["reset_user_password"]


# --- 18: login racing a password reset (one session for the login) --------------


def _reset_in_other_session(factory, user_id, new_password="NewStrongPassword456"):
    with factory() as other:
        raw = create_password_reset_token(other, user_id)
        other.commit()
        reset_user_password(other, raw, new_password)


def test_login_resuming_after_committed_reset_is_refused(file_sessions, clock):
    with file_sessions() as setup:
        user_id = make_user(setup).id

    login_session = file_sessions()
    authenticated = authenticate_user(login_session, UserLogin(email="session-user@example.com", password=PASSWORD))
    assert authenticated.user in login_session  # in L's identity map, old hash

    _reset_in_other_session(file_sessions, user_id)

    with pytest.raises(SessionCredentialsChanged):
        start_session(login_session, user_id, authenticated.verified_hash)

    with file_sessions() as check:
        assert check.scalar(select(func.count()).select_from(RefreshTokenFamily)) == 0
        assert check.scalar(select(func.count()).select_from(RefreshToken)) == 0
    login_session.close()


def test_control_identity_map_would_have_accepted_the_stale_hash(file_sessions, clock):
    """Proves the scenario above really exercises the identity-map problem."""
    with file_sessions() as setup:
        user_id = make_user(setup).id

    login_session = file_sessions()
    authenticated = authenticate_user(login_session, UserLogin(email="session-user@example.com", password=PASSWORD))
    _reset_in_other_session(file_sessions, user_id)

    stale = login_session.scalar(select(User).where(User.id == user_id))
    assert stale.hashed_password == authenticated.verified_hash  # stale: would accept
    fresh = login_session.execute(select(User.hashed_password).where(User.id == user_id)).scalar_one()
    assert fresh != authenticated.verified_hash
    login_session.close()


def test_reset_after_completed_login_revokes_that_session(file_sessions, clock):
    with file_sessions() as setup:
        user_id = make_user(setup).id

    with file_sessions() as login_session:
        authenticated = authenticate_user(login_session, UserLogin(email="session-user@example.com", password=PASSWORD))
        _, raw = start_session(login_session, user_id, authenticated.verified_hash)

    _reset_in_other_session(file_sessions, user_id)

    with file_sessions() as check:
        assert family_of(check, raw).revoked_reason == "password_reset"
        assert reject_reason(check, raw) == "family_ended"


def test_login_api_refuses_when_password_changes_after_verification(client, test_db, clock, monkeypatch):
    make_user(test_db, email="race@example.com")
    real = auth_api.authenticate_user

    def authenticate_then_reset(db, login_data):
        result = real(db, login_data)
        # Another transaction changes the password after verification.
        with Session(bind=db.get_bind()) as other:
            other.execute(update(User).values(hashed_password=hash_password("Changed123456")))
            other.commit()
        return result

    monkeypatch.setattr(auth_api, "authenticate_user", authenticate_then_reset)
    response = client.post("/api/v1/auth/login", json={"email": "race@example.com", "password": PASSWORD})

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password."
    assert "set-cookie" not in response.headers
    assert test_db.scalar(select(func.count()).select_from(RefreshTokenFamily)) == 0


# --- 19: account deleted between lookup and lock -----------------------------------


def _delete_during_lock(monkeypatch, factory, what):
    real = refresh._set_lock_timeout

    def hook(db):
        with factory() as other:
            if what in ("family", "token"):
                other.execute(delete(RefreshToken))
            if what == "family":
                other.execute(delete(RefreshTokenFamily))
            if what == "user":
                other.execute(delete(User))
            other.commit()
        real(db)

    monkeypatch.setattr(refresh, "_set_lock_timeout", hook)


@pytest.mark.parametrize("what", ["family", "token", "user"])
def test_deletion_between_lookup_and_lock_gives_controlled_401(file_sessions, clock, monkeypatch, what, caplog):
    with file_sessions() as setup:
        user = make_user(setup)
        raw = sign_in(setup, user)

    def no_revoke(*args, **kwargs):
        raise AssertionError("_revoke must not be called")

    monkeypatch.setattr(refresh, "_revoke", no_revoke)
    _delete_during_lock(monkeypatch, file_sessions, what)

    with file_sessions() as db:
        assert reject_reason(db, raw) == "session_gone"
    assert not [r for r in caplog.records if r.getMessage() == "Refresh session revoked"]


def test_logout_after_concurrent_deletion_is_not_an_error(file_sessions, clock, monkeypatch):
    with file_sessions() as setup:
        user = make_user(setup)
        raw = sign_in(setup, user)
    _delete_during_lock(monkeypatch, file_sessions, "family")

    with file_sessions() as db:
        assert end_session(db, raw) is False


def test_refresh_api_deletion_during_lock_is_401_not_500(client, test_db, clock, monkeypatch):
    api_login(client, test_db)
    real = refresh._set_lock_timeout

    def hook(db):
        with Session(bind=db.get_bind()) as other:
            other.execute(delete(RefreshToken))
            other.execute(delete(RefreshTokenFamily))
            other.commit()
        real(db)

    monkeypatch.setattr(refresh, "_set_lock_timeout", hook)
    response = client.post(REFRESH_URL)

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_BODY
    assert "max-age=0" in response.headers["set-cookie"].lower()


# --- 20: pending children read fresh (same-session stale object) -----------------


def _stale_pending_children(db, parent_id):
    """Deliberately wrong: ORM objects through the identity map, filtered in Python."""
    children = db.scalars(select(RefreshToken).where(RefreshToken.parent_id == parent_id)).all()
    return [c for c in children if c.state == "pending"]


def _prepared_session(file_sessions, clock):
    with file_sessions() as setup:
        user = make_user(setup)
        parent = sign_in(setup, user)
    session = file_sessions()
    child = refresh_session(session, parent).new_refresh_token
    clock.advance(10)
    child_id = token_row(session, child).id
    preloaded = session.get(RefreshToken, child_id)  # identity map: pending, 10 s old
    assert preloaded.state == "pending"
    # The caller keeps `preloaded`: the identity map holds objects weakly.
    return session, parent, child_id, preloaded


def _change_in_other_session(file_sessions, child_id, **values):
    with file_sessions() as other:
        other.execute(update(RefreshToken).where(RefreshToken.id == child_id).values(**values))
        other.commit()


@pytest.mark.parametrize("stale", [False, True], ids=["fresh", "control-stale"])
def test_repeat_window_uses_current_created_at(file_sessions, clock, monkeypatch, stale):
    session, parent, child_id, preloaded = _prepared_session(file_sessions, clock)
    _change_in_other_session(file_sessions, child_id, created_at=clock.now - timedelta(seconds=200))
    if stale:
        monkeypatch.setattr(refresh, "_pending_children", _stale_pending_children)

    if stale:
        # Wrong decision: the stale created_at is within W, so a child is issued.
        assert refresh_session(session, parent).new_refresh_token is not None
    else:
        assert reject_reason(session, parent) == "reuse_stale_parent"
        assert_invariant(session)
    session.close()


@pytest.mark.parametrize("stale", [False, True], ids=["fresh", "control-stale"])
def test_pending_limit_uses_current_state(file_sessions, clock, monkeypatch, stale):
    monkeypatch.setattr(settings, "REFRESH_MAX_PENDING", 1)
    session, parent, child_id, preloaded = _prepared_session(file_sessions, clock)
    _change_in_other_session(file_sessions, child_id, state="superseded", is_revoked=True)
    if stale:
        monkeypatch.setattr(refresh, "_pending_children", _stale_pending_children)

    outcome = refresh_session(session, parent)

    if stale:
        assert outcome.new_refresh_token is None  # wrong: K seen as reached
    else:
        assert outcome.new_refresh_token is not None
        assert_invariant(session)
    session.close()


# --- revoke_user_sessions -------------------------------------------------------------


def test_revoke_user_sessions_skips_revoked_and_other_users(test_db, clock):
    user = make_user(test_db)
    other = make_user(test_db, email="other@example.com")
    a, b = sign_in(test_db, user), sign_in(test_db, user)
    theirs = sign_in(test_db, other)
    end_session(test_db, a)

    assert revoke_user_sessions(test_db, user.id, "password_reset") == 1
    test_db.commit()

    assert family_of(test_db, a).revoked_reason == "logout"
    assert family_of(test_db, b).revoked_reason == "password_reset"
    assert family_of(test_db, theirs).revoked_at is None
    assert_invariant(test_db)
