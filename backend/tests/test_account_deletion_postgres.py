"""Account deletion on PostgreSQL (Feature H): migration round trip, the
one-scheduled-request index, and a purge against the real foreign keys
and the Phase 3.8 append-only guards: the candidate's CVs, applications,
approvals, matches and consent rows go; application and consent audit
events stay with their references NULLed; another candidate is
untouched. Opt-in through TEST_DATABASE_URL like the other *_postgres
tests."""

from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.models import AccountDeletionRequest, User
from app.services import account_deletion

from test_audit_integrity_postgres import add, build
from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine, run_alembic  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

PREVIOUS = "7a1e4c8b2d56"


def schedule(factory, user_id, days_ago=31):
    with factory() as db:
        now = datetime.now(timezone.utc)
        request = AccountDeletionRequest(
            user_id=user_id,
            user_id_snapshot=user_id,
            status="scheduled",
            requested_at=now - timedelta(days=days_ago),
            scheduled_for=now - timedelta(days=days_ago - 30),
        )
        db.add(request)
        db.commit()
        return request.id


def count(conn, table, where, **params):
    return conn.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"), params).scalar()


def test_round_trip(pg, pg_engine):
    with pg_engine.begin() as conn:
        user = add(conn, "users")
    schedule(pg, user)
    run_alembic(pg_engine, command.downgrade, PREVIOUS)
    assert "account_deletion_requests" not in inspect(pg_engine).get_table_names()
    run_alembic(pg_engine, command.upgrade, "head")
    assert "account_deletion_requests" in inspect(pg_engine).get_table_names()


def test_one_scheduled_request_per_user(pg, pg_engine):
    with pg_engine.begin() as conn:
        user = add(conn, "users")
    schedule(pg, user)
    with pytest.raises(IntegrityError):
        schedule(pg, user)
    with pg() as db:
        db.add(
            AccountDeletionRequest(
                user_id=user, user_id_snapshot=user, status="bogus", scheduled_for=datetime.now(timezone.utc)
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


def test_purge_against_real_foreign_keys_and_audit_guards(pg, pg_engine, monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNT_PURGE_ENABLED", True)
    with pg_engine.begin() as conn:
        ids = build(conn)
        add(
            conn,
            "candidate_organization_access",
            candidate_id=ids["cand"],
            organization_id=ids["org"],
            requested_by_user_id=ids["ctrl_user"],
            access_status="granted",
        )
        consent_event = add(
            conn,
            "candidate_access_audit_events",
            candidate_id=ids["cand"],
            candidate_id_snapshot=ids["cand"],
            organization_id_snapshot=ids["org"],
            event_type="granted",
        )
    request_id = schedule(pg, ids["user"])

    with pg() as db:
        report = account_deletion.purge(db, execute=True)
    assert report.completed == [request_id]

    with pg_engine.connect() as conn:
        for table, key in (
            ("candidates", "cand"),
            ("cv_documents", "cv"),
            ("job_applications", "app"),
            ("job_application_approvals", "appr_cur"),
            ("job_application_approvals", "appr_old"),
            ("candidate_job_matches", "match"),
        ):
            assert count(conn, table, "id = :i", i=ids[key]) == 0, table
        assert count(conn, "candidate_organization_access", "candidate_id = :c", c=ids["cand"]) == 0
        # Application audit events stay, with the application reference NULLed.
        for key in ("ev1", "ev2"):
            row = conn.execute(
                text("SELECT application_id, application_id_snapshot FROM job_application_events WHERE id = :i"),
                {"i": ids[key]},
            ).one()
            assert row.application_id is None and row.application_id_snapshot == ids["app"]
        # Consent audit stays, with the candidate reference NULLed.
        row = conn.execute(
            text("SELECT candidate_id, candidate_id_snapshot FROM candidate_access_audit_events WHERE id = :i"),
            {"i": consent_event},
        ).one()
        assert row.candidate_id is None and row.candidate_id_snapshot == ids["cand"]
        # The other candidate is untouched.
        for table, key in (("candidates", "ctrl_cand"), ("cv_documents", "ctrl_cv"), ("job_applications", "ctrl_app")):
            assert count(conn, table, "id = :i", i=ids[key]) == 1, table
        assert count(conn, "job_application_events", "id IN (:a, :b)", a=ids["ctrl_ev1"], b=ids["ctrl_ev2"]) == 2

    with pg() as db:
        user = db.get(User, ids["user"])
        assert user.is_active is False and user.full_name is None and user.email.startswith("deleted-user-")
        request = db.get(AccountDeletionRequest, request_id)
        assert request.status == "completed" and request.purge_summary["candidates"] == 1
        assert not db.get(User, ids["ctrl_user"]).email.startswith("deleted-user-")
        assert account_deletion.purge(db, execute=True).due == 0
