"""The least-privilege application role (deploy/neon-app-role.sql), tested
end to end on a throwaway database (Phase 3, P3).

Setup, as the test server's superuser: two throwaway roles (an owner and
an application role, random passwords held only in memory), a scratch
database owned by the owner, and the pgvector extension (on Neon it is
available to the owner; here only a superuser may create it). Then, as
the owner: every migration to head, and the role script. The owner may
create roles but is no superuser, like neondb_owner on Neon. Then, as the
application role: what it may and may not do.

Teardown drops the database and both roles. Never touches the shared
test database's schema, the development database or any other database.
Opt-in through TEST_DATABASE_URL; skipped unless its role is a superuser.
"""

import secrets
from pathlib import Path

import pytest
from alembic import command
from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import settings
from scripts import database_role, release_migrate
from test_processing_postgres import TEST_DATABASE_URL, run_alembic

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

ROLE_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "neon-app-role.sql"
SCRATCH_DB = "careeros_roles_scratch_test"
OWNER = "careeros_roles_test_owner"
APP = "careeros_roles_test_app"
CREATED = "careeros_roles_test_new"
AUDIT_TABLES = ("audit_events", "candidate_access_audit_events", "job_application_approvals", "job_application_events")
INSUFFICIENT_PRIVILEGE = "42501"


def url_for(user, password, database):
    return make_url(TEST_DATABASE_URL).set(username=user, password=password, database=database)


@pytest.fixture(scope="module")
def roles():
    admin = create_engine(TEST_DATABASE_URL, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar():
            pytest.skip("the TEST_DATABASE_URL role is not a superuser; it cannot create throwaway roles")
        for role in (OWNER, APP, CREATED):
            if conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar():
                pytest.fail(f"role {role} already exists: a previous run did not clean up; drop it by hand")
    owner_password, app_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    def teardown():
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
            for role in (CREATED, APP, OWNER):
                conn.execute(text(f"DROP ROLE IF EXISTS {role}"))
        admin.dispose()

    try:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
            # Passwords are quoted by psycopg on the raw connection, so no
            # SQLAlchemy error message can echo them.
            raw = conn.connection.driver_connection
            for role, password in ((OWNER, owner_password), (APP, app_password)):
                raw.execute(
                    sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
            conn.execute(text(f"ALTER ROLE {OWNER} CREATEROLE"))
            conn.execute(text(f"CREATE DATABASE {SCRATCH_DB} OWNER {OWNER}"))
        scratch_admin = create_engine(
            make_url(TEST_DATABASE_URL).set(database=SCRATCH_DB), poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )
        with scratch_admin.connect() as conn:
            conn.execute(text(f"CREATE SCHEMA extensions AUTHORIZATION {OWNER}"))
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions"))
        scratch_admin.dispose()

        owner_engine = create_engine(url_for(OWNER, owner_password, SCRATCH_DB), poolclass=NullPool)
        run_alembic(owner_engine, command.upgrade, "head")
        script = ROLE_SCRIPT.read_text(encoding="utf-8").replace("careeros_app", APP)
        with owner_engine.begin() as conn:
            conn.connection.driver_connection.execute(script)
        app_engine = create_engine(url_for(APP, app_password, SCRATCH_DB), poolclass=NullPool)
        yield {"owner": owner_engine, "app": app_engine, "admin": admin}
        app_engine.dispose()
        owner_engine.dispose()
    finally:
        teardown()


def attempt(engine, statement, **params):
    """One statement in a transaction that is always rolled back."""
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(text(statement), params)
        except DBAPIError as error:
            transaction.rollback()
            return error
        transaction.rollback()
    return None


def denied(engine, statement, **params):
    error = attempt(engine, statement, **params)
    assert error is not None, f"allowed: {statement}"
    assert error.orig.sqlstate == INSUFFICIENT_PRIVILEGE, str(error.orig)


# --- Privileges --------------------------------------------------------------------------


def test_the_application_role_is_not_privileged(roles):
    with roles["app"].connect() as conn:
        row = conn.execute(
            text("SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
        owns = conn.execute(
            text(
                "SELECT count(*) FROM pg_class WHERE relowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
            )
        ).scalar()
    assert tuple(row) == (False, False, False, False)
    assert owns == 0


def test_audit_tables_are_insert_and_select_only(roles):
    with roles["app"].connect() as conn:
        grants = dict(
            conn.execute(
                text(
                    "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) "
                    "FROM information_schema.role_table_grants WHERE grantee = current_user "
                    "AND table_name = ANY(:tables) GROUP BY table_name"
                ),
                {"tables": list(AUDIT_TABLES) + ["alembic_version"]},
            ).all()
        )
    assert grants == {**{table: "INSERT,SELECT" for table in AUDIT_TABLES}, "alembic_version": "SELECT"}


def test_every_guarded_table_is_covered_by_the_script(roles):
    """A guarded table added by a later migration is restricted too."""
    with roles["owner"].connect() as conn:
        guarded = set(
            conn.execute(
                text(
                    "SELECT DISTINCT c.relname FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
                    "JOIN pg_class c ON c.oid = t.tgrelid WHERE NOT t.tgisinternal "
                    "AND (p.proname LIKE 'guard\\_%' OR p.proname = 'refuse_audit_truncate')"
                )
            ).scalars()
        )
    assert guarded == set(AUDIT_TABLES)


def test_no_table_allows_truncate_trigger_or_references(roles):
    with roles["app"].connect() as conn:
        risky = conn.execute(
            text(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = current_user AND privilege_type IN ('TRUNCATE', 'TRIGGER', 'REFERENCES')"
            )
        ).all()
    assert risky == []


# --- The application role cannot change audit history ---------------------------------


@pytest.mark.parametrize("table", AUDIT_TABLES)
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {table} SET id = id",
        "DELETE FROM {table}",
        "TRUNCATE {table}",
        "ALTER TABLE {table} DISABLE TRIGGER ALL",
        "ALTER TABLE {table} OWNER TO CURRENT_USER",
        "DROP TABLE {table}",
    ],
)
def test_application_role_cannot_change_audit_history(roles, table, statement):
    denied(roles["app"], statement.format(table=table))


def test_application_role_cannot_skip_triggers(roles):
    denied(roles["app"], "SET session_replication_role = replica")


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE public.not_allowed (id int)",
        "CREATE TEMPORARY TABLE not_allowed (id int)",
        "CREATE SCHEMA not_allowed",
        "CREATE FUNCTION public.not_allowed() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "UPDATE alembic_version SET version_num = version_num",
        "DELETE FROM alembic_version",
    ],
)
def test_application_role_cannot_change_the_schema(roles, statement):
    denied(roles["app"], statement)


