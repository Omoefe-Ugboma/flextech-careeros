"""
Tests for the development-only verification link tool
(scripts/dev_verification_link.py), using SQLite.

The PostgreSQL server-identity checks are in
test_dev_verification_link_postgres.py.
"""

import logging
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func, select, update

from app.core.config import settings
from app.models.email_verification_token import EmailVerificationToken
from app.models.user import User
from app.services.auth.email_verification import (
    create_verification_token,
    hash_verification_token,
)
from scripts import dev_verification_link as tool
from scripts.dev_verification_link import (
    NotEligible,
    Refused,
    issue_verification_link,
)


DEV_URL = "postgresql+psycopg://dev-user:dev-secret@127.0.0.1:5436/careeros_rebuild_dev"
ORIGINAL_URL = "postgresql+psycopg://old-user:old-secret@127.0.0.1:5435/careeros_db"
TEST_DB_URL = "postgresql+psycopg://dev-user:dev-secret@127.0.0.1:5436/careeros_rebuild_test"
EMAIL = "synthetic.dev@example.com"


def two_minutes_ago():
    """Older than the 60-second resend cooldown."""
    return datetime.now(timezone.utc) - timedelta(seconds=120)


def never_connect():
    raise AssertionError("A safeguard should have stopped before connecting.")


def accept_server(db):
    """Stand-in for the PostgreSQL identity check (SQLite has none)."""


def add_user(db, email=EMAIL, *, verified=False, active=True, cooled=True):
    """An account as registration leaves it: one unused token."""

    user = User(
        email=email,
        hashed_password="not-a-real-hash",
        is_active=active,
        is_verified=verified,
    )
    db.add(user)
    db.commit()

    raw_token = create_verification_token(db, user.id)
    db.commit()

    if cooled:
        # Registration happened more than the 60-second cooldown ago.
        db.execute(
            update(EmailVerificationToken)
            .where(EmailVerificationToken.user_id == user.id)
            .values(created_at=two_minutes_ago())
        )
        db.commit()

    return user, raw_token


def issue(db, email=EMAIL, **overrides):
    arguments = {
        "app_env": "development",
        "database_url": DEV_URL,
        "session_factory": lambda: nullcontext(db),
        "verify_server": accept_server,
    }
    arguments.update(overrides)
    return issue_verification_link(email, **arguments)


def token_count(db):
    return db.scalar(select(func.count()).select_from(EmailVerificationToken))


def token_from(link):
    return parse_qs(urlparse(link).query)["token"][0]


# --- Safeguard 1: APP_ENV ------------------------------------------------


@pytest.mark.parametrize("app_env", ["production", "test", "", "Development"])
def test_refuses_unless_app_env_is_development(app_env):
    with pytest.raises(Refused, match="APP_ENV"):
        issue_verification_link(
            EMAIL,
            app_env=app_env,
            database_url=DEV_URL,
            session_factory=never_connect,
        )


# --- Safeguard 2: synthetic @example.com addresses only ------------------


@pytest.mark.parametrize(
    "email",
    [
        "someone@gmail.com",
        "someone@example.org",
        "someone@sub.example.com",
        "someone@example.com.evil.org",
        "someone@notexample.com",
        "example.com",
        "@example.com",
        "a@@example.com",
        "a@b@example.com",
        "some one@example.com",
        "",
    ],
)
def test_refuses_non_synthetic_addresses(email):
    with pytest.raises(Refused, match="example.com"):
        issue_verification_link(
            email,
            app_env="development",
            database_url=DEV_URL,
            session_factory=never_connect,
        )


def test_address_is_normalised():
    assert tool.normalise_synthetic_email("  Some.One@Example.COM ") == (
        "some.one@example.com"
    )


# --- Safeguard 3: the configured database URL ----------------------------


@pytest.mark.parametrize(
    ("database_url", "reason"),
    [
        (ORIGINAL_URL, "careeros_rebuild_dev"),
        (TEST_DB_URL, "careeros_rebuild_dev"),
        ("postgresql+psycopg://u:p@127.0.0.1:5436/careeros_rebuild_dev_copy", "careeros_rebuild_dev"),
        ("postgresql+psycopg://u:p@127.0.0.1:5436/", "careeros_rebuild_dev"),
        ("postgresql+psycopg://u:p@db.example.net:5432/careeros_rebuild_dev", "this computer"),
        ("postgresql+psycopg://u:p@10.0.0.5:5436/careeros_rebuild_dev", "this computer"),
        ("sqlite:///careeros_rebuild_dev", "PostgreSQL"),
        ("not a url", "parsed"),
    ],
)
def test_refuses_any_database_but_rebuild_dev(database_url, reason):
    with pytest.raises(Refused, match=reason):
        issue_verification_link(
            EMAIL,
            app_env="development",
            database_url=database_url,
            session_factory=never_connect,
        )


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_accepts_loopback_rebuild_dev_url(host):
    tool.check_configured_database(
        f"postgresql+psycopg://u:p@{host}:5436/careeros_rebuild_dev"
    )


def test_refusal_messages_do_not_echo_the_database_url():
    with pytest.raises(Refused) as refusal:
        tool.check_configured_database(ORIGINAL_URL)

    assert "old-secret" not in str(refusal.value)
    assert "old-user" not in str(refusal.value)


def test_original_and_test_databases_are_refused_before_any_write(test_db):
    user, _ = add_user(test_db)
    before = token_count(test_db)

    for database_url in (ORIGINAL_URL, TEST_DB_URL):
        with pytest.raises(Refused):
            issue(test_db, database_url=database_url)

    test_db.expire_all()
    assert token_count(test_db) == before
    assert test_db.get(User, user.id).is_verified is False


