"""
Tests for the development-only invitation link tool
(scripts/dev_invitation_link.py). The PostgreSQL server checks are in
test_dev_invitation_link_postgres.py; the four shared safeguards are
also covered by test_dev_verification_link.py.
"""

import logging
from contextlib import nullcontext
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from scripts import dev_invitation_link as tool
from scripts.dev_invitation_link import NotEligible, Refused, issue_invitation_link

DEV_URL = "postgresql+psycopg://dev-user:dev-secret@127.0.0.1:5436/careeros_rebuild_dev"
INVITEE = "rex@example.com"
ADMIN = "ada@example.com"
PASSWORD = "Blue-kettle-orbit-71"


def never_connect():
    raise AssertionError("A safeguard should have stopped before connecting.")


def accept_server(db):
    """Stand-in for the PostgreSQL server checks (SQLite has none)."""


def organization(db, *, approved=True, active=True, name="Acme"):
    org = Organization(
        name=name, company_email=f"hr@{name.lower()}.example.com", is_active=active, is_verified=approved
    )
    db.add(org)
    db.flush()
    return org


def admin(db, org, email=ADMIN, *, verified=True, active=True, role="company_admin", status="active"):
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, hashed_password="x", is_active=active, is_verified=verified)
        db.add(user)
        db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=role, membership_status=status))
    db.commit()
    return user


def issue(db, email=INVITEE, by=ADMIN, **overrides):
    arguments = {
        "app_env": "development",
        "database_url": DEV_URL,
        "session_factory": lambda: nullcontext(db),
        "verify_server": accept_server,
    }
    arguments.update(overrides)
    return issue_invitation_link(email, by, **arguments)


def invitations(db):
    return db.scalar(select(func.count()).select_from(OrganizationInvitation))


def token_from(link):
    return parse_qs(urlparse(link).query)["token"][0]


# --- Safeguards that stop before connecting ------------------------------


@pytest.mark.parametrize("app_env", ["production", "test", "", "Development"])
def test_refuses_unless_app_env_is_development(app_env):
    with pytest.raises(Refused, match="APP_ENV"):
        issue_invitation_link(INVITEE, ADMIN, app_env=app_env, database_url=DEV_URL, session_factory=never_connect)


@pytest.mark.parametrize(
    "invitee, by",
    [
        ("rex@gmail.com", ADMIN),
        ("rex@example.com.evil.net", ADMIN),
        ("rex@sub.example.com", ADMIN),
        (INVITEE, "ada@acme.com"),
        (INVITEE, "ada@example.org"),
    ],
)
def test_both_addresses_must_be_synthetic(invitee, by):
    with pytest.raises(Refused, match="example.com"):
        issue_invitation_link(invitee, by, app_env="development", database_url=DEV_URL, session_factory=never_connect)


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite:///./careeros.db",
        "postgresql+psycopg://u:p@127.0.0.1:5436/careeros_rebuild_test",
        "postgresql+psycopg://u:p@127.0.0.1:5435/careeros_db",
        "postgresql+psycopg://u:p@db.example.net:5432/careeros_rebuild_dev",
    ],
)
def test_refuses_any_database_but_local_rebuild_dev(database_url):
    with pytest.raises(Refused):
        issue_invitation_link(
            INVITEE, ADMIN, app_env="development", database_url=database_url, session_factory=never_connect
        )


def test_failed_server_check_stops_before_any_write(test_db):
    admin(test_db, organization(test_db))

    def reject(db):
        raise Refused("not the dev server")

    with pytest.raises(Refused):
        issue(test_db, verify_server=reject)
    assert invitations(test_db) == 0


# --- The inviter must pass the company-administrator policy -------------


@pytest.mark.parametrize(
    "setup, message",
    [
        (lambda db: None, "does not exist"),
        (lambda db: admin(db, organization(db), active=False), "not active"),
        (lambda db: admin(db, organization(db), verified=False), "cannot invite"),
        (lambda db: admin(db, organization(db), role="recruiter"), "exactly one organisation"),
        (lambda db: admin(db, organization(db), status="pending"), "exactly one organisation"),
        (lambda db: admin(db, organization(db, approved=False)), "cannot invite"),
        (lambda db: admin(db, organization(db, active=False)), "cannot invite"),
    ],
    ids=[
        "no account",
        "suspended account",
        "unverified",
        "recruiter",
        "pending membership",
        "organisation not approved",
        "organisation suspended",
    ],
)
def test_inviter_must_be_an_authorised_company_admin(test_db, setup, message):
    setup(test_db)
    with pytest.raises(NotEligible, match=message):
        issue(test_db)
    assert invitations(test_db) == 0


def test_explicit_organisation_must_be_one_the_inviter_administers(test_db):
    admin(test_db, organization(test_db))
    other = organization(test_db, name="Other")
    test_db.commit()
    with pytest.raises(NotEligible, match="cannot invite"):
        issue(test_db, organization_id=other.id)
    assert invitations(test_db) == 0


