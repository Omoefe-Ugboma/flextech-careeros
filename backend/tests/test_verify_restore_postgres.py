"""The restore check (scripts/verify_restore.py), end to end on throwaway
databases: a migrated, populated source; a copy made from it (as a
restore would); and copies with something lost. Opt-in through
TEST_DATABASE_URL (needs CREATEDB). Synthetic data only."""

import json
import os
import shutil
import subprocess

import pytest
from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from scripts import verify_restore
from test_processing_postgres import TEST_DATABASE_URL, run_alembic

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

SOURCE = "careeros_restore_source_test"
COPY = "careeros_restore_copy_test"


def pg_tool(name):
    """The command, from this computer or from a container that has it."""
    container = os.environ.get("PG_TOOLS_CONTAINER")
    if container:
        return ["docker", "exec", "-i", container, name]
    return [name] if shutil.which(name) else None


def url(database):
    return make_url(TEST_DATABASE_URL).set(database=database).render_as_string(hide_password=False)


@pytest.fixture(scope="module")
def admin():
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    yield engine
    with engine.connect() as conn:
        for database in (COPY, SOURCE):
            conn.execute(text(f"DROP DATABASE IF EXISTS {database} WITH (FORCE)"))
    engine.dispose()


@pytest.fixture(scope="module")
def source(admin):
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SOURCE} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {SOURCE}"))
    engine = create_engine(url(SOURCE), poolclass=NullPool)
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS extensions"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions"))
    run_alembic(engine, command.upgrade, "head")
    with engine.begin() as conn:
        for n in range(3):
            conn.execute(
                text(
                    "INSERT INTO users (email, hashed_password, is_active, is_verified, created_at, updated_at) "
                    "VALUES (:e, 'x', true, true, now(), now())"
                ),
                {"e": f"restore{n}@example.com"},
            )
        conn.execute(text("INSERT INTO registration_attempts (client_key, created_at) VALUES (NULL, now())"))
    engine.dispose()
    return url(SOURCE)


def copy_of_source(admin, damage=None):
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {COPY} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {COPY} TEMPLATE {SOURCE}"))
    if damage:
        engine = create_engine(url(COPY), poolclass=NullPool)
        with engine.begin() as conn:
            conn.execute(text(damage))
        engine.dispose()
    return url(COPY)


def run(monkeypatch, capsys, *args, env_url):
    monkeypatch.setenv("CHECK_DB_URL", env_url)
    code = verify_restore.main(list(args) + ["--url-env", "CHECK_DB_URL"])
    out = capsys.readouterr()
    return code, out.out + out.err


@pytest.fixture
def manifest(source, tmp_path, monkeypatch, capsys):
    path = tmp_path / "before.json"
    code, output = run(monkeypatch, capsys, "manifest", "--out", str(path), env_url=source)
    assert code == 0 and "manifest written" in output
    return path


def test_manifest_holds_counts_not_data(manifest):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["tables"]["users"] == 3 and data["tables"]["registration_attempts"] == 1
    assert data["alembic_revision"] and "vector" in data["extensions"]
    assert {"audit_events.guard_audit_events", "audit_events.guard_truncate_audit_events"} <= set(data["triggers"])
    assert "restore0@example.com" not in manifest.read_text(encoding="utf-8")


def test_an_exact_copy_is_verified(admin, manifest, monkeypatch, capsys):
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=copy_of_source(admin))
    assert code == 0 and "restore verified" in output


@pytest.mark.parametrize(
    "damage, expected",
    [
        ("DELETE FROM registration_attempts", "row count differs: registration_attempts has 0, expected 1"),
        ("DROP TABLE legal_holds", "table missing: legal_holds"),
        (
            "DROP TRIGGER guard_candidate_access_audit_events ON candidate_access_audit_events",
            "trigger missing or disabled: candidate_access_audit_events.guard_candidate_access_audit_events",
        ),
        (
            "ALTER TABLE audit_events DISABLE TRIGGER guard_audit_events",
            "trigger missing or disabled: audit_events.guard_audit_events",
        ),
        ("UPDATE alembic_version SET version_num = 'c4e7a1b9d2f5'", "alembic revision is c4e7a1b9d2f5"),
    ],
)
def test_a_damaged_restore_is_refused(admin, manifest, monkeypatch, capsys, damage, expected):
    code, output = run(
        monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=copy_of_source(admin, damage)
    )
    assert code == 1 and "RESTORE NOT VERIFIED" in output
    assert expected in output


@pytest.mark.parametrize(
    "damage, expected",
    [
        ("UPDATE users SET full_name = 'changed' WHERE email = 'restore1@example.com'", "contents differ: users"),
        ("DROP INDEX ix_cv_documents_candidate_id", "index missing or not valid: ix_cv_documents_candidate_id"),
        ("ALTER TABLE cv_documents DROP CONSTRAINT cv_documents_candidate_id_fkey", "constraint missing"),
        ("ALTER SEQUENCE users_id_seq RESTART", "sequence behind: users_id_seq"),
        (
            "CREATE OR REPLACE FUNCTION refuse_audit_truncate() RETURNS trigger LANGUAGE plpgsql "
            "AS 'BEGIN RETURN NULL; END'",
            "function differs: refuse_audit_truncate()",
        ),
    ],
)
def test_a_restore_with_the_right_counts_but_damaged_is_refused(admin, manifest, monkeypatch, capsys, damage, expected):
    code, output = run(
        monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=copy_of_source(admin, damage)
    )
    assert code == 1 and expected in output


