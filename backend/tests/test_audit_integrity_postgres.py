"""
Phase 3.8: approval and audit integrity on PostgreSQL.

Opt-in through TEST_DATABASE_URL; the harness imported from
test_processing_postgres refuses any database that isn't a PostgreSQL
*_test database other than the development one.

Milestone 1 covers the test clean-up (plan revision 5, §4): every test
starts on schema public freshly rebuilt by the migrations, behind
fail-closed prerequisite checks, and nothing is truncated. Only
synthetic data is used.
"""

import re

import pytest
from sqlalchemy import event, func, select, text

import pg_cleanup
from app.models.user import User

# The safety-checked PostgreSQL harness (fixtures included).
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    _BASELINES,
    assert_safe_test_database,
    migration_head,
    pg,
    pg_engine,
    rebuild_test_schema,
)


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]


def capture_statements(engine):
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    return statements, lambda: event.remove(engine, "before_cursor_execute", record)


def add_user(SessionFactory, email):
    with SessionFactory() as db:
        user = User(email=email, hashed_password="not-a-real-hash", is_active=True, is_verified=True)
        db.add(user)
        db.commit()
        return user.id


# --- AC-17: no TRUNCATE; every test starts on a fresh, migrated schema --------


def test_cleanup_never_truncates_and_starts_from_a_fresh_schema(pg, pg_engine):
    add_user(pg, "first@example.com")
    add_user(pg, "second@example.com")

    statements, stop = capture_statements(pg_engine)
    try:
        rebuild_test_schema(pg_engine)
    finally:
        stop()

    assert statements, "the clean-up issued no statements"
    assert not [s for s in statements if re.match(r"(?i)^TRUNCATE\b", s)]
    # The clean-up never touches extensions. The only extension statement
    # in a rebuild is migration c4e7a1b9d2f5's idempotent creation of
    # pgvector in its own schema (a no-op once installed); nothing may
    # drop, alter or move an extension.
    extension_statements = [s for s in statements if re.search(r"(?i)\bEXTENSION\b", s)]
    assert extension_statements in ([], ["CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions"])
    assert not [s for s in statements if re.match(r"(?i)^(CREATE|ALTER|DROP)\s+(ROLE|USER|GROUP)\b", s)]
    assert not [s for s in statements if re.search(r"(?i)\bsession_replication_role\b", s)]
    assert not [s for s in statements if re.search(r"(?i)\b(DISABLE|ENABLE)\s+TRIGGER\b", s)]
    assert not [s for s in statements if re.match(r"(?i)^ALTER\s+(DATABASE|SYSTEM)\b", s)]
    # The only privilege statements are those that give the recreated
    # schema public exactly its baseline privileges back: none when it had
    # default privileges (NULL ACL), the baseline grants when it had an
    # explicit ACL, as every database created on PostgreSQL 15+ does.
    baseline = _BASELINES[assert_safe_test_database(TEST_DATABASE_URL)]
    # Migration c4e7a1b9d2f5 also grants USAGE on schema "extensions"
    # (idempotent): that one statement is expected, and nothing else.
    migration_grant = "GRANT USAGE ON SCHEMA extensions TO PUBLIC"
    all_privilege_statements = [s for s in statements if re.match(r"(?i)^(GRANT|REVOKE)\b", s)]
    assert all_privilege_statements.count(migration_grant) <= 1
    privilege_statements = [s for s in all_privilege_statements if s != migration_grant]
    assert privilege_statements == pg_cleanup.restore_statements(baseline)[1:]
    assert not [s for s in privilege_statements if not re.search(r"(?i)\bON SCHEMA public\b", s)]
    with pg_engine.connect() as connection:
        after = pg_cleanup.read_inventory(connection)
    assert (after.public_owner, after.public_acl) == (baseline.public_owner, baseline.public_acl)

    destructive = [s for s in statements if re.match(r"(?i)^(DROP|CREATE|ALTER)\b", s)]
    assert destructive[:3] == [
        "DROP SCHEMA public CASCADE",
        "CREATE SCHEMA public",
        f'ALTER SCHEMA public OWNER TO "{_BASELINES[assert_safe_test_database(TEST_DATABASE_URL)].public_owner}"',
    ]
    # Every read-only check ran before the drop.
    drop = statements.index("DROP SCHEMA public CASCADE")
    checks = {" ".join(sql.split()) for sql in pg_cleanup.QUERIES.values()}
    assert checks <= set(statements[:drop])

    with pg() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == migration_head()

    # Identity sequences restart, as RESTART IDENTITY did.
    assert add_user(pg, "again@example.com") == 1


# --- AC-33 / AC-34: prerequisites preserved across repeated rebuilds ------------


def test_three_rebuilds_in_a_row_preserve_the_prerequisites(pg_engine):
    database = assert_safe_test_database(TEST_DATABASE_URL)
    baseline = _BASELINES[database]

    for _ in range(3):
        rebuild_test_schema(pg_engine)

        with pg_engine.connect() as connection:
            inventory = pg_cleanup.read_inventory(connection)
            assert pg_cleanup.baseline_differences(baseline, inventory) == []
            assert pg_cleanup.check_prerequisites(inventory) == []

            # plpgsql is installed where it was, and runs.
            assert ("plpgsql", "1.0", "pg_catalog") in inventory.extensions
            connection.execute(text("DO $$ BEGIN PERFORM 1; END $$"))

            # pgvector (migration c4e7a1b9d2f5): installed in schema
            # "extensions" at the available version, unchanged by rebuilds.
            assert inventory.vector == baseline.vector
            assert inventory.vector is not None and inventory.vector[1] == inventory.vector[0]
            assert ("vector", inventory.vector[1], "extensions") in inventory.extensions

            assert (inventory.public_owner, inventory.public_acl) == (
                baseline.public_owner,
                baseline.public_acl,
            )
            assert inventory.extensions == baseline.extensions
            assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == migration_head()


