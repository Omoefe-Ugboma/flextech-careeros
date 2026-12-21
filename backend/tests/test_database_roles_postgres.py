"""The least-privilege application role (deploy/neon-app-role.sql), tested
end to end on a throwaway database (Phase 3, P3).

Setup, as the test server's superuser: two throwaway roles (an owner and
an application role, random passwords held only in memory), a scratch
database owned by the owner, and the pgvector extension (on Neon it is
available to the owner; here only a superuser may create it). Then, as
the owner: every migration to head, and the role script. Then, as the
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

from test_processing_postgres import TEST_DATABASE_URL, run_alembic

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

ROLE_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "neon-app-role.sql"
SCRATCH_DB = "careeros_roles_scratch_test"
OWNER = "careeros_roles_test_owner"
APP = "careeros_roles_test_app"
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
        for role in (OWNER, APP):
            if conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar():
                pytest.fail(f"role {role} already exists: a previous run did not clean up; drop it by hand")
    owner_password, app_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    def teardown():
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DB} WITH (FORCE)"))
            for role in (APP, OWNER):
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
        yield {"owner": owner_engine, "app": app_engine}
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
    from app.services.auth import login_throttle, registration_throttle

    with sessionmaker(bind=roles["app"])() as db:
        login_throttle.record(db, "a" * 64, None, "failure")
        db.commit()
        registration_throttle.check_and_record(db, None)
        db.execute(text("DELETE FROM login_attempts"))
        db.execute(text("DELETE FROM registration_attempts"))
        db.commit()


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
