"""
Atomic processing claims with fencing tokens.

A record that needs processing (a CV document or a job description)
carries two internal columns:

* ``processing_token``: NULL when nobody is processing the record,
  otherwise a random token owned by the one request doing the work.
* ``processing_started_at``: when that request claimed it (renewed
  at stage boundaries; recovery treats an old value as abandoned).
* ``processing_attempts``: attempts started for the current content.

New records are inserted already claimed (``new_claim_values``), so a
record is owned from the moment it exists and every crash leaves a
claim that recovery can find (app.services.processing.recovery).

Every step is a single conditional UPDATE, which PostgreSQL and SQLite
both execute atomically, so there is no gap between checking and
writing:

* ``claim``: ``... WHERE status = :expected AND token IS NULL``.
  Exactly one concurrent caller gets a row back; the others get None
  and must not do the work.
* ``write_if_owner``: ``... WHERE token = :token``. If the record was
  claimed by someone else in the meantime (for example a newer job
  description edit replaced the token), nothing is written and False
  is returned: a stale result can never overwrite newer data.

Each function commits, so after it returns the session holds no
transaction, connection or lock. Callers must not keep reading ORM
attributes across these calls; they work with the plain values passed
in and returned.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session


logger = logging.getLogger(__name__)


def new_token() -> str:
    return uuid.uuid4().hex


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_claim_values() -> dict:
    """Column values that start attempt 1 of a new claim.

    Used when inserting a record (or replacing its content) so it is
    owned from the start. Read ``processing_token`` from the result to
    run the work.
    """

    return {
        "processing_token": new_token(),
        "processing_started_at": utc_now(),
        "processing_attempts": 1,
    }


def claim(
    db: Session,
    model,
    record_id: int,
    *,
    expected_status: str,
    returning: tuple = (),
) -> tuple[str, Any] | None:
    """
    Atomically claim a record for processing.

    Returns ``(token, row)`` where ``row`` holds the ``returning``
    columns read in the same statement, or None if the record is not
    in ``expected_status`` or is already claimed.
    """

    token = new_token()

    statement = (
        update(model)
        .where(
            model.id == record_id,
            model.processing_status == expected_status,
            model.processing_token.is_(None),
        )
        .values(
            processing_token=token,
            processing_started_at=utc_now(),
            processing_attempts=model.processing_attempts + 1,
        )
        .returning(model.id, *returning)
        .execution_options(synchronize_session=False)
    )

    row = db.execute(statement).first()
    db.commit()

    if row is None:
        return None

    return token, row


def claim_for_retry(
    db: Session,
    model,
    record_id: int,
    *,
    from_statuses: tuple[str, ...],
    resume_status: str,
    extra_where: tuple = (),
    returning: tuple = (),
) -> tuple[str, Any] | None:
    """Atomically claim a FAILED record for a user-requested retry.

    Like ``claim``, one conditional UPDATE: the record must be in one of
    ``from_statuses`` and unclaimed (plus ``extra_where``). It is moved
    to ``resume_status`` with a new token, so a crash during the retry
    leaves an ordinary claim that recovery resumes. The failure reason
    is cleared. Concurrent retries: exactly one gets a row back.
    """

    token = new_token()

    statement = (
        update(model)
        .where(
            model.id == record_id,
            model.processing_status.in_(from_statuses),
            model.processing_token.is_(None),
            *extra_where,
        )
        .values(
            processing_status=resume_status,
            processing_failure_reason=None,
            processing_token=token,
            processing_started_at=utc_now(),
            processing_attempts=model.processing_attempts + 1,
        )
        .returning(model.id, *returning)
        .execution_options(synchronize_session=False)
    )

    row = db.execute(statement).first()

    if row is None:
        # Roll back anything the caller added (an AI usage reservation):
        # a refused retry costs nothing.
        db.rollback()
        return None

    db.commit()
    return token, row


def write_if_owner(
    db: Session,
    model,
    record_id: int,
    token: str,
    *,
    release: bool,
    **values,
) -> bool:
    """
    Write processing results only if ``token`` still owns the record.

    ``release=True`` clears the claim (the final write of a run).
    Returns False, writing nothing, if the claim was lost.
    """

    if release:
        values["processing_token"] = None
        values["processing_started_at"] = None

    statement = (
        update(model)
        .where(model.id == record_id, model.processing_token == token)
        .values(**values)
        .execution_options(synchronize_session=False)
    )

    written = db.execute(statement).rowcount == 1
    db.commit()

    return written


def log_stale_result(operation: str, **context) -> None:
    logger.warning(
        "Stale processing result discarded",
        extra={"operation": operation, **context},
    )


def log_already_claimed(operation: str, **context) -> None:
    logger.info(
        "Processing already claimed",
        extra={"operation": operation, **context},
    )
