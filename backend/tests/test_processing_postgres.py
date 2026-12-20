"""
PostgreSQL integration tests for Step 3a processing.

SQLite cannot show real row locks or truly concurrent connections, so
these tests run against a real PostgreSQL database, using a separate
session (and connection) for every concurrent operation.

Opt-in: they run only when TEST_DATABASE_URL is set, e.g. to the
dedicated ``careeros_rebuild_test`` database in the rebuild container.
Safety checks refuse anything that is not a PostgreSQL database whose
name ends in ``_test`` and differs from the development database. Before
every test, schema public is dropped and rebuilt with the Alembic
migrations, behind fail-closed prerequisite checks (tests/pg_cleanup.py);
nothing is truncated, because the audit tables refuse TRUNCATE.

Only synthetic test data is used.
"""

import os
import threading

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.api import candidates as candidates_api
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.candidate import Candidate
from app.models.cv_document import CVDocument
from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.cv_extraction import CVExtraction
from app.schemas.job_description import JobDescriptionExtraction
from app.services.auth.token import create_access_token
from app.services.cv import processing as cv_processing
from app.services.job_description import processing as job_processing
from app.services.processing import claims

import pg_cleanup


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE_STEP_3A_REVISION = "382d58197f0f"
CLAIM_COLUMNS = {"processing_token", "processing_started_at"}

CV_TEXT = "Test Candidate. Skills: Python."
JOB_V1 = "Version one: Python developer wanted for API work."
JOB_V2 = "Version two: Go developer wanted for platform work."


# ---------------------------------------------------------------------
# Safety and schema
# ---------------------------------------------------------------------

def assert_safe_test_database(url: str) -> str:
    target = make_url(url)
    development = make_url(settings.DATABASE_URL)

    if target.get_backend_name() != "postgresql":
        pytest.exit("TEST_DATABASE_URL must point to PostgreSQL.", returncode=2)

    if not target.database or not target.database.endswith("_test"):
        pytest.exit("TEST_DATABASE_URL database name must end in '_test'.", returncode=2)

    if target.database == development.database:
        pytest.exit("TEST_DATABASE_URL must not be the development database.", returncode=2)

    return target.database


def alembic_config(connection) -> Config:
    # No ini file: keeps Alembic from reconfiguring application logging.
    config = Config()
    config.set_main_option("script_location", os.path.join(BACKEND_DIR, "migrations"))
    config.attributes["connection"] = connection
    return config


def run_alembic(engine, action, revision):
    with engine.begin() as connection:
        action(alembic_config(connection), revision)


def columns(engine, table):
    return {column["name"] for column in inspect(engine).get_columns(table)}


def migration_head() -> str:
    return ScriptDirectory.from_config(alembic_config(None)).get_current_head()


# Prerequisites recorded before the first rebuild of the test session
# (Phase 3.8 §4): extensions, owner and privileges of schema public,
# settings, default privileges. Kept per database name.
_BASELINES: dict[str, pg_cleanup.Inventory] = {}


def rebuild_test_schema(engine) -> None:
    """
    Drop and rebuild schema public with the migrations (fail-closed).

    The audit tables refuse TRUNCATE, so tests start from a freshly
    migrated schema instead of emptied tables. Identity checks run
    before every rebuild; any refusal stops the run before anything is
    dropped. See tests/pg_cleanup.py.
    """

    database = assert_safe_test_database(TEST_DATABASE_URL)

    with engine.begin() as connection:
        actual = connection.execute(text("SELECT current_database()")).scalar()
        if actual != database:
            pytest.exit("Connected to an unexpected database.", returncode=2)

        if database not in _BASELINES:
            # One-time, additive preparation of a test database that has
            # never had pgvector: the clean-up itself never touches
            # extensions (test_audit_integrity_postgres checks that).
            installed = connection.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first()
            if installed is None:
                for statement in pg_cleanup.PREPARE_STATEMENTS:
                    connection.execute(text(statement))
            baseline = pg_cleanup.read_inventory(connection)
            refusals = pg_cleanup.check_prerequisites(baseline)
            if refusals:
                pytest.exit(
                    "PostgreSQL clean-up refused before dropping anything: " + "; ".join(refusals),
                    returncode=2,
                )
            _BASELINES[database] = baseline

        try:
            pg_cleanup.rebuild_public(
                connection,
                expected_database=database,
                baseline=_BASELINES[database],
                upgrade=lambda c: command.upgrade(alembic_config(c), "head"),
                head=migration_head(),
            )
        except pg_cleanup.CleanupRefused as error:
            pytest.exit(str(error), returncode=2)