# =====================================================================
# Milestones 2 and 3: the guards, deletion behaviour, the migration
# =====================================================================

import importlib.util  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.operations import Operations  # noqa: E402
from alembic.runtime.migration import MigrationContext  # noqa: E402
from sqlalchemy import (  # noqa: E402
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    Integer,
    Numeric,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    insert,
    inspect,
    update,
)
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.database import Base  # noqa: E402
from test_processing_postgres import BACKEND_DIR, alembic_config, run_alembic  # noqa: E402


PRE_AUDIT_REVISION = "e7a99196dc73"
AUDIT_REVISION = "3f8a1c2d9b47"
A, E = "job_application_approvals", "job_application_events"
# The models describe the schema at head. Tests that work below head
# (the audit migration's own revision, or the revision before it) build
# and read rows through live_table(), which keeps only the columns the
# database actually has at that moment.
T = Base.metadata.tables
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
MARKER = "P38-SYNTHETIC-MARKER-7f3c"


def load_migration():
    path = os.path.join(BACKEND_DIR, "migrations", "versions", f"{AUDIT_REVISION}_audit_integrity.py")
    spec = importlib.util.spec_from_file_location("audit_integrity_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION = load_migration()


@pytest.fixture(scope="module", autouse=True)
def leave_the_schema_at_head(pg_engine):
    """Some tests end below head on purpose (forced rollbacks); rebuild afterwards."""
    yield
    rebuild_test_schema(pg_engine)


# --- synthetic data, built as in the Phase 3.8 experiment --------------------------

_counter = iter(range(1, 10_000_000))


def dummy(column):
    n, kind = next(_counter), column.type
    if isinstance(kind, Enum):
        return kind.enums[0]
    if isinstance(kind, (String, Text)):
        value = f"p38-{n}@example.com" if "email" in column.name else f"p38-{column.name}-{n}"
        limit = getattr(kind, "length", None)
        return value if not limit or len(value) <= limit else f"p{n}"[:limit]
    if isinstance(kind, Boolean):
        return False
    if isinstance(kind, Integer):
        return n
    if isinstance(kind, (Float, Numeric)):
        return 1
    if isinstance(kind, DateTime):
        return NOW
    if isinstance(kind, JSON):
        return {"p38": n}
    raise TypeError(f"no dummy value for {column}")


def live_table(conn, name):
    """The model's table, restricted to the columns the connected database
    has now. A later migration may have added columns that do not exist
    at the revision a test is working at; a column the database has but
    the models lack is an error, never silently ignored."""

    model = T[name]
    present = {column["name"] for column in inspect(conn).get_columns(name)}
    unknown = present - set(model.columns.keys())
    if unknown:
        raise RuntimeError(f"{name} has columns the models do not describe: {sorted(unknown)}")
    if present == set(model.columns.keys()):
        return model
    return Table(name, MetaData(), *[column._copy() for column in model.columns if column.name in present])


def add(conn, table, **values):
    tbl = live_table(conn, table)
    for column in tbl.columns:
        if column.name in values or column.primary_key or column.nullable:
            continue
        if column.default is not None or column.server_default is not None:
            continue
        if column.foreign_keys:
            raise RuntimeError(f"{table}.{column.name} must be given")
        values[column.name] = dummy(column)
    return conn.execute(insert(tbl).values(**values).returning(tbl.c.id)).scalar_one()


def build(conn):
    """One candidate's application with two approvals (one current), two
    events and a match, plus an unrelated control application."""

    ids = {"org": add(conn, "organizations")}
    for prefix in ("", "ctrl_"):
        u = ids[prefix + "user"] = add(conn, "users")
        c = ids[prefix + "cand"] = add(conn, "candidates", user_id=u)
        cv = ids[prefix + "cv"] = add(conn, "cv_documents", candidate_id=c)
        j = ids[prefix + "job"] = add(conn, "job_descriptions", organization_id=ids["org"])
        a = ids[prefix + "app"] = add(conn, "job_applications", candidate_id=c, cv_document_id=cv, job_description_id=j)
        refs = dict(application_id=a, actor_user_id=u, application_id_snapshot=a, actor_user_id_snapshot=u)
        ids[prefix + "appr_old"] = add(conn, A, **refs)
        ids[prefix + "appr_cur"] = add(conn, A, **refs)
        ids[prefix + "ev1"] = add(conn, E, **refs)
        ids[prefix + "ev2"] = add(conn, E, **refs)
        ids[prefix + "match"] = add(
            conn, "candidate_job_matches", candidate_id=c, cv_document_id=cv, job_description_id=j
        )
        applications = live_table(conn, "job_applications")
        conn.execute(
            update(applications).where(applications.c.id == a).values(current_approval_id=ids[prefix + "appr_cur"])
        )
    ids["spare_job"] = add(conn, "job_descriptions", organization_id=ids["org"])
    add(
        conn,
        "candidate_job_matches",
        candidate_id=ids["cand"],
        cv_document_id=ids["cv"],
        job_description_id=ids["spare_job"],
    )
    return ids


SNAPSHOT = {
    "app": "job_applications",
    "ctrl_app": "job_applications",
    "cand": "candidates",
    "cv": "cv_documents",
    "job": "job_descriptions",
    "user": "users",
    "match": "candidate_job_matches",
    "appr_old": A,
    "appr_cur": A,
    "ev1": E,
    "ev2": E,
    "ctrl_appr_old": A,
    "ctrl_appr_cur": A,
    "ctrl_ev1": E,
    "ctrl_ev2": E,
    "ctrl_user": "users",
    "ctrl_cand": "candidates",
    "ctrl_cv": "cv_documents",
    "ctrl_job": "job_descriptions",
    "ctrl_match": "candidate_job_matches",
}


def get_row(conn, table, row_id):
    tbl = live_table(conn, table)
    found = conn.execute(select(tbl).where(tbl.c.id == row_id)).mappings().first()
    return dict(found) if found else None


def snapshot(conn, ids):
    return {key: get_row(conn, table, ids[key]) for key, table in SNAPSHOT.items()}


def assert_after(before, after, gone=(), nulled=None):
    """Rows in ``gone`` are gone; every other row is identical except the ``nulled`` columns, which are NULL."""

    nulled = nulled or {}
    for key, old in before.items():
        new = after[key]
        if key in gone:
            assert new is None, f"{key} should have been deleted"
            continue
        assert new is not None, f"{key} should have been kept"
        columns = nulled.get(key, ())
        for column in columns:
            assert new[column] is None, f"{key}.{column} should be NULL"
        changed = sorted(c for c in old if c not in columns and old[c] != new[c])
        assert changed == [], f"{key} changed: {changed}"


@pytest.fixture
def world(pg, pg_engine):
    with pg_engine.begin() as conn:
        ids = build(conn)
    return ids


def sqlstate(error):
    return getattr(getattr(error, "orig", None), "sqlstate", None)


# ON DELETE RESTRICT: PostgreSQL 18 (production) reports restrict_violation,
# earlier versions foreign_key_violation. The refusal is the same.
RESTRICTED = {"23001", "23503"}


def assert_delete_refused(error, constraint):
    """Refused, and by this rule rather than any other."""
    assert sqlstate(error) in RESTRICTED
    assert error.orig.diag.constraint_name == constraint


def attempt(engine, *statements, **params):
    """Run statements in one transaction, always rolled back; return the error or None."""

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            for statement in statements:
                sql = text(statement) if isinstance(statement, str) else statement
                conn.execute(sql, {k: v for k, v in params.items() if f":{k}" in str(statement)})
        except DBAPIError as error:
            transaction.rollback()
            return error
        transaction.rollback()
    return None


def assert_refused(engine, *statements, reason="append-only", **params):
    error = attempt(engine, *statements, **params)
    assert error is not None, f"not refused: {statements}"
    assert reason in str(error.orig), str(error.orig)
    return error


# --- AC-1 to AC-8: deletion behaviour ----------------------------------------------

EVENTS_NULLED = {"ev1": ("application_id",), "ev2": ("application_id",)}
APPROVALS = ("appr_old", "appr_cur")


@pytest.mark.parametrize(
    "scenario, statement, gone, nulled",
    [
        (
            "AC-1/AC-2 delete the application",
            "DELETE FROM job_applications WHERE id = :app",
            ("app",) + APPROVALS,
            EVENTS_NULLED,
        ),
        (
            "AC-3 delete the candidate",
            "DELETE FROM candidates WHERE id = :cand",
            ("app", "cand", "cv", "match") + APPROVALS,
            EVENTS_NULLED,
        ),
        (
            "AC-4 delete the CV",
            "DELETE FROM cv_documents WHERE id = :cv",
            ("app", "cv", "match") + APPROVALS,
            EVENTS_NULLED,
        ),
        (
            "AC-6 delete the user",
            "DELETE FROM users WHERE id = :user",
            ("user",),
            {
                "appr_old": ("actor_user_id",),
                "appr_cur": ("actor_user_id",),
                "ev1": ("actor_user_id",),
                "ev2": ("actor_user_id",),
                "cand": ("user_id",),
            },
        ),
    ],
)
def test_deletion_behaviour(pg_engine, world, scenario, statement, gone, nulled):
    with pg_engine.begin() as conn:
        before = snapshot(conn, world)
        conn.execute(text(statement), {k: v for k, v in world.items() if f":{k}" in statement})
        after = snapshot(conn, world)

    # AC-8: the control application and its rows are unchanged (checked in assert_after).
    assert_after(before, after, gone, nulled)
    if "user" not in scenario:
        # AC-2: the events keep the deleted application's id in their snapshot.
        assert after["ev1"]["application_id_snapshot"] == world["app"]
        assert after["ev2"]["application_id_snapshot"] == world["app"]


def test_deleting_a_job_with_applications_is_refused(pg_engine, world):
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)
    error = attempt(pg_engine, "DELETE FROM job_descriptions WHERE id = :job", job=world["job"])
    assert_delete_refused(error, "job_applications_job_description_id_fkey")
    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))


