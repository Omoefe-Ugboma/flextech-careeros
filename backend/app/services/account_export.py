"""Personal data export (Feature C).

Builds a ZIP of everything CareerOS holds about the signed-in user:
account, roles, preferences, memberships, the candidate profile, CVs
(records, extracted and approved data, and the original files), saved
jobs, matches, interview preparation, applications with their history,
sharing decisions and the consent history, and AI usage.

Left out on purpose, and listed in the archive's README:
- secrets: password hash, token hashes, processing tokens;
- other people's personal data: organisation staff are named by
  organisation only (the same rule as the consent history);
- derived search data (document chunks and embeddings), which are
  rebuilt from the CV text that is included.

The export is rate limited (EXPORTS_PER_HOUR) and each one is recorded
in the platform audit trail with counts only, never content.
"""

import json
import tempfile
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import IO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Candidate,
    CandidateJobMatch,
    CandidateOrganizationAccess,
    CVDocument,
    InterviewPreparation,
    JobApplication,
    JobDescription,
    SavedJob,
)
from app.models.ai_usage_event import AIUsageEvent
from app.models.application_tracking_event import ApplicationTrackingEvent
from app.models.audit_event import AuditEvent
from app.models.employer_application import EmployerApplication, EmployerApplicationEvent
from app.models.job_application_approval import JobApplicationApproval
from app.models.job_application_event import JobApplicationEvent
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_preference import UserPreference
from app.models.user_role import UserRole
from app.services import audit, consent_history
from app.services.cv.file_service import CV_STORAGE_DIR

EXPORTS_PER_HOUR = 3
FORMAT_VERSION = 1
IN_MEMORY_BYTES = 1024 * 1024

# Never exported, whatever table they appear in.
_SECRET_COLUMNS = {"hashed_password", "processing_token", "job_snapshot_hash", "content_hash"}
# Server-side storage details that mean nothing outside CareerOS.
_INTERNAL_COLUMNS = {"stored_filename", "file_path"}


class ExportRateLimited(Exception):
    pass


def _plain(value):
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _row(obj, *, drop: set[str] = frozenset()) -> dict:
    skip = _SECRET_COLUMNS | _INTERNAL_COLUMNS | set(drop)
    return {c.key: _plain(getattr(obj, c.key)) for c in obj.__table__.columns if c.key not in skip}


def _rows(objs, **kw) -> list[dict]:
    return [_row(o, **kw) for o in objs]


def _stored_cv(cv: CVDocument) -> Path | None:
    storage = CV_STORAGE_DIR.resolve()
    path = Path(cv.file_path).resolve()
    if storage not in path.parents or not path.is_file():
        return None
    return path


def check_rate_limit(db: Session, user: User, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    recent = db.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.action == "user.data_exported",
            AuditEvent.actor_user_id == user.id,
            AuditEvent.created_at >= now - timedelta(hours=1),
        )
    )
    if recent >= EXPORTS_PER_HOUR:
        raise ExportRateLimited()


def _all_history(db: Session, user: User) -> list[dict]:
    items, offset = [], 0
    while True:
        page = consent_history.candidate_history(db, user=user, limit=consent_history.MAX_PAGE, offset=offset)
        items += [{k: _plain(v) for k, v in e.items()} for e in page.items]
        offset += page.limit
        if offset >= page.total:
            return items


