"""
Refresh-token basics, updated for Phase 3.7 sessions (families).

The previous single-token rotation tests are kept by intent. Changed
behaviour: reusing a rotated token now revokes the whole session, and
an inactive user's session is revoked (D3) rather than left valid.
"""

import pytest

from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.services.auth.refresh import (
    RefreshRejected,
    hash_refresh_token,
    refresh_session,
    start_session,
)


def create_test_user(test_db):
    user = User(
        email="refresh@example.com",
        hashed_password="test-password-hash",
        is_active=True,
        is_verified=True,
    )

    test_db.add(user)
    test_db.commit()
    test_db.refresh(user)

    return user


def sign_in(test_db, user) -> str:
    _, raw_token = start_session(test_db, user.id, user.hashed_password)
    return raw_token


def stored(test_db, raw_token) -> RefreshToken | None:
    return test_db.query(RefreshToken).filter_by(
        token_hash=hash_refresh_token(raw_token)
    ).populate_existing().first()


def test_start_session_creates_refresh_token(test_db):
    user = create_test_user(test_db)

    access_token, raw_token = start_session(test_db, user.id, user.hashed_password)

    assert isinstance(access_token, str) and access_token
    assert isinstance(raw_token, str) and raw_token

    stored_token = stored(test_db, raw_token)
    assert stored_token is not None
    assert stored_token.user_id == user.id
    assert stored_token.state == "active"
    assert stored_token.is_revoked is False


def test_refresh_token_is_stored_as_hash(test_db):
    user = create_test_user(test_db)

    raw_token = sign_in(test_db, user)

    stored_tokens = test_db.query(RefreshToken).all()

    assert raw_token not in [token.token_hash for token in stored_tokens]


def test_refresh_returns_new_tokens(test_db):
    user = create_test_user(test_db)
    old_token = sign_in(test_db, user)

    outcome = refresh_session(test_db, old_token)

    assert isinstance(outcome.access_token, str) and outcome.access_token
    assert isinstance(outcome.new_refresh_token, str) and outcome.new_refresh_token
    assert outcome.new_refresh_token != old_token


def test_refresh_child_is_pending_until_used(test_db):
    user = create_test_user(test_db)
    old_token = sign_in(test_db, user)

    outcome = refresh_session(test_db, old_token)

    child = stored(test_db, outcome.new_refresh_token)
    assert child.state == "pending"
    assert child.is_revoked is False
    assert child.parent_id == stored(test_db, old_token).id


def test_using_the_child_rotates_the_old_token(test_db):
    user = create_test_user(test_db)
    old_token = sign_in(test_db, user)
    child_token = refresh_session(test_db, old_token).new_refresh_token

    refresh_session(test_db, child_token)

    old = stored(test_db, old_token)
    assert (old.state, old.is_revoked) == ("rotated", True)
    child = stored(test_db, child_token)
    assert (child.state, child.is_revoked) == ("active", False)


def test_reuse_of_rotated_token_revokes_the_session(test_db):
    user = create_test_user(test_db)
    old_token = sign_in(test_db, user)
    child_token = refresh_session(test_db, old_token).new_refresh_token
    grandchild_token = refresh_session(test_db, child_token).new_refresh_token

    with pytest.raises(RefreshRejected) as rejected:
        refresh_session(test_db, old_token)
    assert rejected.value.reason == "reuse_rotated"

    family = test_db.get(RefreshTokenFamily, stored(test_db, old_token).family_id)
    test_db.refresh(family)
    assert family.revoked_reason == "reuse_rotated"

    # Every token of the session is refused afterwards.
    for raw in (child_token, grandchild_token):
        with pytest.raises(RefreshRejected):
            refresh_session(test_db, raw)


def test_refresh_rejects_unknown_token(test_db):
    with pytest.raises(RefreshRejected) as rejected:
        refresh_session(test_db, "unknown-refresh-token")

    assert rejected.value.reason == "not_found"


def test_refresh_for_inactive_user_revokes_the_session(test_db):
    user = create_test_user(test_db)
    old_token = sign_in(test_db, user)

    user.is_active = False
    test_db.commit()

    with pytest.raises(RefreshRejected) as rejected:
        refresh_session(test_db, old_token)
    assert rejected.value.reason == "user_inactive"

    token_record = stored(test_db, old_token)
    assert token_record.is_revoked is True
    family = test_db.get(RefreshTokenFamily, token_record.family_id)
    test_db.refresh(family)
    assert family.revoked_reason == "user_inactive"