def test_deleting_a_job_without_applications_deletes_its_matches(pg_engine, world):
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM job_descriptions WHERE id = :j"), {"j": world["spare_job"]})
        matches = conn.execute(
            text("SELECT count(*) FROM candidate_job_matches WHERE job_description_id = :j"), {"j": world["spare_job"]}
        ).scalar()
    assert matches == 0


def test_deleting_a_user_who_requested_candidate_access_is_refused(pg_engine, world):
    with pg_engine.begin() as conn:
        add(
            conn,
            "candidate_organization_access",
            organization_id=world["org"],
            candidate_id=world["ctrl_cand"],
            requested_by_user_id=world["user"],
        )
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)
    error = attempt(pg_engine, "DELETE FROM users WHERE id = :user", user=world["user"])
    assert_delete_refused(error, "candidate_organization_access_requested_by_user_id_fkey")
    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))


# --- AC-9 to AC-14: direct changes ---------------------------------------------------


def other_values(table, column, world):
    kind = T[table].c[column].type
    if column == "id":
        return [T[table].c.id + 1_000_000]
    if column == "application_id":
        return [None, world["ctrl_app"]]
    if column == "actor_user_id":
        return [None, world["ctrl_user"]]
    if isinstance(kind, Integer):
        return [T[table].c[column] + 1]
    if isinstance(kind, DateTime):
        return [NOW + timedelta(days=1)]
    if isinstance(kind, JSON):
        return [{"tampered": True}]
    if isinstance(kind, (String, Text)):
        return ["tampered"]
    return [None]