# --- Ordinary work still works, including cascades ------------------------------------


def test_application_role_can_append_audit_events(roles):
    from app.services import audit

    with sessionmaker(bind=roles["app"])() as db:
        audit.record(db, "user.sessions_revoked", actor_user_id=None, details={"count": 1})
        db.flush()
        db.rollback()


def test_application_role_runs_the_throttles(roles):
    """The sign-in and registration throttles delete expired rows: an
    ordinary table, so allowed."""
    from app.services.auth import login_throttle, rate_limits, registration_throttle

    with sessionmaker(bind=roles["app"])() as db:
        rate_limits.give_back(db, rate_limits.take(db, [rate_limits.Limit("s", "k", 1)]))
        db.commit()
        login_throttle.record(db, "a" * 64, None, "failure")
        db.commit()
        registration_throttle.check_and_record(db, None)
        db.execute(text("DELETE FROM login_attempts"))
        db.execute(text("DELETE FROM registration_attempts"))
        db.commit()


def test_application_role_counts_ai_spending(roles, monkeypatch):
    from app.integrations import ai_budget

    monkeypatch.setattr(ai_budget, "SessionLocal", sessionmaker(bind=roles["app"]))
    row = ai_budget.reserve("test", "gpt-6-luna", 1000, 100)
    ai_budget.settle(row, "gpt-6-luna", 10, 10)
    with sessionmaker(bind=roles["app"])() as db:
        assert db.scalar(text("SELECT actual_microusd FROM ai_spend_events")) == 7