def test_the_contents_do_not_depend_on_the_order_or_the_session(admin, manifest, monkeypatch, capsys):
    rewritten = "UPDATE users SET updated_at = updated_at WHERE email = 'restore0@example.com'"
    restored = copy_of_source(admin, rewritten)
    with admin.connect() as conn:
        for setting in ("TimeZone = 'Asia/Tokyo'", "DateStyle = 'German'", "extra_float_digits = -5"):
            conn.execute(text(f"ALTER DATABASE {COPY} SET {setting}"))
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=restored)
    assert code == 0, output


def test_a_real_dump_and_restore_is_verified_and_a_damaged_one_leaves_nothing(
    admin, source, manifest, monkeypatch, capsys
):
    """pg_dump and pg_restore rewrite some definitions; that is not damage.
    CI sets REQUIRE_PG_TOOLS so that this can never be skipped there."""
    dump, restore = pg_tool("pg_dump"), pg_tool("pg_restore")
    if not dump:
        assert not os.environ.get("REQUIRE_PG_TOOLS"), "pg_dump is required here"
        pytest.skip("pg_dump is not available: set PG_TOOLS_CONTAINER")
    plain = make_url(source).set(drivername="postgresql")
    if os.environ.get("PG_TOOLS_CONTAINER"):
        plain = plain.set(host="127.0.0.1", port=5432)
    source_url = plain.render_as_string(hide_password=False)
    target_url = plain.set(database=COPY).render_as_string(hide_password=False)
    backup = subprocess.run(
        [*dump, "--format=custom", "--no-owner", "--no-privileges", source_url], capture_output=True
    )
    assert backup.returncode == 0, backup.stderr.decode()[-300:]
    options = ["--no-owner", "--no-comments", "--exit-on-error", "--single-transaction", "-d", target_url]

    for content, works in ((backup.stdout[: len(backup.stdout) * 2 // 3], False), (backup.stdout, True)):
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {COPY} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {COPY}"))
        done = subprocess.run([*restore, *options], input=content, capture_output=True)
        assert (done.returncode == 0) is works, done.stderr.decode()[-300:]
        code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=url(COPY))
        assert (code == 0) is works, output
        if not works:
            assert "alembic revision is None" in output  # nothing half restored


def test_newer_rows_need_the_point_in_time_flag(admin, manifest, monkeypatch, capsys):
    newer = copy_of_source(admin, "INSERT INTO registration_attempts (client_key, created_at) VALUES (NULL, now())")
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=newer)
    assert code == 1
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), "--allow-newer-rows", env_url=newer)
    assert code == 0


def test_the_check_is_read_only_and_never_prints_the_url(admin, manifest, monkeypatch, capsys):
    restored = copy_of_source(admin)
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(manifest), env_url=restored)
    assert code == 0
    password = make_url(TEST_DATABASE_URL).password or "unused-placeholder"
    assert password not in output and "postgresql" not in output


def test_the_scripts_own_transaction_is_one_read_only_snapshot(source):
    """Asked on the script's connection, before it closes the transaction."""
    engine = create_engine(source, poolclass=NullPool)
    seen = {}

    @event.listens_for(engine, "rollback")
    def before_rollback(conn):
        cursor = conn.connection.cursor()
        for name in ("transaction_read_only", "transaction_isolation"):
            cursor.execute(f"SHOW {name}")
            seen.setdefault(name, cursor.fetchone()[0])

    verify_restore.collect(engine)
    engine.dispose()
    assert seen == {"transaction_read_only": "on", "transaction_isolation": "repeatable read"}


def test_a_plain_postgresql_url_is_accepted(source, monkeypatch, capsys, tmp_path):
    plain = source.replace("postgresql+psycopg://", "postgresql://", 1)
    code, _ = run(monkeypatch, capsys, "manifest", "--out", str(tmp_path / "m.json"), env_url=plain)
    assert code == 0


@pytest.mark.parametrize("content", [None, "not json", "{}"], ids=["missing", "broken", "foreign"])
def test_an_unusable_manifest_is_a_usage_error_not_a_difference(source, monkeypatch, capsys, tmp_path, content):
    path = tmp_path / "m.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    code, output = run(monkeypatch, capsys, "verify", "--manifest", str(path), env_url=source)
    assert code == 2 and "manifest" in output


def test_an_unset_variable_is_a_usage_error(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("CHECK_DB_URL", raising=False)
    code = verify_restore.main(["manifest", "--out", str(tmp_path / "m.json"), "--url-env", "CHECK_DB_URL"])
    assert code == 2 and "CHECK_DB_URL is not set" in capsys.readouterr().err


def test_a_bad_connection_reports_the_error_class_only(monkeypatch, capsys, tmp_path):
    bad = make_url(TEST_DATABASE_URL).set(database="careeros_does_not_exist_test").render_as_string(hide_password=False)
    code, output = run(monkeypatch, capsys, "manifest", "--out", str(tmp_path / "x.json"), env_url=bad)
    assert code == 2 and "could not read the database (OperationalError)" in output
    assert "careeros_does_not_exist_test" not in output