@pytest.mark.parametrize(
    "table, key, column", [(A, "appr_cur", c.name) for c in T[A].columns] + [(E, "ev1", c.name) for c in T[E].columns]
)
def test_update_of_each_column_is_refused(pg_engine, world, table, key, column):
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)
    for value in other_values(table, column, world):
        statement = update(T[table]).where(T[table].c.id == world[key]).values({column: value})
        assert_refused(pg_engine, statement)
    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))


def test_no_op_updates_are_refused(pg_engine, world):
    assert_refused(
        pg_engine, "UPDATE job_application_approvals SET content_hash = content_hash WHERE id = :i", i=world["appr_cur"]
    )
    assert_refused(pg_engine, "UPDATE job_application_events SET event_type = event_type WHERE id = :i", i=world["ev1"])


def test_direct_deletes_are_refused(pg_engine, world):
    with pg_engine.begin() as conn:
        orphan = add(
            conn,
            A,
            application_id=None,
            actor_user_id=world["user"],
            application_id_snapshot=999_999,
            actor_user_id_snapshot=world["user"],
        )
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)
        orphan_before = get_row(conn, A, orphan)

    assert_refused(pg_engine, "DELETE FROM job_application_approvals WHERE id = :i", i=world["appr_cur"])
    assert_refused(pg_engine, "DELETE FROM job_application_approvals WHERE id = :i", i=orphan)  # AC-11
    assert_refused(pg_engine, "DELETE FROM job_application_events WHERE id = :i", i=world["ev1"])  # AC-12
    assert_refused(pg_engine, "DELETE FROM job_application_events")
    assert_refused(pg_engine, "DELETE FROM job_application_approvals")

    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))
        assert get_row(conn, A, orphan) == orphan_before


def test_nulling_references_is_permitted_only_once_the_row_is_deleted(pg_engine, world):
    # AC-13 (D2): refused while the application / user exists...
    assert_refused(pg_engine, "UPDATE job_application_events SET application_id = NULL WHERE id = :i", i=world["ev1"])
    assert_refused(pg_engine, "UPDATE job_application_events SET actor_user_id = NULL WHERE id = :i", i=world["ev1"])
    assert_refused(
        pg_engine, "UPDATE job_application_approvals SET actor_user_id = NULL WHERE id = :i", i=world["appr_cur"]
    )
    assert_refused(
        pg_engine,
        "UPDATE job_application_approvals SET application_id = NULL WHERE application_id = :a",
        a=world["app"],
    )

    # ...and done by the foreign keys once the row is deleted.
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM job_applications WHERE id = :a"), {"a": world["app"]})
        assert get_row(conn, E, world["ev1"])["application_id"] is None
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": world["user"]})
        assert get_row(conn, E, world["ev1"])["actor_user_id"] is None


def test_bypass_attempts_are_refused(pg_engine, world):
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)

    # A delete issued from inside another table's trigger (pg_trigger_depth() = 2, like a cascade).
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE TABLE nested_delete_demo (approval_id integer)"))
        conn.execute(
            text(
                "CREATE FUNCTION nested_delete() RETURNS trigger LANGUAGE plpgsql AS $f$ "
                "BEGIN DELETE FROM job_application_approvals WHERE id = NEW.approval_id; RETURN NULL; END $f$"
            )
        )
        conn.execute(
            text(
                "CREATE TRIGGER nested_delete AFTER INSERT ON nested_delete_demo "
                "FOR EACH ROW EXECUTE FUNCTION nested_delete()"
            )
        )
    assert_refused(pg_engine, "INSERT INTO nested_delete_demo VALUES (:i)", i=world["appr_cur"])

    # A writable CTE that deletes the application and also alters its events.
    assert_refused(
        pg_engine,
        "WITH d AS (DELETE FROM job_applications WHERE id = :a RETURNING id) "
        "UPDATE job_application_events SET application_id = NULL, details = '{\"tampered\": true}' "
        "WHERE application_id = :a",
        a=world["app"],
    )
    # Changes after a deletion in the same transaction.
    assert_refused(
        pg_engine,
        "DELETE FROM job_applications WHERE id = :a",
        "UPDATE job_application_events SET event_type = 'tampered' WHERE application_id_snapshot = :a",
        a=world["app"],
    )
    assert_refused(
        pg_engine,
        "DELETE FROM users WHERE id = :u",
        "UPDATE job_application_approvals SET content_hash = 'tampered' WHERE actor_user_id_snapshot = :u",
        u=world["user"],
    )

    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))


# --- AC-16: TRUNCATE ------------------------------------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "TRUNCATE job_application_events",
        "TRUNCATE job_application_approvals",
        "TRUNCATE job_application_approvals CASCADE",
        "TRUNCATE job_applications CASCADE",
        "TRUNCATE users CASCADE",
    ],
)
def test_truncate_is_refused(pg_engine, world, statement):
    with pg_engine.connect() as conn:
        before = snapshot(conn, world)
    error = attempt(pg_engine, statement)
    assert error is not None, f"not refused: {statement}"
    if statement == "TRUNCATE job_application_approvals":
        # Refused before any trigger: other tables reference it (feature not supported, 0A000).
        assert sqlstate(error) == "0A000"
    else:
        assert "is append-only" in str(error.orig)
    with pg_engine.connect() as conn:
        assert_after(before, snapshot(conn, world))


