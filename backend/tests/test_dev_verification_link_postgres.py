"""
PostgreSQL tests for the development-only verification link tool:
the server-identity safeguard, checked against a real server.

Opt-in like test_processing_postgres.py (whose safety-checked harness
is reused): they run only when TEST_DATABASE_URL names a dedicated
PostgreSQL ``*_test`` database. Only synthetic data is used, and the
original CareerOS database is never connected to: its two
distinguishing traits (another database name, no rebuild schema
column) are reproduced inside the test database instead.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url

from app.main import app
from app.models.email_verification_token import EmailVerificationToken
from app.models.user import User
from app.services.auth.email_verification import (
    create_verification_token,
    hash_verification_token,
)
from scripts import dev_verification_link as tool
from scripts.dev_verification_link import Refused, issue_verification_link

# The safety-checked PostgreSQL harness (fixtures included).
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_client,
    pg_engine,
)


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

EMAIL = "pg.synthetic@example.com"
# What a correctly configured development URL looks like. The session
# factory below actually reaches the test database: a misconfiguration
# the server-identity check must catch.
DEV_LOOKING_URL = "postgresql+psycopg://u:p@127.0.0.1:5436/careeros_rebuild_dev"


@pytest.fixture
def account(pg):
    """An unverified account as registration leaves it, past the cooldown."""

    with pg() as db:
        user = User(
            email=EMAIL,
            hashed_password="not-a-real-hash",
            is_active=True,
            is_verified=False,
        )
        db.add(user)
        db.commit()

        create_verification_token(db, user.id)
        db.commit()

        db.query(EmailVerificationToken).update(
            {"created_at": datetime.now(timezone.utc) - timedelta(seconds=120)}
        )
        db.commit()

        return user.id


def snapshot(pg):
    """Everything the tool could write, to prove nothing changed."""

    with pg() as db:
        tokens = db.execute(
            select(
                EmailVerificationToken.id,
                EmailVerificationToken.token_hash,
                EmailVerificationToken.used_at,
            ).order_by(EmailVerificationToken.id)
        ).all()
        verified = db.scalars(select(User.is_verified).order_by(User.id)).all()

    return tokens, verified


def test_test_database_url_is_refused_before_connecting(pg, account):
    before = snapshot(pg)

    def never_connect():
        raise AssertionError("The URL check should have stopped first.")

    with pytest.raises(Refused, match="careeros_rebuild_dev"):
        issue_verification_link(
            EMAIL,
            app_env="development",
            database_url=TEST_DATABASE_URL,
            session_factory=never_connect,
        )

    assert snapshot(pg) == before


def test_misrouted_connection_to_test_database_is_refused_before_any_write(
    pg, account
):
    """URL says careeros_rebuild_dev; the server says otherwise."""

    before = snapshot(pg)

    with pytest.raises(Refused, match="connected server is not"):
        issue_verification_link(
            EMAIL,
            app_env="development",
            database_url=DEV_LOOKING_URL,
            session_factory=pg,
        )

    assert snapshot(pg) == before


@pytest.fixture
def original_shaped_schema(pg_engine):
    """
    A schema shaped like the original CareerOS database: cv_documents
    without the rebuild-only processing_attempts column.
    """

    with pg_engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS original_shape CASCADE"))
        connection.execute(text("CREATE SCHEMA original_shape"))
        connection.execute(
            text(
                "CREATE TABLE original_shape.cv_documents "
                "(id serial PRIMARY KEY, status varchar(50))"
            )
        )

    yield "original_shape"

    with pg_engine.begin() as connection:
        connection.execute(text("DROP SCHEMA original_shape CASCADE"))


def test_original_database_schema_is_refused_before_any_write(
    pg, account, original_shaped_schema, monkeypatch
):
    """
    Even a server that reports the expected name is refused when it
    lacks the rebuild schema, as the original database does.
    """

    actual_name = make_url(TEST_DATABASE_URL).database
    monkeypatch.setattr(tool, "ALLOWED_DATABASE", actual_name)
    before = snapshot(pg)

    def original_shaped_session():
        db = pg()
        # Transaction-scoped: reverts when the session closes.
        db.execute(text(f"SET LOCAL search_path TO {original_shaped_schema}"))
        return db

    with pytest.raises(Refused, match="rebuild schema"):
        issue_verification_link(
            EMAIL,
            app_env="development",
            database_url=f"postgresql+psycopg://u:p@127.0.0.1:5436/{actual_name}",
            session_factory=original_shaped_session,
        )

    assert snapshot(pg) == before


def test_rebuild_schema_passes_and_the_link_verifies(pg, pg_client, account, monkeypatch):
    """The positive case on a real server: identity accepted, link works."""

    actual_name = make_url(TEST_DATABASE_URL).database
    monkeypatch.setattr(tool, "ALLOWED_DATABASE", actual_name)

    link = issue_verification_link(
        EMAIL,
        app_env="development",
        database_url=f"postgresql+psycopg://u:p@127.0.0.1:5436/{actual_name}",
        session_factory=pg,
    )
    raw_token = parse_qs(urlparse(link).query)["token"][0]

    with pg() as db:
        hashes = db.scalars(select(EmailVerificationToken.token_hash)).all()
        unused = db.scalar(
            select(func.count())
            .select_from(EmailVerificationToken)
            .where(EmailVerificationToken.used_at.is_(None))
        )

    assert hash_verification_token(raw_token) in hashes
    assert raw_token not in hashes
    assert unused == 1  # the registration token was invalidated

    with TestClient(app) as client:
        response = client.post("/api/v1/auth/verify-email", json={"token": raw_token})

    assert response.status_code == 200

    with pg() as db:
        assert db.get(User, account).is_verified is True