# --- Safeguard 4: the connected server (SQLite part) ---------------------


def test_server_check_refuses_a_non_postgresql_connection(test_db):
    user, _ = add_user(test_db)
    before = token_count(test_db)

    with pytest.raises(Refused, match="not PostgreSQL"):
        issue(test_db, verify_server=None)

    assert token_count(test_db) == before


def test_failed_server_check_stops_before_any_write(test_db):
    add_user(test_db)
    before = token_count(test_db)

    def reject(db):
        raise Refused("The connected server is not the careeros_rebuild_dev database.")

    with pytest.raises(Refused):
        issue(test_db, verify_server=reject)

    assert token_count(test_db) == before


# --- Safeguard 5: account state ------------------------------------------


@pytest.mark.parametrize(
    "state",
    [{"verified": True}, {"active": False}],
    ids=["already-verified", "inactive"],
)
def test_ineligible_accounts_get_one_neutral_message(test_db, state):
    add_user(test_db, **state)

    with pytest.raises(NotEligible) as ineligible:
        issue(test_db)

    with pytest.raises(NotEligible) as unknown:
        issue(test_db, email="nobody@example.com")

    assert str(ineligible.value) == str(unknown.value)


def test_cooldown_applies_and_creates_no_token(test_db):
    add_user(test_db, cooled=False)
    before = token_count(test_db)

    with pytest.raises(NotEligible, match="60 seconds"):
        issue(test_db)

    assert token_count(test_db) == before


# --- Success: the real verification workflow -----------------------------


def test_link_verifies_through_the_real_endpoint(test_db, client):
    user, registration_token = add_user(test_db)

    link = issue(test_db)

    assert link.startswith(f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token=")
    raw_token = token_from(link)

    # Only the hash is stored, never the raw token.
    stored = test_db.scalars(select(EmailVerificationToken)).all()
    assert all(raw_token not in row.token_hash for row in stored)
    assert any(row.token_hash == hash_verification_token(raw_token) for row in stored)

    # The registration link no longer works.
    stale = client.post("/api/v1/auth/verify-email", json={"token": registration_token})
    assert stale.status_code == 400

    response = client.post("/api/v1/auth/verify-email", json={"token": raw_token})
    assert response.status_code == 200
    assert response.json()["is_verified"] is True

    test_db.expire_all()
    assert test_db.get(User, user.id).is_verified is True


def test_link_for_an_account_registered_through_the_api(test_db, client):
    """Registration, then the tool, then verification and login."""

    credentials = {"email": "Registered.Dev@Example.com", "password": "Synthetic-Pass-2026"}
    assert client.post("/api/v1/auth/register", json={**credentials, "full_name": "Dev Tester"}).status_code == 201

    login = client.post("/api/v1/auth/login", json=credentials)
    assert login.status_code == 403

    test_db.execute(
        update(EmailVerificationToken).values(
            created_at=two_minutes_ago()
        )
    )
    test_db.commit()

    link = issue(test_db, email=credentials["email"])
    verified = client.post("/api/v1/auth/verify-email", json={"token": token_from(link)})
    assert verified.status_code == 200

    assert client.post("/api/v1/auth/login", json=credentials).status_code == 200


# --- The command line ----------------------------------------------------


@pytest.fixture
def command_line(monkeypatch, test_db):
    """main() configured for the development database, backed by SQLite."""

    import app.core.database as database

    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DATABASE_URL", DEV_URL)
    monkeypatch.setattr(database, "SessionLocal", lambda: nullcontext(test_db))
    monkeypatch.setattr(tool, "check_server_identity", accept_server)
    return monkeypatch


def test_main_prints_only_the_link_and_logs_nothing(command_line, test_db, capsys, caplog):
    add_user(test_db)
    caplog.set_level(logging.DEBUG)

    assert tool.main([EMAIL]) == tool.EXIT_OK

    output = capsys.readouterr()
    lines = output.out.splitlines()
    assert len(lines) == 1
    raw_token = token_from(lines[0])

    assert raw_token not in output.err
    assert raw_token not in caplog.text
    for record in caplog.records:
        assert raw_token not in record.getMessage()


def test_main_refuses_when_app_env_is_unset(command_line, test_db, capsys):
    command_line.setattr(settings, "APP_ENV", "production")
    add_user(test_db)
    before = token_count(test_db)

    assert tool.main([EMAIL]) == tool.EXIT_REFUSED

    output = capsys.readouterr()
    assert output.out == ""
    assert "Refusing: APP_ENV" in output.err
    assert token_count(test_db) == before


def test_main_refuses_the_original_database(command_line, test_db, capsys):
    command_line.setattr(settings, "DATABASE_URL", ORIGINAL_URL)
    add_user(test_db)
    before = token_count(test_db)

    assert tool.main([EMAIL]) == tool.EXIT_REFUSED

    output = capsys.readouterr()
    assert output.out == ""
    assert "old-secret" not in output.err
    assert token_count(test_db) == before


def test_main_reports_ineligible_accounts(command_line, capsys):
    assert tool.main(["nobody@example.com"]) == tool.EXIT_NOT_ELIGIBLE
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("argv", [[], [EMAIL, "second@example.com"]])
def test_main_needs_exactly_one_address(argv, capsys):
    assert tool.main(argv) == tool.EXIT_REFUSED
    assert "Usage" in capsys.readouterr().err