def test_cascades_run_as_the_owner_and_keep_the_audit_history(roles):
    """Deleting an application as the application role: approvals go
    (their guard allows the cascade), events stay with application_id
    NULL. Deleting a candidate nulls the consent history's reference."""
    from test_audit_integrity_postgres import build

    with roles["app"].connect() as conn:
        transaction = conn.begin()
        ids = build(conn)
        conn.execute(
            text(
                "INSERT INTO candidate_access_audit_events (candidate_id, candidate_id_snapshot, organization_id, "
                "organization_id_snapshot, actor_user_id, actor_user_id_snapshot, event_type, new_status) "
                "VALUES (:c, :c, :o, :o, :u, :u, 'requested', 'pending')"
            ),
            {"c": ids["cand"], "o": ids["org"], "u": ids["ctrl_user"]},
        )
        conn.execute(text("DELETE FROM job_applications WHERE id = :a"), {"a": ids["app"]})
        approvals = conn.execute(
            text("SELECT count(*) FROM job_application_approvals WHERE id IN (:x, :y)"),
            {"x": ids["appr_old"], "y": ids["appr_cur"]},
        ).scalar()
        events = conn.execute(
            text("SELECT application_id, application_id_snapshot FROM job_application_events WHERE id IN (:x, :y)"),
            {"x": ids["ev1"], "y": ids["ev2"]},
        ).all()
        conn.execute(text("DELETE FROM candidate_job_matches WHERE candidate_id = :c"), {"c": ids["cand"]})
        conn.execute(text("DELETE FROM candidates WHERE id = :c"), {"c": ids["cand"]})
        consent = conn.execute(
            text("SELECT candidate_id, candidate_id_snapshot FROM candidate_access_audit_events")
        ).all()
        transaction.rollback()
    assert approvals == 0
    assert events == [(None, ids["app"]), (None, ids["app"])]
    assert consent == [(None, ids["cand"])]


def test_a_complete_account_erasure_runs_as_the_application_role(roles, monkeypatch, erasure_ledger_of_its_own):
    """The unattended purge (app/main.py) uses this role, never the owner."""
    from datetime import datetime, timedelta, timezone

    from app.models import AccountDeletionRequest, AuditEvent, Candidate, CVDocument, JobDescription, User, UserRole
    from app.models.organization import Organization
    from app.models.registration_invitation import RegistrationInvitation
    from app.models.second_factor import SecondFactorRecoveryCode, UserSecondFactor
    from app.services import account_deletion, audit

    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    factory = sessionmaker(bind=roles["app"])
    now = datetime.now(timezone.utc)
    with factory() as db:
        user = User(email="erase.me@example.com", hashed_password="x", is_active=True, is_verified=True)
        db.add(user)
        db.flush()
        candidate = Candidate(user_id=user.id, full_name="Erase Me", email=user.email)
        db.add_all([candidate, UserRole(user_id=user.id, role="job_seeker")])
        db.flush()
        db.add_all(
            [
                CVDocument(
                    candidate_id=candidate.id, original_filename="a.pdf", stored_filename="a.pdf",
                    file_path="storage/cvs/none.pdf", file_type="pdf", file_size=1, processing_status="processed",
                ),
                UserSecondFactor(user_id=user.id, salt="s", created_at=now),
                SecondFactorRecoveryCode(user_id=user.id, code_hash="h" * 64),
                RegistrationInvitation(
                    email=user.email, kind="candidate", token_hash="t" * 64, created_at=now, expires_at=now,
                ),
                AccountDeletionRequest(
                    user_id=user.id, user_id_snapshot=user.id, status="scheduled",
                    requested_at=now - timedelta(days=31), scheduled_for=now - timedelta(days=1),
                ),
            ]
        )  # fmt: skip
        audit.record(db, "user.privacy_notice_accepted", actor_user_id=user.id, subject_user_id=user.id)
        db.commit()
        user_id = user.id
        # Other records past their period go in the same pass.
        organization = Organization(name="Old Org", company_email="old@example.org", is_active=True, is_verified=True)
        db.add(organization)
        db.flush()
        for title, archived in (("gone", now - timedelta(days=800)), ("kept", now)):
            job = JobDescription(
                organization_id=organization.id, job_title=title, original_description="x",
                visibility_status="archived", processing_status="processed",
            )  # fmt: skip
            db.add(job)
            db.flush()
            audit.record(
                db, "job.archived", organization_id=organization.id,
                details={"job_description_id": job.id}, now=archived,
            )  # fmt: skip
        db.commit()

    result = account_deletion.run_purge_pass(session_factory=factory)
    assert (result.completed, result.errors) == (1, 0)
    assert erasure_ledger_of_its_own.exists()
    with factory() as db:
        assert [job.job_title for job in db.query(JobDescription)] == ["kept"]
        assert db.get(User, user_id).email.startswith("deleted-user-")
        for model in (Candidate, CVDocument, UserSecondFactor, SecondFactorRecoveryCode):
            assert db.query(model).count() == 0, model
        actions = {e.action for e in db.query(AuditEvent).filter(AuditEvent.subject_user_id == user_id)}
        assert actions >= {"user.privacy_notice_accepted", "user.deletion_completed"}


