"""Real-user controls under real PostgreSQL: simultaneous registrations,
codes and queue workers, and the migration both ways. Opt-in through
TEST_DATABASE_URL (test_processing_postgres.py)."""

from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from alembic import command
from sqlalchemy import func, inspect, select, text

import app.services.cv.processing as cv_processing
from app.core.config import settings
from app.core.errors import AppError
from app.models import Candidate, CVDocument, RefreshTokenFamily, User, UserRole
from app.models.registration_invitation import RegistrationInvitation
from app.models.second_factor import UserSecondFactor
from app.schemas.auth import UserRegister
from app.services.auth import registration_invitations, second_factor
from app.services.auth.registration import register_user
from app.services.processing import cv_queue

from test_invitations_postgres import race
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
    run_alembic,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]
PREVIOUS = "c6e2f8a4d1b9"
NEW_TABLES = {
    "registration_invitations",
    "user_second_factors",
    "second_factor_recovery_codes",
    "employer_applications",
    "employer_application_events",
}


@pytest.fixture
def admin_id(pg):  # noqa: F811
    with pg() as db:
        admin = User(email="ops@example.com", hashed_password="x", is_active=True, is_verified=True)
        db.add(admin)
        db.flush()
        db.add(UserRole(user_id=admin.id, role="platform_admin"))
        db.commit()
        return admin.id


def attempt(factory, action):
    """What ``action(db)`` ended in: "ok" or an error code."""

    def call():
        with factory() as db:
            try:
                action(db)
                return "ok"
            except AppError as exc:
                db.rollback()
                return exc.code

    return call


def test_simultaneous_invitations_leave_one_open(pg, admin_id):  # noqa: F811
    def invite(db):
        registration_invitations.create(db, db.get(User, admin_id), "guest@example.com", "candidate")
        db.commit()

    outcomes = race([attempt(pg, invite) for _ in range(6)])
    assert "ok" in outcomes and set(outcomes) <= {"ok", "invitation_refused"}
    with pg() as db:
        open_ones = select(func.count()).select_from(RegistrationInvitation).where(
            RegistrationInvitation.accepted_at.is_(None), RegistrationInvitation.revoked_at.is_(None))  # fmt: skip
        assert db.scalar(open_ones) == 1


def test_one_invitation_makes_one_account_however_often_it_is_sent(pg, admin_id, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "invited")
    with pg() as db:
        _, token = registration_invitations.create(db, db.get(User, admin_id), "guest@example.com", "candidate")
        db.commit()
    body = UserRegister(
        full_name="Guest", email="guest@example.com", password="Blue-kettle-orbit-71", invitation_token=token
    )

    def call():
        with pg() as db:
            try:
                register_user(db, body)
                return "ok"
            except Exception as exc:  # already registered, or the invitation is used
                db.rollback()
                return type(exc).__name__

    assert Counter(race([call] * 6))["ok"] == 1
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.email == "guest@example.com")) == 1
        assert db.scalar(select(RegistrationInvitation.accepted_by_user_id)) is not None


def test_one_code_used_at_once_opens_one_session(pg, admin_id, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "SECOND_FACTOR_KEY", "second-factor-key-for-tests-only-000000")
    now = datetime.now(timezone.utc)
    with pg() as db:
        db.add(UserSecondFactor(user_id=admin_id, salt="synthetic", created_at=now, confirmed_at=now))
        families = [
            RefreshTokenFamily(user_id=admin_id, created_at=now, absolute_expires_at=now.replace(year=now.year + 1))
            for _ in range(6)
        ]
        db.add_all(families)
        db.commit()
        sessions = [family.id for family in families]
    code = second_factor.code_at(second_factor.secret_for(admin_id, "synthetic"), second_factor.step_of(now))

    def enter(session_id):
        return attempt(pg, lambda db: second_factor.verify(db, db.get(User, admin_id), session_id, code))

    outcomes = Counter(race([enter(each) for each in sessions]))
    assert outcomes == {"ok": 1, "second_factor_code_refused": 5}
    with pg() as db:
        marked = select(func.count()).select_from(RefreshTokenFamily).where(
            RefreshTokenFamily.second_factor_at.is_not(None))  # fmt: skip
        assert db.scalar(marked) == 1


