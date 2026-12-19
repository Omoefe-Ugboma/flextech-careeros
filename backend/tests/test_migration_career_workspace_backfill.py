"""The job-source backfill in migration 9d3e5b7a1c20.

Runs the migration's own SQL (not a copy) against minimal tables, so the
rule that ships is the rule under test. Only an organisation whose
company email domain is example.com, or a subdomain of it, is synthetic;
lookalike domains are not.
"""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "9d3e5b7a1c20_career_workspace.py"
)


def load_migration():
    spec = importlib.util.spec_from_file_location("career_workspace_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration():
    return load_migration()


@pytest.fixture
def connection():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE organizations (id INTEGER PRIMARY KEY, company_email TEXT)"))
        conn.execute(
            text(
                "CREATE TABLE job_descriptions (id INTEGER PRIMARY KEY, "
                "organization_id INTEGER, source TEXT NOT NULL DEFAULT 'manual')"
            )
        )
        yield conn


def backfilled_source(conn, migration, email):
    conn.execute(text("INSERT INTO organizations (id, company_email) VALUES (1, :e)"), {"e": email})
    conn.execute(text("INSERT INTO job_descriptions (id, organization_id) VALUES (1, 1)"))
    conn.execute(text(migration.BACKFILL_EMPLOYER_SQL))
    conn.execute(text(migration.BACKFILL_SYNTHETIC_SQL))
    return conn.execute(text("SELECT source FROM job_descriptions WHERE id = 1")).scalar_one()


@pytest.mark.parametrize(
    "email",
    [
        "hiring@example.com",
        "Hiring@Example.COM",
        "hiring@demo-widgets.example.com",  # the demo seed's organisation
        "team@a.b.example.com",
    ],
)
def test_example_com_and_its_subdomains_are_synthetic(connection, migration, email):
    assert backfilled_source(connection, migration, email) == "synthetic"


@pytest.mark.parametrize(
    "email",
    [
        "hiring@myexample.com",
        "hiring@notexample.com",
        "hiring@sub.myexample.com",
        "hiring@example.com.evil.org",
        "hiring@example.co",
        "hiring@example-com.org",
        "example.com@gmail.com",
        "hiring@acme.io",
    ],
)
def test_lookalike_domains_stay_employer(connection, migration, email):
    assert backfilled_source(connection, migration, email) == "employer"


def test_jobs_without_an_organisation_stay_manual(connection, migration):
    connection.execute(text("INSERT INTO job_descriptions (id, organization_id) VALUES (1, NULL)"))
    connection.execute(text(migration.BACKFILL_EMPLOYER_SQL))
    connection.execute(text(migration.BACKFILL_SYNTHETIC_SQL))
    assert connection.execute(text("SELECT source FROM job_descriptions")).scalar_one() == "manual"


def test_upgrade_runs_exactly_these_backfill_statements(migration):
    source = MIGRATION.read_text(encoding="utf-8")
    assert "op.execute(BACKFILL_EMPLOYER_SQL)" in source
    assert "op.execute(BACKFILL_SYNTHETIC_SQL)" in source
    # The old, over-broad rule is gone.
    assert "LIKE '%example.com'" not in source