def test_the_script_can_be_run_again(roles):
    script = ROLE_SCRIPT.read_text(encoding="utf-8").replace("careeros_app", APP)
    with roles["owner"].begin() as conn:
        conn.connection.driver_connection.execute(script)
    test_audit_tables_are_insert_and_select_only(roles)


def test_the_script_holds_no_credential_and_creates_no_role():
    """Roles and passwords are created by the operator, never in the script."""
    code = "\n".join(
        line
        for line in ROLE_SCRIPT.read_text(encoding="utf-8").upper().splitlines()
        if not line.lstrip().startswith("--")
    )
    assert "PASSWORD" not in code
    assert "CREATE ROLE" not in code and "ALTER ROLE" not in code
    assert "SUPERUSER" not in code


# --- scripts/database_role.py: effective privileges ------------------------------------


def role_problems(engine):
    with engine.connect() as conn:
        return database_role.problems(conn)


def apply_script(roles):
    with roles["owner"].begin() as conn:
        database_role.apply_privileges(conn, APP)


def test_the_check_accepts_the_restricted_role(roles):
    assert role_problems(roles["app"]) == []


def test_the_check_rejects_the_owner(roles):
    found = role_problems(roles["owner"])
    assert "owns database objects" in found
    assert "audit_events: must not have UPDATE" in found


def test_a_role_with_inherited_write_access_is_found_and_refused(roles):
    """What Neon gives a role created in its console. The direct grants
    still look right; the effective privileges are not."""
    with roles["admin"].connect() as conn:
        conn.execute(text(f"GRANT pg_write_all_data TO {APP}"))
    try:
        test_audit_tables_are_insert_and_select_only(roles)
        found = role_problems(roles["app"])
        assert "belongs to the role pg_write_all_data" in found
        assert {f"{table}: must not have UPDATE" for table in AUDIT_TABLES} <= set(found)
        with pytest.raises(Exception, match="belongs to another role"):
            apply_script(roles)
    finally:
        with roles["admin"].connect() as conn:
            conn.execute(text(f"REVOKE pg_write_all_data FROM {APP}"))
    assert role_problems(roles["app"]) == []


@pytest.mark.parametrize("attribute", ["CREATEROLE", "CREATEDB", "BYPASSRLS", "SUPERUSER", "REPLICATION"])
def test_a_role_with_special_attributes_is_found_and_refused(roles, attribute):
    with roles["admin"].connect() as conn:
        conn.execute(text(f"ALTER ROLE {APP} {attribute}"))
    try:
        assert any(p.startswith("has the attribute") for p in role_problems(roles["app"]))
        with pytest.raises(Exception, match="special attributes"):
            apply_script(roles)
    finally:
        with roles["admin"].connect() as conn:
            conn.execute(text(f"ALTER ROLE {APP} NO{attribute}"))


def test_the_check_finds_missing_privileges_and_switched_off_guards(roles):
    with roles["owner"].begin() as conn:
        conn.execute(text(f"REVOKE DELETE ON saved_jobs FROM {APP}"))
        conn.execute(text(f"GRANT UPDATE (id) ON audit_events TO {APP}"))
        conn.execute(text("ALTER TABLE job_application_events DISABLE TRIGGER guard_job_application_events"))
    try:
        assert set(role_problems(roles["app"])) == {
            "saved_jobs: needs DELETE",
            "audit_events: must not have UPDATE",
            "job_application_events: a trigger is switched off",
        }
    finally:
        with roles["owner"].begin() as conn:
            conn.execute(text("ALTER TABLE job_application_events ENABLE TRIGGER guard_job_application_events"))
        apply_script(roles)
    assert role_problems(roles["app"]) == []


