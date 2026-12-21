"""
Exactly-once finalisation of interrupted generations on a real
PostgreSQL database (Phase 3.9), under real concurrency: several
recoverers, the request's own save-failure path, and a late original
worker all racing over one claim.

Opt-in, like the other PostgreSQL tests: they run only when
TEST_DATABASE_URL names a dedicated database whose name ends in
``_test``. All data is synthetic. No AI service is called.
"""

import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.config import settings
from app.main import app
from app.models import JobApplication, JobApplicationEvent
from app.services.job_application import generation
from app.services.processing.claims import new_token, utc_now
from app.services.processing.recovery import run_recovery_pass

from test_job_applications_postgres import (  # noqa: F401  (fixtures)
    ENDPOINT,
    created_application,
    event_types,
    generation_output,
    pg_ai,
)
from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_client,
    pg_engine,
)


pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

CONTENDERS = 6


def abandon(pg, application_id, *, count=2, token=None, expired=True):
    token = token or new_token()
    started = utc_now() - timedelta(seconds=settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS + 60 if expired else 0)
    with pg() as db:
        db.execute(
            update(JobApplication)
            .where(JobApplication.id == application_id)
            .values(
                processing_status="pending",
                processing_token=token,
                processing_started_at=started,
                processing_attempts=1,
                generation_count=count,
            )
        )
        db.commit()
    return token


def stored(pg, application_id):
    with pg() as db:
        return db.get(JobApplication, application_id)


def interrupted_events(pg, application_id):
    with pg() as db:
        return list(
            db.scalars(
                select(JobApplicationEvent).where(
                    JobApplicationEvent.application_id == application_id,
                    JobApplicationEvent.event_type == "generation_interrupted",
                )
            )
        )


def run_together(*targets):
    barrier = threading.Barrier(len(targets))
    results = [None] * len(targets)
    errors = []

    def runner(index, target):
        try:
            barrier.wait()
            results[index] = target()
        except BaseException as exc:  # reported below
            errors.append(exc)

    threads = [threading.Thread(target=runner, args=(i, t)) for i, t in enumerate(targets)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, errors
    return results


def finalise_with(pg, application_id, token, reason="save_failed"):
    def call():
        with pg() as db:
            return generation.finalize_interrupted(
                db,
                application_id,
                reason=reason,
                guard=[JobApplication.processing_token == token],
                actor_user_id=None,
            )

    return call


def test_concurrent_finalisations_refund_exactly_once(pg, pg_client, pg_ai):
    application_id, _ = created_application(pg)
    token = abandon(pg, application_id, count=2)

    results = run_together(*[finalise_with(pg, application_id, token)] * CONTENDERS)

    assert sorted(results) == [False] * (CONTENDERS - 1) + [True]
    row = stored(pg, application_id)
    assert row.processing_status == "generation_interrupted"
    assert row.processing_token is None
    assert row.generation_count == 1
    [event] = interrupted_events(pg, application_id)
    assert event.details == {"generation_number": 2, "reason": "save_failed", "refunded": True}
    assert pg_ai.calls == 0


def test_concurrent_recovery_passes_refund_exactly_once(pg, pg_client, pg_ai):
    application_id, _ = created_application(pg)
    abandon(pg, application_id, count=3)

    results = run_together(*[lambda: run_recovery_pass(session_factory=pg)] * CONTENDERS)

    assert sum(r.finalized for r in results) == 1
    assert sum(r.recovered for r in results) == 0
    assert sum(r.errors for r in results) == 0
    assert stored(pg, application_id).generation_count == 2
    [event] = interrupted_events(pg, application_id)
    assert event.details == {"generation_number": 3, "reason": "abandoned", "refunded": True}
    assert pg_ai.calls == 0


def test_request_path_and_recoverers_refund_exactly_once(pg, pg_client, pg_ai):
    application_id, _ = created_application(pg)
    token = abandon(pg, application_id, count=2)

    contenders = [finalise_with(pg, application_id, token)] * 3 + [
        lambda: run_recovery_pass(session_factory=pg).finalized == 1
    ] * 3
    results = run_together(*contenders)

    assert results.count(True) == 1
    assert stored(pg, application_id).generation_count == 1
    assert len(interrupted_events(pg, application_id)) == 1


def test_completion_and_finalisation_race_has_one_coherent_winner(pg, pg_client, pg_ai):
    """The original worker saving its content and a finaliser over the
    same claim: exactly one wins, and the state matches the winner."""

    application_id, headers = created_application(pg)
    token = abandon(pg, application_id, count=1)
    content = {"cover_letter": "A synthetic letter.", "fit_points": []}

    def save():
        with pg() as db:
            return generation._save_success(
                db,
                application_id,
                token,
                content,
                actor_user_id=_requester(pg, application_id),
                generation_number=1,
            )

    saved, finalised = run_together(save, finalise_with(pg, application_id, token))

    assert saved != finalised
    row = stored(pg, application_id)
    types = event_types(pg, application_id)
    if saved:
        assert row.processing_status == "generated"
        assert (row.content_version, row.generation_count) == (1, 1)
        assert "generation_interrupted" not in types
    else:
        assert row.processing_status == "generation_interrupted"
        assert (row.content, row.content_version, row.generation_count) == (None, 0, 0)
        assert "generation_completed" not in types


def _requester(pg, application_id):
    with pg() as db:
        from app.models import Candidate

        return db.scalar(
            select(Candidate.user_id)
            .join(JobApplication, JobApplication.candidate_id == Candidate.id)
            .where(JobApplication.id == application_id)
        )


def test_late_original_worker_cannot_overwrite_an_interruption(pg, pg_client, pg_ai):
    """Recovery finalises while the original request's AI call is still
    running; the late result is discarded and nothing is refunded twice."""

    application_id, headers = created_application(pg)
    pg_ai.output = generation_output("A late letter.")

    def recovery_during_ai_call():
        # Age the request's own claim past the timeout, then recover.
        with pg() as db:
            db.execute(
                update(JobApplication)
                .where(JobApplication.id == application_id)
                .values(
                    processing_started_at=utc_now()
                    - timedelta(seconds=settings.PROCESSING_RECOVERY_TIMEOUT_SECONDS + 60)
                )
            )
            db.commit()
        assert run_recovery_pass(session_factory=pg).finalized == 1

    pg_ai.hook = recovery_during_ai_call

    with TestClient(app) as client:
        response = client.post(f"{ENDPOINT}/{application_id}/generate", headers=headers, json={"content_version": 0})

    assert response.status_code == 200
    assert response.json()["processing_status"] == "generation_interrupted"
    row = stored(pg, application_id)
    assert (row.content, row.content_version, row.generation_count) == (None, 0, 0)
    assert pg_ai.calls == 1  # the candidate's own call; recovery made none
    types = event_types(pg, application_id)
    assert types.count("generation_interrupted") == 1
    assert "generation_completed" not in types