@pytest.fixture(scope="module")
def pg_engine():
    assert_safe_test_database(TEST_DATABASE_URL)
    engine = create_engine(TEST_DATABASE_URL, pool_size=10, max_overflow=5)

    # Tests that use only pg_engine still need a migrated schema; it is
    # built by the same checked rebuild as every test's clean-up.
    rebuild_test_schema(engine)

    yield engine

    engine.dispose()


@pytest.fixture
def pg(pg_engine):
    """Rebuild a fresh, migrated schema before each test; returns a session factory."""

    rebuild_test_schema(pg_engine)

    return sessionmaker(bind=pg_engine, autoflush=False)


@pytest.fixture
def pg_client(pg):
    def override_get_db():
        db = pg()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    yield

    app.dependency_overrides.clear()


def make_user(SessionFactory, email):
    with SessionFactory() as db:
        user = User(
            email=email,
            hashed_password="not-a-real-hash",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return user.id, {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def company(pg, pg_client):
    user_id, headers = make_user(pg, "admin@example.com")

    with pg() as db:
        organization = Organization(
            name="Example Company",
            company_email="company@example.com",
            is_active=True,
            is_verified=True,
        )
        db.add(organization)
        db.flush()
        db.add(
            OrganizationMembership(
                user_id=user_id,
                organization_id=organization.id,
                role="company_admin",
                membership_status="active",
            )
        )
        db.commit()
        return organization.id, headers


@pytest.fixture
def uploaded_document(pg, tmp_path):
    user_id, _ = make_user(pg, "candidate@example.com")

    with pg() as db:
        candidate = Candidate(
            user_id=user_id, full_name="Test Candidate", email="candidate@example.com"
        )
        db.add(candidate)
        db.flush()
        document = CVDocument(
            candidate_id=candidate.id,
            original_filename="synthetic.pdf",
            stored_filename="synthetic_pg.pdf",
            file_path=str(tmp_path / "synthetic.pdf"),
            file_type="pdf",
            file_size=1,
            processing_status="uploaded",
        )
        db.add(document)
        db.commit()
        return document.id


def extraction_for(description):
    return JobDescriptionExtraction(
        required_skills=["Python" if "Python" in description else "Go"]
    )


# ---------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------

def test_migration_downgrade_and_upgrade(pg_engine):
    for table in ("cv_documents", "job_descriptions"):
        assert CLAIM_COLUMNS <= columns(pg_engine, table)

    run_alembic(pg_engine, command.downgrade, PRE_STEP_3A_REVISION)

    for table in ("cv_documents", "job_descriptions"):
        assert not CLAIM_COLUMNS & columns(pg_engine, table)

    run_alembic(pg_engine, command.upgrade, "head")

    for table in ("cv_documents", "job_descriptions"):
        assert CLAIM_COLUMNS <= columns(pg_engine, table)


def test_migrated_schema_matches_the_models(pg_engine):
    with pg_engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True}
        )
        assert compare_metadata(context, Base.metadata) == []


# ---------------------------------------------------------------------
# Claims under real concurrency (one session per thread)
# ---------------------------------------------------------------------