def test_truncate_guard_names_the_table(pg_engine, world):
    error = attempt(pg_engine, "TRUNCATE job_application_events")
    assert "job_application_events is append-only" in str(error.orig)


# --- AC-18 / AC-34: the clean-up leaves the guards enabled and working --------------------


def test_guards_are_enabled_and_fire_after_every_rebuild(pg_engine):
    for _ in range(3):
        rebuild_test_schema(pg_engine)
        with pg_engine.connect() as conn:
            states = dict(
                conn.execute(
                    text(
                        "SELECT t.tgname, t.tgenabled::text FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                        "WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal"
                    )
                ).all()
            )
            replication_role = conn.execute(text("SHOW session_replication_role")).scalar()
        assert {name for name, _table in pg_cleanup.GUARD_TRIGGERS} <= set(states)
        assert all(states[name] == "O" for name, _table in pg_cleanup.GUARD_TRIGGERS)
        assert replication_role == "origin"
        with pg_engine.begin() as conn:
            ids = build(conn)
        assert_refused(
            pg_engine, "UPDATE job_application_approvals SET content_version = 9 WHERE id = :i", i=ids["appr_cur"]
        )


# --- migration: helpers ------------------------------------------------------------------


def foreign_key_rules(conn):
    rows = conn.execute(
        text(
            "SELECT conname, confdeltype::text FROM pg_constraint WHERE conname IN "
            "('job_application_approvals_application_id_fkey', 'job_applications_job_description_id_fkey')"
        )
    ).all()
    return dict(rows)


def guard_objects(conn):
    functions = {
        r[0]
        for r in conn.execute(
            text(
                "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
                "AND proname IN ('guard_job_application_approvals', 'guard_job_application_events', 'refuse_audit_truncate')"
            )
        )
    }
    triggers = {
        r[0]
        for r in conn.execute(
            text(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal"
            )
        )
    }
    return functions, triggers