def test_several_workers_read_every_cv_exactly_once(pg, admin_id, monkeypatch):  # noqa: F811
    read = []
    monkeypatch.setattr(cv_processing, "extract_cv_text", lambda path: read.append(path) or "Synthetic CV")
    monkeypatch.setattr(
        cv_processing, "extract_candidate_information", lambda text: SimpleNamespace(model_dump=lambda mode: {})
    )
    with pg() as db:
        candidate = Candidate(user_id=admin_id, full_name="Synthetic", email="ops@example.com")
        db.add(candidate)
        db.flush()
        db.add_all(
            CVDocument(
                candidate_id=candidate.id, original_filename=f"{n}.pdf", stored_filename=f"{n}.pdf",
                file_path=f"{n}.pdf", file_type="pdf", file_size=1, processing_status="uploaded",
            )
            for n in range(24)
        )  # fmt: skip
        db.commit()
    race([lambda: cv_queue.run_queue_pass(session_factory=pg)] * 4)
    assert sorted(read) == sorted(f"{n}.pdf" for n in range(24))
    with pg() as db:
        rows = db.execute(select(CVDocument.processing_status, CVDocument.processing_attempts)).all()
        assert set(rows) == {("processed", 1)}


def test_the_migration_adds_only_and_can_be_undone(pg, pg_engine, admin_id):  # noqa: F811
    def users():
        with pg_engine.connect() as connection:
            return connection.execute(text("SELECT id, email, created_at FROM users ORDER BY id")).all()

    before = users()
    tables = set(inspect(pg_engine).get_table_names())
    try:
        run_alembic(pg_engine, command.downgrade, PREVIOUS)
        assert tables - set(inspect(pg_engine).get_table_names()) == NEW_TABLES
        assert users() == before
    finally:
        run_alembic(pg_engine, command.upgrade, "head")
    assert set(inspect(pg_engine).get_table_names()) == tables and users() == before
    with pg_engine.connect() as connection:
        assert connection.execute(text("SELECT privacy_notice_version FROM users")).scalars().all() == [None]


def test_an_application_is_sent_once_and_moved_once_whoever_is_first(pg):  # noqa: F811
    """Two simultaneous sends give one record; two recruiters moving the
    same application from the same stage give one move and one refusal."""
    from app.models.employer_application import EmployerApplication, EmployerApplicationEvent
    from app.services import employer_applications
    from test_audit_integrity_postgres import add

    with pg() as db:
        conn = db.connection()
        org = add(conn, "organizations", company_email="hr@one.example.org", is_active=True, is_verified=True)
        user = add(conn, "users", email="cal@one.example.org", is_active=True, is_verified=True)
        recruiter = add(conn, "users", email="rec@one.example.org", is_active=True, is_verified=True)
        cand = add(conn, "candidates", user_id=user)
        cv = add(conn, "cv_documents", candidate_id=cand)
        job = add(conn, "job_descriptions", organization_id=org, processing_status="processed",
                  visibility_status="published", extracted_data={"required_skills": ["SQL"]})  # fmt: skip
        app_id = add(conn, "job_applications", candidate_id=cand, cv_document_id=cv, job_description_id=job,
                     status="approved", content_version=1)  # fmt: skip
        approval = add(conn, "job_application_approvals", application_id=app_id, application_id_snapshot=app_id,
                       actor_user_id_snapshot=user, content_version=1)  # fmt: skip
        conn.execute(
            text("update job_applications set current_approval_id=:a where id=:i"), {"a": approval, "i": app_id}
        )
        db.commit()

    def send(db):
        employer_applications.send(db, user=db.get(User, user), application_id=app_id, content_version=1)

    assert Counter(race([attempt(pg, send) for _ in range(4)])) == {"ok": 4}
    with pg() as db:
        record = db.scalar(select(EmployerApplication.id))
        assert db.scalar(select(func.count()).select_from(EmployerApplication)) == 1
        assert db.scalar(select(func.count()).select_from(EmployerApplicationEvent)) == 1

    def move(stage):
        return lambda db: employer_applications.change_stage(
            db, org, record, actor=db.get(User, recruiter), expected="received", stage=stage, note=None
        )

    results = race([attempt(pg, move("interview")), attempt(pg, move("not_selected"))])
    assert sorted(results) == ["ok", "stage_conflict"]
    # Deleting the account deletes what was sent, the employer's notes included.
    with pg() as db:
        db.execute(text("delete from candidates where id = :c"), {"c": cand})
        db.commit()
        assert db.scalar(select(func.count()).select_from(EmployerApplicationEvent)) == 0
        assert db.scalar(select(func.count()).select_from(EmployerApplication)) == 0