def test_concurrent_claims_have_exactly_one_winner(pg, uploaded_document):
    for _ in range(20):
        with pg() as db:
            db.get(CVDocument, uploaded_document).processing_token = None
            db.commit()

        barrier = threading.Barrier(2)
        results = []

        def contender():
            with pg() as db:  # separate session and connection
                barrier.wait()
                results.append(
                    claims.claim(
                        db, CVDocument, uploaded_document, expected_status="uploaded"
                    )
                )

        threads = [threading.Thread(target=contender) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert sum(result is not None for result in results) == 1


def test_concurrent_processing_calls_ai_once(pg, uploaded_document, monkeypatch):
    calls = []
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: CV_TEXT)

    def ai(text):
        calls.append(text)
        threading.Event().wait(0.2)  # keep the claim held for a while
        return CVExtraction(full_name="Test Candidate")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    barrier = threading.Barrier(2)

    def processor():
        with pg() as db:
            barrier.wait()
            cv_processing.process_cv_document(db, uploaded_document)

    threads = [threading.Thread(target=processor) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(calls) == 1

    with pg() as db:
        row = db.get(CVDocument, uploaded_document)
        assert row.processing_status == "processed"
        assert row.processing_token is None


# ---------------------------------------------------------------------
# Locks and connections during the AI call
# ---------------------------------------------------------------------

def test_job_edit_holds_no_lock_or_connection_during_ai(
    pg, pg_engine, company, monkeypatch
):
    organization_id, headers = company
    monkeypatch.setattr(job_processing, "extract_job_requirements", extraction_for)

    with TestClient(app) as client:
        job_id = client.post(
            "/api/v1/job-descriptions",
            params={"organization_id": organization_id},
            json={"job_title": "Developer", "original_description": JOB_V1},
            headers=headers,
        ).json()["id"]

        seen = {}

        def ai(description):
            seen["connections_in_use"] = pg_engine.pool.checkedout()

            # A different connection can lock the row immediately:
            # NOWAIT raises at once if anyone still holds the lock.
            with pg() as other:
                other.execute(
                    select(JobDescription.id)
                    .where(JobDescription.id == job_id)
                    .with_for_update(nowait=True)
                ).one()
                seen["locked_by_other_session"] = True
                other.rollback()

            return extraction_for(description)

        monkeypatch.setattr(job_processing, "extract_job_requirements", ai)

        response = client.patch(
            f"/api/v1/job-descriptions/{job_id}",
            params={"organization_id": organization_id},
            json={"original_description": JOB_V2},
            headers=headers,
        )

    assert response.status_code == 200
    assert response.json()["processing_status"] == "processed"
    assert seen["connections_in_use"] == 0
    assert seen["locked_by_other_session"] is True


def test_cv_upload_holds_no_connection_during_ai(
    pg, pg_engine, pg_client, monkeypatch, tmp_path
):
    user_id, headers = make_user(pg, "uploader@example.com")

    with pg() as db:
        candidate = Candidate(
            user_id=user_id, full_name="Test Candidate", email="uploader@example.com"
        )
        db.add(candidate)
        db.commit()
        candidate_id = candidate.id

    stored = tmp_path / "synthetic.pdf"
    stored.write_bytes(b"%PDF-1.4 synthetic")
    monkeypatch.setattr(
        candidates_api,
        "save_cv_file",
        lambda file: {
            "original_filename": "synthetic.pdf",
            "stored_filename": "synthetic_upload.pdf",
            "file_path": str(stored),
            "file_type": "pdf",
            "file_size": 18,
        },
    )
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: CV_TEXT)

    seen = {}

    def ai(text):
        seen["connections_in_use"] = pg_engine.pool.checkedout()
        return CVExtraction(full_name="Test Candidate")

    monkeypatch.setattr(cv_processing, "extract_candidate_information", ai)

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/candidates/{candidate_id}/cv",
            files={"file": ("synthetic.pdf", b"%PDF-1.4", "application/pdf")},
            headers=headers,
        )

    assert response.status_code == 201
    assert response.json()["processing_status"] == "processed"
    assert seen["connections_in_use"] == 0


# ---------------------------------------------------------------------
# Two real concurrent edits: the newer description wins
# ---------------------------------------------------------------------

def test_concurrent_edits_newer_description_wins(
    pg, company, monkeypatch, log_capture
):
    organization_id, headers = company
    monkeypatch.setattr(job_processing, "extract_job_requirements", extraction_for)

    with TestClient(app) as client:
        job_id = client.post(
            "/api/v1/job-descriptions",
            params={"organization_id": organization_id},
            json={"job_title": "Developer", "original_description": JOB_V2},
            headers=headers,
        ).json()["id"]

    v1_in_ai = threading.Event()
    v2_done = threading.Event()

    def ai(description):
        if description == JOB_V1:
            v1_in_ai.set()
            # Hold the v1 extraction until the v2 edit has finished.
            assert v2_done.wait(10), "the v2 edit was blocked by the v1 edit"
        return extraction_for(description)

    monkeypatch.setattr(job_processing, "extract_job_requirements", ai)

    def edit(description, results):
        with TestClient(app) as own_client:  # own client, own sessions
            results.append(
                own_client.patch(
                    f"/api/v1/job-descriptions/{job_id}",
                    params={"organization_id": organization_id},
                    json={"original_description": description},
                    headers=headers,
                )
            )

    first_results, second_results = [], []
    first = threading.Thread(target=edit, args=(JOB_V1, first_results))
    first.start()
    assert v1_in_ai.wait(10)

    # While v1 is still waiting on the AI, v2 is edited and processed.
    edit(JOB_V2, second_results)
    v2_done.set()
    first.join(10)

    assert second_results[0].status_code == 200
    assert first_results[0].status_code == 200

    with pg() as db:
        row = db.get(JobDescription, job_id)
        assert row.original_description == JOB_V2
        assert row.extracted_data["required_skills"] == ["Go"]
        assert row.processing_status == "processed"
        assert row.processing_token is None

    [record] = log_capture.find("Stale processing result discarded")
    assert record["job_description_id"] == job_id
