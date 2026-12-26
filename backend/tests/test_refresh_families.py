"""
Refresh-token families (Phase 3.7).

Stage 1: the schema (models, constraints, indexes), the settings, and
how sign-in and the existing rotation fill the new columns. The full
refresh protocol is covered in later stages.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.core.config import ConfigurationError, Settings, load_settings
from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import (
    FAMILY_REVOKED_REASONS,
    RefreshTokenFamily,
)
from app.models.user import User
from app.services.auth.password import hash_password
from app.services.auth.refresh import (
    hash_refresh_token,
    refresh_session,
    start_session,
)


def create_refresh_token(db, user_id):
    user = db.get(User, user_id)
    return start_session(db, user_id, user.hashed_password)[1]


def utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes despite timezone=True.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def make_user(db, email="family-user@example.com") -> User:
    user = User(
        email=email,
        hashed_password=hash_password("TestPassword123"),
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.commit()
    return user


def make_family(db, user, **values) -> RefreshTokenFamily:
    family = RefreshTokenFamily(
        user_id=user.id,
        absolute_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        **values,
    )
    db.add(family)
    db.flush()
    return family


def make_token(db, user, family, name, state="active", **values) -> RefreshToken:
    token = RefreshToken(
        user_id=user.id,
        family_id=family.id,
        state=state,
        token_hash=hash_refresh_token(name),
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        **{"is_revoked": False, **values},
    )
    db.add(token)
    db.flush()
    return token


# --- Schema ---------------------------------------------------------------


def test_schema_has_family_table_and_token_columns(test_db):
    inspector = inspect(test_db.get_bind())

    family_columns = {c["name"]: c for c in inspector.get_columns("refresh_token_families")}
    assert set(family_columns) == {
        "id",
        "user_id",
        "created_at",
        "absolute_expires_at",
        "revoked_at",
        "revoked_reason",
        # Signed-in devices list (migration b3e8f1c6a2d9): optional metadata.
        "last_used_at",
        "device_label",
        # Two-step sign-in (migration f2a9c7d4e1b6): when this session
        # entered its code.
        "second_factor_at",
    }
    assert family_columns["absolute_expires_at"]["nullable"] is False
    assert family_columns["last_used_at"]["nullable"] is True
    assert family_columns["device_label"]["nullable"] is True

    token_columns = {c["name"]: c for c in inspector.get_columns("refresh_tokens")}
    for name in ("family_id", "parent_id", "state", "confirmed_at", "rotated_at", "superseded_at", "is_revoked"):
        assert name in token_columns
    assert token_columns["family_id"]["nullable"] is False
    assert token_columns["state"]["nullable"] is False
    assert token_columns["parent_id"]["nullable"] is True

    indexes = {i["name"]: i for i in inspector.get_indexes("refresh_tokens")}
    assert indexes["uq_refresh_tokens_one_active_per_family"]["unique"]
    assert indexes["ix_refresh_tokens_parent_id_state"]["column_names"] == ["parent_id", "state"]


def test_one_active_token_per_family(test_db):
    user = make_user(test_db)
    family = make_family(test_db, user)
    make_token(test_db, user, family, "first-active")

    with pytest.raises(IntegrityError):
        make_token(test_db, user, family, "second-active")
    test_db.rollback()


def test_active_with_pending_and_other_families_allowed(test_db):
    user = make_user(test_db)
    family = make_family(test_db, user)
    parent = make_token(test_db, user, family, "parent")
    make_token(test_db, user, family, "child-1", state="pending", parent_id=parent.id)
    make_token(test_db, user, family, "child-2", state="pending", parent_id=parent.id)
    make_token(test_db, user, family, "old", state="rotated", is_revoked=True)

    other = make_family(test_db, user)
    make_token(test_db, user, other, "other-active")
    test_db.commit()

    assert (
        test_db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token("child-2"))).parent_id
        == parent.id
    )


def test_token_state_is_checked(test_db):
    user = make_user(test_db)
    family = make_family(test_db, user)

    with pytest.raises(IntegrityError):
        make_token(test_db, user, family, "bogus", state="bogus")
    test_db.rollback()


def test_token_requires_family(test_db):
    user = make_user(test_db)
    test_db.add(
        RefreshToken(
            user_id=user.id,
            state="active",
            token_hash=hash_refresh_token("orphan"),
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
    )

    with pytest.raises(IntegrityError):
        test_db.flush()
    test_db.rollback()


@pytest.mark.parametrize("reason", FAMILY_REVOKED_REASONS)
def test_family_accepts_each_revocation_reason(test_db, reason):
    user = make_user(test_db)
    make_family(test_db, user, revoked_at=datetime.now(timezone.utc), revoked_reason=reason)
    test_db.commit()


def test_family_rejects_unknown_revocation_reason(test_db):
    user = make_user(test_db)

    with pytest.raises(IntegrityError):
        make_family(test_db, user, revoked_at=datetime.now(timezone.utc), revoked_reason="bogus")
    test_db.rollback()


# --- Sign-in and the existing rotation ------------------------------------


def test_sign_in_creates_family_with_active_token(test_db):
    user = make_user(test_db)
    before = datetime.now(timezone.utc)

    raw = create_refresh_token(test_db, user.id)

    token = test_db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw)))
    family = test_db.get(RefreshTokenFamily, token.family_id)

    assert family.user_id == user.id
    assert family.revoked_at is None
    assert (
        before + timedelta(days=30)
        <= utc(family.absolute_expires_at)
        <= datetime.now(timezone.utc) + timedelta(days=30)
    )
    assert token.state == "active"
    assert token.parent_id is None
    assert token.is_revoked is False
    assert token.confirmed_at is not None
    # Idle expiry: 7 days, never past the family's absolute expiry.
    assert utc(token.expires_at) <= utc(family.absolute_expires_at)
    assert before + timedelta(days=7) <= utc(token.expires_at)


def test_each_sign_in_is_its_own_family(test_db):
    user = make_user(test_db)
    first = create_refresh_token(test_db, user.id)
    second = create_refresh_token(test_db, user.id)

    families = {
        test_db.scalar(select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_refresh_token(raw)))
        for raw in (first, second)
    }
    assert len(families) == 2


def test_idle_expiry_capped_by_short_family_lifetime(test_db, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "REFRESH_TOKEN_EXPIRE_DAYS", 7)
    monkeypatch.setattr(settings, "REFRESH_FAMILY_MAX_DAYS", 7)
    user = make_user(test_db)

    raw = create_refresh_token(test_db, user.id)
    token = test_db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw)))
    family = test_db.get(RefreshTokenFamily, token.family_id)

    assert utc(token.expires_at) == utc(family.absolute_expires_at)


def test_refresh_keeps_family_and_records_lineage(test_db):
    user = make_user(test_db)
    raw = create_refresh_token(test_db, user.id)

    child_raw = refresh_session(test_db, raw).new_refresh_token
    refresh_session(test_db, child_raw)  # confirms the child

    old = test_db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw))
        .execution_options(populate_existing=True)
    )
    new = test_db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(child_raw))
        .execution_options(populate_existing=True)
    )

    assert new.family_id == old.family_id
    assert new.parent_id == old.id
    assert (old.state, old.is_revoked) == ("rotated", True)
    assert old.rotated_at is not None
    assert (new.state, new.is_revoked) == ("active", False)


# --- Settings ---------------------------------------------------------------


REQUIRED = {
    "DATABASE_URL": "postgresql+psycopg://user:db-secret-value@127.0.0.1:5436/db",
    "JWT_SECRET_KEY": "jwt-secret-value-for-tests",
}


@pytest.fixture
def isolated_env(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def build(**values):
    return load_settings(_env_file=None, **REQUIRED, **values)


def test_refresh_family_setting_defaults(isolated_env):
    settings = build()

    assert settings.REFRESH_REPEAT_WINDOW_SECONDS == 120
    assert settings.REFRESH_MAX_PENDING == 3
    assert settings.REFRESH_FAMILY_MAX_DAYS == 30
    assert settings.REFRESH_LOCK_TIMEOUT_SECONDS == 5


@pytest.mark.parametrize(
    "values",
    [
        {"REFRESH_REPEAT_WINDOW_SECONDS": 0},
        {"REFRESH_MAX_PENDING": 0},
        {"REFRESH_MAX_PENDING": 11},
        {"REFRESH_FAMILY_MAX_DAYS": 0},
        {"REFRESH_FAMILY_MAX_DAYS": 6, "REFRESH_TOKEN_EXPIRE_DAYS": 7},
        {"REFRESH_LOCK_TIMEOUT_SECONDS": 0},
        {"REFRESH_LOCK_TIMEOUT_SECONDS": 15},
    ],
)
def test_invalid_refresh_family_settings_rejected(isolated_env, values):
    with pytest.raises(ConfigurationError):
        build(**values)


def test_family_lifetime_equal_to_idle_expiry_allowed(isolated_env):
    settings = build(REFRESH_FAMILY_MAX_DAYS=7, REFRESH_TOKEN_EXPIRE_DAYS=7)

    assert settings.REFRESH_FAMILY_MAX_DAYS == 7
