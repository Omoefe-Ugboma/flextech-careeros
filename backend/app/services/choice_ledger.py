"""Withdrawals and CV deletions, kept outside the database.

Restoring an older database backup would undo them: sharing a person had
stopped would start again, a CV they had deleted would come back. This
file, on the volume next to the CV files, says what to do again:
``python -m scripts.reapply_choices`` (then ``--execute``).

Each line holds a record's id, its creation time and when the choice was
made: no name, address or content. The creation time is compared too,
because after a restore a NEW record can receive an old one's id.

A choice is never refused because this file cannot be written: that is
logged as an error, which raises an alert.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Candidate, CandidateOrganizationAccess, CVDocument, DocumentChunk, JobApplication
from app.services import legal_hold

logger = logging.getLogger(__name__)

LEDGER = Path("storage/ops/withdrawn-choices.jsonl")
KINDS = {
    "sharing_stopped": (CandidateOrganizationAccess, "requested_at"),
    "application_withdrawn": (JobApplication, "created_at"),
    "cv_deleted": (CVDocument, "created_at"),
}


def _utc(value: datetime) -> datetime:
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def note(kind: str, record_id: int, created_at: datetime) -> None:
    """Call after the change is committed."""
    assert kind in KINDS
    line = json.dumps(
        {
            "kind": kind,
            "id": record_id,
            "created_at": _utc(created_at).isoformat(),
            "at": datetime.now(timezone.utc).isoformat(),
        }
    )
    try:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as file:
            file.write(line + "\n")
            file.flush()
            os.fsync(file.fileno())
    except OSError as exc:
        logger.error(
            "A withdrawal could not be noted for use after a restore",
            extra={"kind": kind, "record_id": record_id, "error_type": type(exc).__name__},
        )


def entries() -> list[tuple[str, int, datetime, datetime]]:
    """A damaged line stops the read: skipping it would undo a choice."""
    if not LEDGER.exists():
        return []
    found = []
    for number, line in enumerate(LEDGER.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if row["kind"] not in KINDS:
                raise ValueError
            found.append(
                (
                    row["kind"],
                    int(row["id"]),
                    datetime.fromisoformat(row["created_at"]),
                    datetime.fromisoformat(row["at"]),
                )
            )
        except (ValueError, KeyError, TypeError):
            raise ValueError(f"Line {number} of the withdrawals ledger cannot be read.") from None
    return found


def undone(db: Session) -> list[tuple[str, int]]:
    """The choices the database no longer reflects."""
    result = []
    for kind, record_id, created_at, at in entries():
        model, created = KINDS[kind]
        record = db.get(model, record_id)
        if record is None or _utc(getattr(record, created)) != created_at or (kind, record_id) in result:
            continue
        if kind == "sharing_stopped" and (
            # Shared again later, by a new decision: that one stands.
            record.access_status != "granted" or (record.granted_at and _utc(record.granted_at) > at)
        ):
            continue
        if kind == "application_withdrawn" and record.status == "withdrawn":
            continue
        result.append((kind, record_id))
    return result


def reapply(db: Session) -> tuple[list[tuple[str, int]], dict[tuple[str, int], str]]:
    """(done, not done and why). Uses the candidate's own actions, so the
    usual history is written."""
    from app.services.candidate_access_service import update_candidate_access_decision
    from app.services.job_application.service import withdraw_application

    done, left = [], {}
    for kind, record_id in undone(db):
        record = db.get(KINDS[kind][0], record_id)
        owner = db.scalar(select(Candidate.user_id).where(Candidate.id == record.candidate_id))
        try:
            if kind == "sharing_stopped":
                update_candidate_access_decision(
                    db, access_request_id=record_id, candidate_owner_user_id=owner, decision="revoked"
                )
            elif kind == "application_withdrawn":
                withdraw_application(db, user_id=owner, application_id=record_id)
            elif legal_hold.is_held(db, owner):
                left[(kind, record_id)] = "legal_hold"
                continue
            elif db.scalar(select(JobApplication.id).where(JobApplication.cv_document_id == record_id).limit(1)):
                left[(kind, record_id)] = "used_by_an_application"
                continue
            else:
                db.execute(delete(DocumentChunk).where(DocumentChunk.cv_document_id == record_id))
                path = record.file_path
                db.delete(record)
                db.commit()
                from app.services.account_deletion import _remove_file

                _remove_file(path)
            done.append((kind, record_id))
        except Exception as exc:
            db.rollback()
            logger.error("A withdrawal could not be repeated", extra={"kind": kind, "error_type": type(exc).__name__})
            left[(kind, record_id)] = "error"
    return done, left