def revision_of(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def all_approvals(conn):
    """Every approval, with approved_content as stored text (compared in memory, never printed)."""
    rows = (
        conn.execute(
            text(
                "SELECT id, application_id, actor_user_id, application_id_snapshot, actor_user_id_snapshot, "
                "content_version, approved_content::text AS approved_content, content_hash, approved_at "
                "FROM job_application_approvals ORDER BY id"
            )
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def all_rows(conn, table):
    tbl = live_table(conn, table)
    return [dict(r) for r in conn.execute(select(tbl).order_by(tbl.c.id)).mappings().all()]


ORPHAN_CONTENTS = [
    {"cover_letter": f"Line one | {MARKER}\nLine two – café", "n": 1},
    {"cover_letter": f"{MARKER} second | orphan\n", "items": ["é", "|", "\n"]},
]


@pytest.fixture
def pre_audit_schema(pg, pg_engine):
    """A populated schema at e7a99196dc73 with two legacy orphans made the old way."""

    run_alembic(pg_engine, command.downgrade, PRE_AUDIT_REVISION)
    with pg_engine.begin() as conn:
        ids = build(conn)
        orphan_ids, orphan_users = [], []
        for content in ORPHAN_CONTENTS:
            u = add(conn, "users")
            c = add(conn, "candidates", user_id=u)
            cv = add(conn, "cv_documents", candidate_id=c)
            j = add(conn, "job_descriptions", organization_id=ids["org"])
            a = add(conn, "job_applications", candidate_id=c, cv_document_id=cv, job_description_id=j)
            orphan_ids.append(
                add(
                    conn,
                    A,
                    application_id=a,
                    actor_user_id=u,
                    application_id_snapshot=a,
                    actor_user_id_snapshot=u,
                    approved_content=content,
                    content_hash="c" * 64,
                )
            )
            orphan_users.append(u)
            # The old way: deleting the application under ON DELETE SET NULL.
            conn.execute(text("DELETE FROM job_applications WHERE id = :a"), {"a": a})
        ids["orphans"], ids["orphan_users"] = orphan_ids, orphan_users
    with pg_engine.connect() as conn:
        assert [get_row(conn, A, o)["application_id"] for o in orphan_ids] == [None, None]
    return ids


class MigrationHook(logging.Handler):
    """Runs a callback when the migration logs its orphan baseline or its post-check.

    Alembic reloads the migration module on every run, so a monkeypatched
    copy would never be called. The hook is the migration's own log record
    instead: "before" is emitted after the locks and the baseline and before
    the foreign keys change (plan section 6, between steps 4 and 5); "after"
    just before the comparison. Callbacks run on the migration's own
    connection; exceptions are recorded, because logging swallows them."""

    def __init__(self, before=None, after=None):
        super().__init__(logging.INFO)
        self.callbacks = {"before": before, "after": after}
        self.errors = []
        self.connection = None

    def emit(self, record):
        message = record.getMessage()
        stage = "before" if " before:" in message else "after" if " after:" in message else None
        callback = self.callbacks.get(stage)
        if callback:
            try:
                callback()
            except Exception as error:  # noqa: BLE001
                self.errors.append(error)


def upgrade_with_hook(engine, hook):
    logger = logging.getLogger("alembic.audit_integrity")
    previous = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(hook)
    try:
        with engine.begin() as connection:
            hook.connection = connection
            command.upgrade(alembic_config(connection), AUDIT_REVISION)
    finally:
        logger.removeHandler(hook)
        logger.setLevel(previous)


# --- AC-19 / AC-20 / AC-32: legacy orphans preserved and immutable --------------------------


def test_upgrade_preserves_legacy_orphans_exactly(pg_engine, pre_audit_schema, caplog):
    caplog.set_level(logging.INFO, logger="alembic.audit_integrity")
    with pg_engine.connect() as conn:
        snapshot_before = MIGRATION.orphan_snapshot(conn, "public")
        approvals_before = all_approvals(conn)

    run_alembic(pg_engine, command.upgrade, AUDIT_REVISION)

    with pg_engine.connect() as conn:
        snapshot_after = MIGRATION.orphan_snapshot(conn, "public")
        approvals_after = all_approvals(conn)
    assert snapshot_before[0] == 2
    assert snapshot_after == snapshot_before
    assert approvals_after == approvals_before  # every column, approved_content text included
    assert revision_of(pg_engine) == AUDIT_REVISION

    # AC-32: only counts and checksums are logged, never content.
    logged = [r.getMessage() for r in caplog.records if r.name == "alembic.audit_integrity"]
    assert len(logged) == 2
    for message in logged:
        assert re.fullmatch(r"orphaned approvals (before|after): count=\d+ checksum=[0-9a-f]{64}", message)
    assert f"count=2 checksum={snapshot_before[1]}" in logged[0]
    assert MARKER not in caplog.text


def test_full_chain_upgrades_a_populated_pre_audit_schema_to_head(pg_engine, pre_audit_schema):
    """Upgrading a populated historical schema through every later
    migration (audit integrity, then the career workspace) keeps the
    legacy orphans and every audited approval exactly, and backfills the
    job source from the organisation's email domain."""
    with pg_engine.connect() as conn:
        snapshot_before = MIGRATION.orphan_snapshot(conn, "public")
        approvals_before = all_approvals(conn)
        jobs_before = all_rows(conn, "job_descriptions")

    run_alembic(pg_engine, command.upgrade, "head")

    assert revision_of(pg_engine) == migration_head()
    with pg_engine.connect() as conn:
        assert MIGRATION.orphan_snapshot(conn, "public") == snapshot_before
        assert all_approvals(conn) == approvals_before
        jobs_after = all_rows(conn, "job_descriptions")
    assert [j["id"] for j in jobs_after] == [j["id"] for j in jobs_before]
    for before, after in zip(jobs_before, jobs_after):
        assert {k: after[k] for k in before} == before  # no existing value changed
        # The synthetic organisation's email is p38-<n>@example.com.
        assert after["source"] == "synthetic"


def test_legacy_orphans_are_immutable_after_upgrade(pg_engine, pre_audit_schema):
    run_alembic(pg_engine, command.upgrade, AUDIT_REVISION)
    orphan = pre_audit_schema["orphans"][0]
    with pg_engine.connect() as conn:
        before = get_row(conn, A, orphan)

    assert_refused(pg_engine, "DELETE FROM job_application_approvals WHERE id = :i", i=orphan)
    for column, value in (
        ("content_version", 9),
        ("content_hash", "d" * 64),
        ("approved_content", {"x": 1}),
        ("application_id", pre_audit_schema["ctrl_app"]),
        ("approved_at", NOW),
    ):
        assert_refused(pg_engine, update(T[A]).where(T[A].c.id == orphan).values({column: value}))
    assert_refused(pg_engine, "UPDATE job_application_approvals SET actor_user_id = NULL WHERE id = :i", i=orphan)

    # The one permitted change: the actor is NULLed when that user is deleted.
    user = pre_audit_schema["orphan_users"][0]
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})
    with pg_engine.connect() as conn:
        after = get_row(conn, A, orphan)
    assert after["actor_user_id"] is None
    assert {k: v for k, v in after.items() if k != "actor_user_id"} == {
        k: v for k, v in before.items() if k != "actor_user_id"
    }


# --- AC-21 / AC-32: forced failures roll back completely --------------------------------------

FORCED_CHANGES = {
    # (a) a new orphan appears between the baseline and the post-check
    "count": (
        "INSERT INTO job_application_approvals (application_id, actor_user_id, application_id_snapshot, "
        "actor_user_id_snapshot, content_version, approved_content, content_hash) "
        "VALUES (NULL, NULL, 5, 5, 1, '{}'::jsonb, repeat('e', 64))"
    ),
    # (b) only approved_content changes
    "approved_content": (
        "UPDATE job_application_approvals SET approved_content = jsonb_set(approved_content, '{n}', '2') WHERE id = :i"
    ),
    # (c) only approved_at changes
    "approved_at": (
        "UPDATE job_application_approvals SET approved_at = approved_at + interval '1 microsecond' WHERE id = :i"
    ),
}


@pytest.mark.parametrize("case", list(FORCED_CHANGES))
def test_a_changed_orphan_makes_the_migration_roll_back(pg_engine, pre_audit_schema, case, caplog):
    caplog.set_level(logging.INFO, logger="alembic.audit_integrity")
    orphan = pre_audit_schema["orphans"][0]
    with pg_engine.connect() as conn:
        approvals_before = all_approvals(conn)
        snapshot_before = MIGRATION.orphan_snapshot(conn, "public")

    hook = MigrationHook()
    hook.callbacks["before"] = lambda: hook.connection.execute(text(FORCED_CHANGES[case]), {"i": orphan})

    with pytest.raises(Exception) as raised:
        upgrade_with_hook(pg_engine, hook)

    assert hook.errors == []
    message = str(raised.value)
    assert type(raised.value).__name__ == "OrphanCheckFailed"
    assert "orphaned approval check failed" in message
    assert "append-only" not in message
    assert re.fullmatch(
        r"orphaned approval check failed: count before=\d+ after=\d+; "
        r"checksum before=[0-9a-f]{64} after=[0-9a-f]{64}",
        message,
    )
    assert MARKER not in message and MARKER not in caplog.text

    # Complete rollback: still at e7a99196dc73, every approval exactly as before.
    assert revision_of(pg_engine) == PRE_AUDIT_REVISION
    with pg_engine.connect() as conn:
        assert all_approvals(conn) == approvals_before
        assert MIGRATION.orphan_snapshot(conn, "public") == snapshot_before
        assert guard_objects(conn) == (set(), set())


# --- AC-31: the checksum definition --------------------------------------------------------


def test_checksum_columns_are_the_model_columns():
    assert list(MIGRATION.CHECKSUM_COLUMNS) == [c.name for c in T[A].columns]


def test_checksum_detects_every_kind_of_change(pg_engine, pre_audit_schema):
    """At e7a99196dc73 (no guards yet); every change is rolled back."""

    orphan, second = pre_audit_schema["orphans"]
    with pg_engine.connect() as conn:
        base = MIGRATION.orphan_snapshot(conn, "public")

    changes = {
        "id": "UPDATE job_application_approvals SET id = id + 100000 WHERE id = :i",
        "application_id": "UPDATE job_application_approvals SET application_id = :app WHERE id = :i",
        "actor_user_id (to NULL)": "UPDATE job_application_approvals SET actor_user_id = NULL WHERE id = :i",
        "application_id_snapshot": (
            "UPDATE job_application_approvals SET application_id_snapshot = application_id_snapshot + 1 WHERE id = :i"
        ),
        "actor_user_id_snapshot": (
            "UPDATE job_application_approvals SET actor_user_id_snapshot = actor_user_id_snapshot + 1 WHERE id = :i"
        ),
        "content_version": "UPDATE job_application_approvals SET content_version = content_version + 1 WHERE id = :i",
        "approved_content (one character)": (
            "UPDATE job_application_approvals SET approved_content = jsonb_set(approved_content, "
            "'{cover_letter}', to_jsonb((approved_content->>'cover_letter') || '.')) WHERE id = :i"
        ),
        "content_hash": "UPDATE job_application_approvals SET content_hash = repeat('f', 64) WHERE id = :i",
        "approved_at": (
            "UPDATE job_application_approvals SET approved_at = approved_at + interval '1 microsecond' WHERE id = :i"
        ),
        "a row added": FORCED_CHANGES["count"],
        "a row removed": "DELETE FROM job_application_approvals WHERE id = :i",
    }
    for label, statement in changes.items():
        with pg_engine.connect() as conn:
            transaction = conn.begin()
            conn.execute(text(statement), {"i": orphan, "app": pre_audit_schema["ctrl_app"]})
            changed = MIGRATION.orphan_snapshot(conn, "public")
            transaction.rollback()
        assert changed != base, label

    with pg_engine.connect() as conn:
        transaction = conn.begin()
        # Characters moved between two adjacent fields (approved_content, then content_hash).
        conn.execute(
            text(
                "UPDATE job_application_approvals SET approved_content = '\"ab\"'::jsonb, "
                "content_hash = 'c' WHERE id = :i"
            ),
            {"i": orphan},
        )
        first = MIGRATION.orphan_snapshot(conn, "public")
        conn.execute(
            text(
                "UPDATE job_application_approvals SET approved_content = '\"a\"'::jsonb, "
                "content_hash = 'bc' WHERE id = :i"
            ),
            {"i": orphan},
        )
        moved = MIGRATION.orphan_snapshot(conn, "public")
        # The same JSON value with its keys in another order is the same stored JSONB value.
        conn.execute(
            text('UPDATE job_application_approvals SET approved_content = \'{"b": 2, "a": 1}\'::jsonb WHERE id = :i'),
            {"i": second},
        )
        one_order = MIGRATION.orphan_snapshot(conn, "public")
        conn.execute(
            text('UPDATE job_application_approvals SET approved_content = \'{"a": 1, "b": 2}\'::jsonb WHERE id = :i'),
            {"i": second},
        )
        other_order = MIGRATION.orphan_snapshot(conn, "public")
        transaction.rollback()
    assert first != moved
    assert one_order == other_order

    with pg_engine.connect() as conn:
        assert MIGRATION.orphan_snapshot(conn, "public") == base


# --- AC-22 to AC-25: migration quality --------------------------------------------------------

AT_HEAD = {"job_application_approvals_application_id_fkey": "c", "job_applications_job_description_id_fkey": "r"}
BEFORE = {"job_application_approvals_application_id_fkey": "n", "job_applications_job_description_id_fkey": "c"}


def test_upgrade_downgrade_upgrade_on_a_populated_schema(pg_engine, world):
    tables = (A, E, "job_applications", "job_descriptions", "users", "candidates")
    # The world is built at head; this test is about the audit migration,
    # so it starts from that migration's own revision.
    run_alembic(pg_engine, command.downgrade, AUDIT_REVISION)
    assert revision_of(pg_engine) == AUDIT_REVISION
    with pg_engine.connect() as conn:
        rows = {t: all_rows(conn, t) for t in tables}
        assert foreign_key_rules(conn) == AT_HEAD
        assert guard_objects(conn) == (set(MIGRATION.FUNCTIONS), {name for name, _t in MIGRATION.TRIGGERS})

    run_alembic(pg_engine, command.downgrade, PRE_AUDIT_REVISION)
    assert revision_of(pg_engine) == PRE_AUDIT_REVISION
    with pg_engine.connect() as conn:
        assert foreign_key_rules(conn) == BEFORE
        assert guard_objects(conn) == (set(), set())
        assert {t: all_rows(conn, t) for t in tables} == rows  # the downgrade changed no row

    run_alembic(pg_engine, command.upgrade, AUDIT_REVISION)
    assert revision_of(pg_engine) == AUDIT_REVISION
    with pg_engine.connect() as conn:
        assert foreign_key_rules(conn) == AT_HEAD
        assert guard_objects(conn) == (set(MIGRATION.FUNCTIONS), {name for name, _t in MIGRATION.TRIGGERS})
        assert {t: all_rows(conn, t) for t in tables} == rows


def test_guard_functions_pin_their_search_path(pg, pg_engine):
    with pg_engine.connect() as conn:
        configs = dict(
            conn.execute(
                text(
                    "SELECT proname, proconfig::text FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
                    "AND proname IN ('guard_job_application_approvals', 'guard_job_application_events', "
                    "'refuse_audit_truncate')"
                )
            ).all()
        )
    assert configs == {name: '{"search_path=public, pg_temp"}' for name in MIGRATION.FUNCTIONS}


def test_models_match_the_migrated_schema(pg, pg_engine):
    with pg_engine.connect() as conn:
        differences = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert differences == []


def test_migration_refuses_other_dialects():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            with pytest.raises(RuntimeError, match="PostgreSQL only"):
                MIGRATION.upgrade()
            with pytest.raises(RuntimeError, match="PostgreSQL only"):
                MIGRATION.downgrade()
    engine.dispose()


def test_migration_refuses_unless_the_foreign_key_exists_exactly_once(pg, pg_engine):
    with pg_engine.connect() as conn:
        assert (
            MIGRATION.lookup_foreign_key(conn, "public", "job_applications", "job_description_id", "job_descriptions")
            == "job_applications_job_description_id_fkey"
        )
        with pytest.raises(RuntimeError, match="exactly one foreign key"):
            MIGRATION.lookup_foreign_key(conn, "public", "job_applications", "job_description_id", "users")
        with pytest.raises(RuntimeError, match="exactly one foreign key"):
            MIGRATION.lookup_foreign_key(conn, "public", "job_application_events", "content_hash", "job_applications")


# --- AC-36 to AC-38: migration locking ---------------------------------------------------------

LOCKS_HELD = (
    "SELECT c.relname FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
    "WHERE l.pid = pg_backend_pid() AND l.mode = 'AccessExclusiveLock' AND l.granted "
    "AND c.relname IN ('job_descriptions', 'job_applications', 'job_application_approvals', 'job_application_events')"
)


def second_engine():
    return create_engine(TEST_DATABASE_URL, poolclass=NullPool)


def test_locks_are_held_from_the_baseline_to_the_post_check(pg_engine, pre_audit_schema):
    seen = {}
    hook = MigrationHook()
    hook.callbacks["before"] = lambda: seen.__setitem__(
        "before", {r[0] for r in hook.connection.execute(text(LOCKS_HELD))}
    )
    hook.callbacks["after"] = lambda: seen.__setitem__(
        "after", {r[0] for r in hook.connection.execute(text(LOCKS_HELD))}
    )

    upgrade_with_hook(pg_engine, hook)

    assert hook.errors == []
    assert seen["before"] == set(MIGRATION.LOCKED_TABLES)
    assert seen["after"] == set(MIGRATION.LOCKED_TABLES)
    assert revision_of(pg_engine) == AUDIT_REVISION


def test_the_baseline_is_stable_while_the_migration_runs(pg_engine, pre_audit_schema):
    other = second_engine()
    results = {}
    app_id = pre_audit_schema["app"]
    approval_id = pre_audit_schema["appr_cur"]
    attempts = {
        "delete an application": ("DELETE FROM job_applications WHERE id = :a", {"a": app_id}),
        "insert an approval": (FORCED_CHANGES["count"], {}),
        "update an approval": (
            "UPDATE job_application_approvals SET content_version = 9 WHERE id = :i",
            {"i": approval_id},
        ),
        "read job_applications": ("SELECT count(*) FROM job_applications", {}),
    }

    def try_from_another_connection():
        for label, (statement, params) in attempts.items():
            with other.connect() as conn:
                transaction = conn.begin()
                try:
                    conn.execute(text("SET LOCAL lock_timeout = '1s'"))
                    conn.execute(text(statement), params)
                    results[label] = "succeeded"
                except DBAPIError as error:
                    results[label] = sqlstate(error)
                finally:
                    transaction.rollback()

    with pg_engine.connect() as conn:
        baseline = MIGRATION.orphan_snapshot(conn, "public")
    hook = MigrationHook(before=try_from_another_connection)
    try:
        upgrade_with_hook(pg_engine, hook)
    finally:
        other.dispose()

    assert hook.errors == []
    assert results == {label: "55P03" for label in attempts}
    assert revision_of(pg_engine) == AUDIT_REVISION
    with pg_engine.connect() as conn:
        assert MIGRATION.orphan_snapshot(conn, "public") == baseline
        assert get_row(conn, "job_applications", app_id) is not None


def test_a_conflicting_lock_makes_the_migration_time_out_and_roll_back(pg_engine, pre_audit_schema):
    with pg_engine.connect() as conn:
        approvals_before = all_approvals(conn)
        applications_before = all_rows(conn, "job_applications")

    other = second_engine()
    holder = other.connect()
    transaction = holder.begin()
    holder.execute(text("SELECT count(*) FROM job_applications")).scalar()  # ACCESS SHARE until commit
    try:
        started = time.monotonic()
        with pytest.raises(DBAPIError) as raised:
            run_alembic(pg_engine, command.upgrade, AUDIT_REVISION)
        elapsed = time.monotonic() - started
        assert holder.execute(text("SELECT 1")).scalar() == 1  # the other transaction is unaffected
    finally:
        transaction.commit()
        holder.close()
        other.dispose()

    assert sqlstate(raised.value) == "55P03"
    assert 4.0 <= elapsed < 15.0
    assert revision_of(pg_engine) == PRE_AUDIT_REVISION
    with pg_engine.connect() as conn:
        assert all_approvals(conn) == approvals_before
        assert all_rows(conn, "job_applications") == applications_before
        assert guard_objects(conn) == (set(), set())