def test_inviter_of_several_organisations_must_choose(test_db):
    first = organization(test_db, name="First")
    second = organization(test_db, name="Second")
    admin(test_db, first)
    admin(test_db, second)
    with pytest.raises(NotEligible, match="--organization-id"):
        issue(test_db)
    link = issue(test_db, organization_id=second.id)
    invitation = test_db.scalar(select(OrganizationInvitation))
    assert invitation.organization_id == second.id
    assert link.startswith(settings.FRONTEND_URL)


# --- The normal invitation rules apply ----------------------------------


def test_existing_member_is_refused(test_db):
    org = organization(test_db)
    admin(test_db, org)
    admin(test_db, org, email=INVITEE, role="recruiter")
    with pytest.raises(NotEligible, match="already an active member"):
        issue(test_db)
    assert invitations(test_db) == 0


def test_daily_limit_counts(test_db, monkeypatch):
    admin(test_db, organization(test_db))
    monkeypatch.setattr(settings, "INVITATIONS_PER_ORGANIZATION_PER_DAY", 1)
    issue(test_db, email="one@example.com")
    with pytest.raises(NotEligible, match="limit"):
        issue(test_db, email="two@example.com")


# --- The link works through the real endpoints --------------------------


def test_link_is_accepted_through_the_real_endpoints(test_db, client):
    org = organization(test_db)
    inviter = admin(test_db, org)

    link = issue(test_db)
    token = token_from(link)
    assert urlparse(link).path == "/invitations/accept"

    stored = test_db.scalar(select(OrganizationInvitation))
    assert stored.token_hash != token and token not in stored.token_hash

    lookup = client.post("/api/v1/invitations/lookup", json={"token": token}).json()
    assert (lookup["organization_name"], lookup["email"]) == ("Acme", INVITEE)
    accepted = client.post(
        "/api/v1/invitations/accept-new", json={"token": token, "full_name": "Rex", "password": PASSWORD}
    )
    assert accepted.status_code == 201

    membership = test_db.scalar(
        select(OrganizationMembership).join(User).where(User.email == INVITEE).execution_options(populate_existing=True)
    )
    assert (membership.organization_id, membership.role, membership.membership_status) == (
        org.id,
        "recruiter",
        "active",
    )

    created = test_db.scalar(select(AuditEvent).where(AuditEvent.action == "invitation.created"))
    assert created.actor_user_id == inviter.id


def test_a_new_link_replaces_the_open_one(test_db, client):
    admin(test_db, organization(test_db))
    first = token_from(issue(test_db))
    second = token_from(issue(test_db))

    assert client.post("/api/v1/invitations/lookup", json={"token": first}).status_code == 410
    assert client.post("/api/v1/invitations/lookup", json={"token": second}).status_code == 200
    actions = test_db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
    assert actions == ["invitation.created", "invitation.superseded", "invitation.created"]


# --- Command line ---------------------------------------------------------


@pytest.fixture
def command_line(monkeypatch, test_db):
    from app.core import database

    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "DATABASE_URL", DEV_URL)
    monkeypatch.setattr(database, "SessionLocal", lambda: nullcontext(test_db))
    monkeypatch.setattr(tool, "check_server_ready", accept_server)
    return monkeypatch


def test_main_prints_only_the_link_and_logs_nothing(command_line, test_db, capsys, caplog):
    admin(test_db, organization(test_db))
    caplog.set_level(logging.DEBUG)

    assert tool.main([INVITEE, "--by", ADMIN]) == tool.EXIT_OK

    output = capsys.readouterr()
    lines = output.out.splitlines()
    assert len(lines) == 1
    token = token_from(lines[0])
    assert token not in output.err
    assert token not in caplog.text
    details = test_db.scalars(select(AuditEvent.details)).all()
    assert all(token not in str(d) for d in details)


def test_main_refuses_in_production(command_line, test_db, capsys):
    command_line.setattr(settings, "APP_ENV", "production")
    admin(test_db, organization(test_db))
    assert tool.main([INVITEE, "--by", ADMIN]) == tool.EXIT_REFUSED
    assert "Refusing" in capsys.readouterr().err
    assert invitations(test_db) == 0


def test_main_reports_ineligible_inviters(command_line, capsys):
    assert tool.main([INVITEE, "--by", ADMIN]) == tool.EXIT_NOT_ELIGIBLE
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("argv", [[], [INVITEE], ["--by", ADMIN], [INVITEE, "--by", ADMIN, "--organization-id", "x"]])
def test_main_needs_an_address_and_an_inviter(argv, capsys):
    assert tool.main(argv) == tool.EXIT_REFUSED
    assert capsys.readouterr().out == ""
