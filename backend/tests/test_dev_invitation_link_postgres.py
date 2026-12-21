"""
PostgreSQL tests for the development-only invitation link tool: the
server checks, against a real server. Opt-in like
test_dev_verification_link_postgres.py, reusing the same safety-checked
harness; only the local *_test database is ever connected to.
"""

import pytest
from sqlalchemy import func, select, text

from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from scripts import dev_invitation_link as tool
from scripts.dev_invitation_link import Refused, issue_invitation_link

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

# Looks right; the session factory below actually reaches the test database.
DEV_LOOKING_URL = "postgresql+psycopg://u:p@127.0.0.1:5436/careeros_rebuild_dev"


@pytest.fixture
def ready_admin(pg):
    with pg() as db:
        org = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
        user = User(email="ada@example.com", hashed_password="x", is_active=True, is_verified=True)
        db.add_all([org, user])
        db.flush()
        db.add(
            OrganizationMembership(
                user_id=user.id, organization_id=org.id, role="company_admin", membership_status="active"
            )
        )
        db.commit()


def invitation_count(pg):
    with pg() as db:
        return db.scalar(select(func.count()).select_from(OrganizationInvitation))


def test_test_database_url_is_refused_before_connecting(pg, ready_admin):
    def never_connect():
        raise AssertionError("The URL check should have stopped first.")

    with pytest.raises(Refused, match="careeros_rebuild_dev"):
        issue_invitation_link(
            "rex@example.com",
            "ada@example.com",
            app_env="development",
            database_url=TEST_DATABASE_URL,
            session_factory=never_connect,
        )
    assert invitation_count(pg) == 0


def test_misrouted_connection_is_refused_before_any_write(pg, ready_admin):
    """URL says careeros_rebuild_dev; the server says otherwise."""
    with pytest.raises(Refused, match="connected server is not"):
        issue_invitation_link(
            "rex@example.com",
            "ada@example.com",
            app_env="development",
            database_url=DEV_LOOKING_URL,
            session_factory=pg,
        )
    assert invitation_count(pg) == 0


def test_server_without_the_invitations_table_is_refused(pg, monkeypatch):
    # Only the table check is under test here: the identity check would
    # (rightly) refuse the test database first.
    monkeypatch.setattr(tool, "check_server_identity", lambda db: None)
    with pg() as db:
        tool.check_server_ready(db)  # table present: passes
        db.execute(text("DROP TABLE organization_invitations CASCADE"))
        with pytest.raises(Refused, match="alembic upgrade head"):
            tool.check_server_ready(db)
        db.rollback()