def collect(db: Session, user: User) -> tuple[dict, list[tuple[str, Path]]]:
    """The export as JSON-ready sections, and the CV files to include."""
    org_names = dict(db.execute(select(Organization.id, Organization.name)).all())

    data: dict = {
        "account": _row(user),
        "roles": [r.role for r in db.scalars(select(UserRole).where(UserRole.user_id == user.id))],
        "preferences": [_row(p) for p in db.scalars(select(UserPreference).where(UserPreference.user_id == user.id))],
        "organisation_memberships": [
            {**_row(m), "organization_name": org_names.get(m.organization_id)}
            for m in db.scalars(select(OrganizationMembership).where(OrganizationMembership.user_id == user.id))
        ],
        "privacy_notices_accepted": [
            {"accepted_at": _plain(e.created_at), "version": (e.details or {}).get("version")}
            for e in db.scalars(
                select(AuditEvent)
                .where(AuditEvent.action == "user.privacy_notice_accepted", AuditEvent.subject_user_id == user.id)
                .order_by(AuditEvent.id)
            )
        ],
        "ai_usage": _rows(
            db.scalars(select(AIUsageEvent).where(AIUsageEvent.user_id == user.id).order_by(AIUsageEvent.id))
        ),
    }
    files: list[tuple[str, Path]] = []

    candidate = db.scalar(select(Candidate).where(Candidate.user_id == user.id))
    if candidate is None:
        data["candidate_profile"] = None
        return data, files

    cid = candidate.id
    cvs = db.scalars(select(CVDocument).where(CVDocument.candidate_id == cid).order_by(CVDocument.id)).all()
    cv_rows = []
    for cv in cvs:
        row = _row(cv)
        path = _stored_cv(cv)
        if path is not None:
            name = f"cv-files/{cv.id}-{Path(cv.original_filename).name}"
            files.append((name, path))
            row["file_in_archive"] = name
        else:
            row["file_in_archive"] = None
        cv_rows.append(row)

    apps = db.scalars(
        select(JobApplication).where(JobApplication.candidate_id == cid).order_by(JobApplication.id)
    ).all()
    saved = db.scalars(select(SavedJob).where(SavedJob.candidate_id == cid).order_by(SavedJob.id)).all()
    matches = db.scalars(
        select(CandidateJobMatch).where(CandidateJobMatch.candidate_id == cid).order_by(CandidateJobMatch.id)
    ).all()

    # One query for each kind of row, not one per application or job.
    jobs = {
        job.id: job
        for job in db.execute(
            select(JobDescription.id, JobDescription.job_title, JobDescription.organization_id).where(
                JobDescription.id.in_({item.job_description_id for item in [*apps, *saved, *matches]})
            )
        )
    }

    def job_label(job_id):
        job = jobs.get(job_id)
        if job is None:
            return None
        return {"job_title": job.job_title, "organization_name": org_names.get(job.organization_id)}

    app_ids = [a.id for a in apps]

    def by_application(model) -> dict[int, list]:
        grouped = defaultdict(list)
        for row in db.scalars(select(model).where(model.application_id.in_(app_ids)).order_by(model.id)):
            grouped[row.application_id].append(row)
        return grouped

    tracking = by_application(ApplicationTrackingEvent)
    events = by_application(JobApplicationEvent)
    approvals = by_application(JobApplicationApproval)

    # What the employer recorded, its notes included, is about the candidate.
    # Its staff are not named (see the README).
    sent = {s.application_id: s for (s,) in db.execute(
        select(EmployerApplication).where(EmployerApplication.application_id.in_(app_ids)))}  # fmt: skip
    sent_events = defaultdict(list)
    for event in db.scalars(
        select(EmployerApplicationEvent)
        .where(EmployerApplicationEvent.employer_application_id.in_([s.id for s in sent.values()]))
        .order_by(EmployerApplicationEvent.id)
    ):
        sent_events[event.employer_application_id].append(event)

    def employer_view(application_id):
        record = sent.get(application_id)
        if record is None:
            return None
        return {
            **_row(record),
            "organization_name": org_names.get(record.organization_id),
            "events": _rows(sent_events[record.id], drop={"actor_user_id"}),
        }

    applications = []
    for a in apps:
        applications.append(
            {
                **_row(a),
                "job": job_label(a.job_description_id),
                "tracking": _rows(tracking[a.id]),
                "sent_to_employer": employer_view(a.id),
                # Only the candidate acts on their applications; actor ids are theirs.
                "events": _rows(events[a.id], drop={"actor_user_id_snapshot", "application_id_snapshot"}),
                "approvals": _rows(approvals[a.id], drop={"actor_user_id_snapshot", "application_id_snapshot"}),
            }
        )

    data.update(
        {
            "candidate_profile": _row(candidate),
            "cv_documents": cv_rows,
            "saved_jobs": [{**_row(s), "job": job_label(s.job_description_id)} for s in saved],
            "job_matches": [{**_row(m), "job": job_label(m.job_description_id)} for m in matches],
            "interview_preparations": _rows(
                db.scalars(
                    select(InterviewPreparation)
                    .where(InterviewPreparation.candidate_id == cid)
                    .order_by(InterviewPreparation.id)
                )
            ),
            "applications": applications,
            # Staff identities are not the candidate's data: organisation only.
            "sharing": [
                {**_row(s, drop={"requested_by_user_id"}), "organization_name": org_names.get(s.organization_id)}
                for s in db.scalars(
                    select(CandidateOrganizationAccess)
                    .where(CandidateOrganizationAccess.candidate_id == cid)
                    .order_by(CandidateOrganizationAccess.id)
                )
            ],
            "consent_history": _all_history(db, user),
        }
    )
    data["_counts"] = {"applications": len(app_ids), "cv_documents": len(cvs)}
    return data, files


README = """CareerOS personal data export
=============================

data.json holds everything CareerOS stores about your account, as of
{generated_at} (format version {version}). cv-files/ holds the CV files
you uploaded that are still stored.

Not included, on purpose:
- passwords and security tokens (we store only one-way hashes, and these
  are never released);
- the names of individual organisation staff (organisations are named);
- search indexes derived from your CV text (the text itself is included).

Questions about your data: contact the CareerOS team through the
address on the website.
"""


def build_zip(db: Session, user: User, now: datetime | None = None) -> IO[bytes]:
    """The archive as an open file at its start. Beyond 1 MB it is on
    disk, not in memory: it can hold every CV the user uploaded. The file
    has no name anyone could open and disappears when it is closed."""
    now = now or datetime.now(timezone.utc)
    data, files = collect(db, user)
    counts = data.pop("_counts", {})
    payload = {"format_version": FORMAT_VERSION, "generated_at": now.isoformat(), **data}

    buffer = tempfile.SpooledTemporaryFile(max_size=IN_MEMORY_BYTES)  # noqa: SIM115 (the caller closes it)
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", README.format(generated_at=now.isoformat(), version=FORMAT_VERSION))
        archive.writestr("data.json", json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        for name, path in files:
            archive.write(path, arcname=name)

    audit.record(
        db,
        "user.data_exported",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"files": len(files), **counts},
        now=now,
    )
    db.commit()
    buffer.seek(0)
    return buffer