# --- The release step protects audit tables added later -------------------------------


def test_the_release_step_restricts_a_new_audit_table(roles, monkeypatch, capsys):
    url = roles["owner"].url.render_as_string(hide_password=False)
    with roles["owner"].begin() as conn:
        conn.execute(text("CREATE TABLE later_audit (id int)"))
        conn.execute(
            text(
                "CREATE TRIGGER guard_later BEFORE UPDATE OR DELETE ON later_audit "
                "FOR EACH ROW EXECUTE FUNCTION refuse_audit_change()"
            )
        )
    try:
        assert "later_audit: must not have DELETE" in role_problems(roles["app"])
        assert release_migrate.restrict_application_role(url) is True
        assert "not in use" in capsys.readouterr().out
        monkeypatch.setattr(database_role, "ROLE", APP)
        assert release_migrate.restrict_application_role(url) is True
        assert "privileges applied" in capsys.readouterr().out
        denied(roles["app"], "DELETE FROM later_audit")
        assert role_problems(roles["app"]) == []
    finally:
        with roles["owner"].begin() as conn:
            conn.execute(text("DROP TABLE later_audit"))


def test_the_release_stops_when_privileges_cannot_be_applied(roles, monkeypatch, capsys):
    monkeypatch.setattr(database_role, "ROLE", APP)
    monkeypatch.setattr(database_role, "ROLE_SCRIPT", ROLE_SCRIPT.with_name("missing.sql"))
    url = roles["owner"].url.render_as_string(hide_password=False)
    assert release_migrate.restrict_application_role(url) is False
    output = capsys.readouterr().out
    assert "could not be applied" in output and roles["owner"].url.password not in output


# --- Creating the role --------------------------------------------------------------------


def test_create_makes_a_restricted_role_and_keeps_the_password_off_screen(roles, monkeypatch, capsys):
    owner_url = roles["owner"].url.render_as_string(hide_password=False)
    monkeypatch.setattr(database_role, "ROLE", CREATED)
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", owner_url)
    monkeypatch.setattr(settings, "DATABASE_URL", owner_url)

    def create(*options):
        code = database_role.main(["create", *options])
        captured = capsys.readouterr()
        return code, captured.out.strip(), captured.err

    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    code, out, err = create()
    assert (code, out) == (1, "") and "keeps it off screen" in err
    monkeypatch.setattr("sys.stdout.isatty", lambda: False, raising=False)

    code, out, err = create("--new-password")
    assert (code, out) == (1, "") and "does not exist" in err

    code, out, err = create()
    assert code == 0, err
    assert out.startswith("DATABASE_URL=postgresql+psycopg://") and "\n" not in out
    first = make_url(out.removeprefix("DATABASE_URL="))
    assert first.username == CREATED and first.password not in err
    engine = create_engine(first, poolclass=NullPool)
    assert role_problems(engine) == []

    code, out, err = create()
    assert (code, out) == (1, "") and "already exists" in err

    code, out, err = create("--new-password")
    assert code == 0, err
    second = make_url(out.removeprefix("DATABASE_URL="))
    assert second.password != first.password
    assert role_problems(create_engine(second, poolclass=NullPool)) == []
    with pytest.raises(DBAPIError):
        engine.connect()


def test_check_reports_by_exit_code_without_connection_details(roles, monkeypatch, capsys):
    for engine, expected in ((roles["app"], 0), (roles["owner"], 1)):
        monkeypatch.setattr(settings, "DATABASE_URL", engine.url.render_as_string(hide_password=False))
        assert database_role.main(["check"]) == expected
        captured = capsys.readouterr()
        assert engine.url.password not in captured.out + captured.err
    monkeypatch.setattr(settings, "DATABASE_URL", roles["app"].url.set(password="wrong").render_as_string(False))
    assert database_role.main(["check"]) == 1
    assert "failed: OperationalError" in capsys.readouterr().err
