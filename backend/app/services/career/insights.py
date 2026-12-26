"""Read-only insights for one candidate: dashboard, analytics, activity,
notifications and skill gap.

Every figure is counted from the candidate's own rows. Nothing here
calls the AI or writes to the database (except reading preferences).
Recommendations are deterministic sentences built from the counts, so
they can be explained and never invent facts.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ApplicationTrackingEvent,
    Candidate,
    CandidateJobMatch,
    CVDocument,
    InterviewPreparation,
    JobApplication,
    JobApplicationEvent,
    JobDescription,
    SavedJob,
    UserPreference,
)
from app.models.employer_application import EmployerApplication, EmployerApplicationEvent
from app.models.user import User
from app.schemas.career import (
    ActivityItem,
    Analytics,
    CountByKey,
    Dashboard,
    DashboardApplications,
    DashboardCVs,
    DashboardJobs,
    NextAction,
    Notification,
    NotificationList,
    NotificationPreferences,
    RecentDocument,
    SeriesPoint,
    SkillGap,
    SkillGapItem,
    SkillGapJob,
    TopMatch,
)
from app.services.employer_applications import STAGE_LABELS
from app.services.career.profile import (
    calculate_completeness,
    candidate_skills,
    load_details,
)

PROCESSING_CV = {"uploaded", "text_extracted"}
FAILED_CV = {"failed", "extraction_failed"}
APPLICATION_STATUSES = ("draft", "approved", "withdrawn")
TRACKING_ORDER = ("submitted", "interview", "offer", "rejected")


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def published_jobs_count(db: Session) -> int:
    return (
        db.scalar(
            select(func.count(JobDescription.id)).where(
                JobDescription.visibility_status == "published",
                JobDescription.processing_status == "processed",
            )
        )
        or 0
    )


def latest_matches(db: Session, candidate: Candidate) -> list[tuple[CandidateJobMatch, JobDescription]]:
    """The newest match per job for this candidate, newest first."""
    rows = db.execute(
        select(CandidateJobMatch, JobDescription)
        .join(JobDescription, JobDescription.id == CandidateJobMatch.job_description_id)
        .where(CandidateJobMatch.candidate_id == candidate.id)
        .order_by(CandidateJobMatch.created_at.desc(), CandidateJobMatch.id.desc())
    ).all()
    seen: set[int] = set()
    result = []
    for match, job in rows:
        if job.id in seen:
            continue
        seen.add(job.id)
        result.append((match, job))
    return result


def _skills(match: CandidateJobMatch) -> dict:
    """The skill results of a match, flattened.

    The matcher (services/matching/skill_matcher.py) nests them as
    ``skills.required_skills.{matched_skills, missing_skills,
    required_skill_coverage}`` and ``skills.preferred_skills.
    {matched_preferred_skills, missing_preferred_skills}``.
    """
    skills = (match.match_results or {}).get("skills") or {}
    required = skills.get("required_skills") or {}
    preferred = skills.get("preferred_skills") or {}
    return {
        "matched_skills": required.get("matched_skills") or [],
        "missing_skills": required.get("missing_skills") or [],
        "required_skill_coverage": required.get("required_skill_coverage"),
        "matched_preferred_skills": preferred.get("matched_preferred_skills") or [],
        "missing_preferred_skills": preferred.get("missing_preferred_skills") or [],
    }


def latest_tracking_stages(db: Session, application_ids: Iterable[int]) -> dict[int, str]:
    ids = list(application_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(ApplicationTrackingEvent)
        .where(
            ApplicationTrackingEvent.application_id.in_(ids),
            ApplicationTrackingEvent.stage != "note",
        )
        .order_by(
            ApplicationTrackingEvent.occurred_on,
            ApplicationTrackingEvent.created_at,
            ApplicationTrackingEvent.id,
        )
    ).scalars()
    stages: dict[int, str] = {}
    for event in rows:
        stages[event.application_id] = event.stage
    return stages


def _applications(db: Session, candidate: Candidate) -> list[JobApplication]:
    return list(db.scalars(select(JobApplication).where(JobApplication.candidate_id == candidate.id)))


def _cvs(db: Session, candidate: Candidate) -> list[CVDocument]:
    return list(
        db.scalars(
            select(CVDocument)
            .where(CVDocument.candidate_id == candidate.id)
            .order_by(CVDocument.created_at.desc(), CVDocument.id.desc())
        )
    )


# ---------------------------------------------------------------- dashboard


def build_dashboard(db: Session, user: User, candidate: Candidate | None) -> Dashboard:
    completeness = calculate_completeness(candidate).percent
    available = published_jobs_count(db)

    if candidate is None:
        return Dashboard(
            has_profile=False,
            full_name=None,
            profile_completeness=completeness,
            cvs=DashboardCVs(total=0, approved=0, awaiting_review=0, processing=0, failed=0, has_active=False),
            jobs=DashboardJobs(available=available, saved=0, matched=0, average_match=None, best_match=None),
            applications=DashboardApplications(total=0, by_status=[], awaiting_review=0, by_stage=[]),
            interview_preparations=0,
            recent_documents=[],
            top_matches=[],
            next_actions=[
                NextAction(
                    key="create_profile",
                    title="Create your candidate profile",
                    description="Add your name and contact details to start using CareerOS.",
                    href="/profile",
                )
            ],
            top_missing_skills=[],
        )

    cvs = _cvs(db, candidate)
    approved = [cv for cv in cvs if cv.review_status == "approved"]
    awaiting_review = [cv for cv in cvs if cv.processing_status == "processed" and cv.review_status == "pending_review"]
    processing = [cv for cv in cvs if cv.processing_status in PROCESSING_CV]
    failed = [cv for cv in cvs if cv.processing_status in FAILED_CV]
    has_active = any(cv.is_active and cv.review_status == "approved" for cv in cvs)

    saved = db.scalar(select(func.count(SavedJob.id)).where(SavedJob.candidate_id == candidate.id)) or 0
    matches = latest_matches(db, candidate)
    scores = [m.match_score for m, _ in matches if m.match_score is not None]

    applications = _applications(db, candidate)
    status_counts = Counter(app.status for app in applications)
    app_awaiting = [
        app for app in applications if app.status == "draft" and app.processing_status == "generated" and app.content
    ]
    stages = latest_tracking_stages(db, [a.id for a in applications if a.status == "approved"])
    stage_counts = Counter(stages.values())

    preps = (
        db.scalar(select(func.count(InterviewPreparation.id)).where(InterviewPreparation.candidate_id == candidate.id))
        or 0
    )

    missing = Counter()
    for match, _job in matches:
        for skill in _skills(match).get("missing_skills") or []:
            missing[skill] += 1

    top_matches = [
        TopMatch(
            job_description_id=job.id,
            job_title=job.job_title,
            company_name=job.company_name,
            score=match.match_score,
            matched_skills=len(_skills(match).get("matched_skills") or []),
            missing_skills=len(_skills(match).get("missing_skills") or []),
        )
        for match, job in sorted(
            matches, key=lambda pair: pair[0].match_score if pair[0].match_score is not None else -1, reverse=True
        )[:5]
    ]

    actions: list[NextAction] = []
    if completeness < 80:
        actions.append(
            NextAction(
                key="complete_profile",
                title="Complete your profile",
                description=f"Your profile is {completeness}% complete. Add skills, experience and preferences.",
                href="/profile",
            )
        )
    if not cvs:
        actions.append(
            NextAction(
                key="upload_cv",
                title="Upload your CV",
                description="Upload a PDF or DOCX CV so CareerOS can extract your experience and skills.",
                href="/cv",
            )
        )
    if awaiting_review:
        actions.append(
            NextAction(
                key="review_cv",
                title="Review your extracted CV",
                description=f"{len(awaiting_review)} CV{'s are' if len(awaiting_review) != 1 else ' is'} ready for your review and approval.",
                href="/cv",
            )
        )
    if approved and not has_active:
        actions.append(
            NextAction(
                key="activate_cv",
                title="Choose an active CV",
                description="Select which approved CV CareerOS should use for matching and applications.",
                href="/cv",
            )
        )
    if has_active and not matches and available:
        actions.append(
            NextAction(
                key="match_jobs",
                title="Match your CV against jobs",
                description=f"{available} published job{'s' if available != 1 else ''} available to match against.",
                href="/jobs",
            )
        )
    if app_awaiting:
        actions.append(
            NextAction(
                key="review_applications",
                title="Review prepared applications",
                description=f"{len(app_awaiting)} application{'s are' if len(app_awaiting) != 1 else ' is'} waiting for your review.",
                href="/applications",
            )
        )
    if stage_counts.get("interview") and not preps:
        actions.append(
            NextAction(
                key="prepare_interview",
                title="Prepare for your interview",
                description="Generate questions grounded in your CV and the job's requirements.",
                href="/interviews",
            )
        )

    return Dashboard(
        has_profile=True,
        full_name=candidate.full_name,
        profile_completeness=completeness,
        cvs=DashboardCVs(
            total=len(cvs),
            approved=len(approved),
            awaiting_review=len(awaiting_review),
            processing=len(processing),
            failed=len(failed),
            has_active=has_active,
        ),
        jobs=DashboardJobs(
            available=available,
            saved=saved,
            matched=len(matches),
            average_match=round(sum(scores) / len(scores), 1) if scores else None,
            best_match=max(scores) if scores else None,
        ),
        applications=DashboardApplications(
            total=len(applications),
            by_status=[CountByKey(key=key, count=status_counts.get(key, 0)) for key in APPLICATION_STATUSES],
            awaiting_review=len(app_awaiting),
            by_stage=[CountByKey(key=key, count=stage_counts.get(key, 0)) for key in TRACKING_ORDER],
        ),
        interview_preparations=preps,
        recent_documents=[
            RecentDocument(
                id=cv.id,
                original_filename=cv.original_filename,
                processing_status=cv.processing_status,
                review_status=cv.review_status,
                created_at=cv.created_at,
            )
            for cv in cvs[:5]
        ],
        top_matches=top_matches,
        next_actions=actions,
        top_missing_skills=[CountByKey(key=k, count=v) for k, v in missing.most_common(6)],
    )


# ---------------------------------------------------------------- activity

EVENT_TITLES = {
    "created": "Application started",
    "generation_requested": "AI preparation requested",
    "generation_completed": "Application content prepared",
    "generation_failed": "Application preparation failed",
    "generation_interrupted": "Application preparation interrupted",
    "content_edited": "Application edited",
    "approved": "Application approved",
    "approval_invalidated": "Approval cleared by a change",
    "withdrawn": "Application withdrawn",
}

STAGE_TITLES = {
    "submitted": "Recorded as submitted",
    "interview": "Interview recorded",
    "offer": "Offer recorded",
    "rejected": "Rejection recorded",
    "note": "Note added",
}


def build_activity(db: Session, candidate: Candidate | None, limit: int = 30) -> list[ActivityItem]:
    if candidate is None:
        return []

    items: list[ActivityItem] = []

    for cv in _cvs(db, candidate)[:limit]:
        items.append(
            ActivityItem(
                id=f"cv-{cv.id}-uploaded",
                kind="cv",
                title="CV uploaded",
                detail=cv.original_filename,
                href="/cv",
                occurred_at=_aware(cv.created_at),
            )
        )
        if cv.reviewed_at and cv.review_status in {"approved", "rejected"}:
            items.append(
                ActivityItem(
                    id=f"cv-{cv.id}-{cv.review_status}",
                    kind="cv",
                    title="CV approved" if cv.review_status == "approved" else "CV rejected",
                    detail=cv.original_filename,
                    href="/cv",
                    occurred_at=_aware(cv.reviewed_at),
                )
            )

    applications = {app.id: app for app in _applications(db, candidate)}
    if applications:
        job_titles = dict(
            db.execute(
                select(JobDescription.id, JobDescription.job_title).where(
                    JobDescription.id.in_({a.job_description_id for a in applications.values()})
                )
            ).all()
        )
        events = db.scalars(
            select(JobApplicationEvent)
            .where(JobApplicationEvent.application_id.in_(list(applications)))
            .order_by(JobApplicationEvent.occurred_at.desc())
            .limit(limit)
        )
        for event in events:
            app = applications.get(event.application_id)
            items.append(
                ActivityItem(
                    id=f"app-event-{event.id}",
                    kind="application",
                    title=EVENT_TITLES.get(event.event_type, event.event_type.replace("_", " ").capitalize()),
                    detail=job_titles.get(app.job_description_id) if app else None,
                    href=f"/applications/{event.application_id}",
                    occurred_at=_aware(event.occurred_at),
                )
            )
        tracking = db.scalars(
            select(ApplicationTrackingEvent)
            .where(ApplicationTrackingEvent.application_id.in_(list(applications)))
            .order_by(ApplicationTrackingEvent.created_at.desc())
            .limit(limit)
        )
        for event in tracking:
            app = applications.get(event.application_id)
            items.append(
                ActivityItem(
                    id=f"tracking-{event.id}",
                    kind="tracking",
                    title=STAGE_TITLES.get(event.stage, event.stage),
                    detail=job_titles.get(app.job_description_id) if app else None,
                    href=f"/applications/{event.application_id}",
                    occurred_at=_aware(event.created_at),
                )
            )

    for match, job in latest_matches(db, candidate)[:limit]:
        score = f" ({match.match_score:.0f}%)" if match.match_score is not None else ""
        items.append(
            ActivityItem(
                id=f"match-{match.id}",
                kind="match",
                title=f"Matched against a job{score}",
                detail=job.job_title,
                href="/jobs",
                occurred_at=_aware(match.created_at),
            )
        )

    for prep in db.scalars(
        select(InterviewPreparation)
        .where(InterviewPreparation.candidate_id == candidate.id)
        .order_by(InterviewPreparation.created_at.desc())
        .limit(limit)
    ):
        items.append(
            ActivityItem(
                id=f"interview-{prep.id}",
                kind="interview",
                title="Interview preparation created",
                detail=prep.job_title,
                href=f"/interviews/{prep.id}",
                occurred_at=_aware(prep.created_at),
            )
        )

    items.sort(key=lambda item: item.occurred_at, reverse=True)
    return items[:limit]


# ---------------------------------------------------------- notifications

NOTIFY_EVENTS = {
    "generation_completed": "success",
    "generation_failed": "error",
    "generation_interrupted": "warning",
    "approval_invalidated": "warning",
}


def get_preferences(db: Session, user: User) -> UserPreference | None:
    return db.get(UserPreference, user.id)


def notification_settings(pref: UserPreference | None) -> NotificationPreferences:
    try:
        return NotificationPreferences.model_validate((pref.notification_settings if pref else None) or {})
    except ValueError:
        return NotificationPreferences()


def build_notifications(
    db: Session, user: User, candidate: Candidate | None, today: date | None = None
) -> NotificationList:
    if candidate is None:
        return NotificationList(unread_count=0, items=[])

    pref = get_preferences(db, user)
    settings = notification_settings(pref)
    read_at = _aware(pref.notifications_read_at) if pref and pref.notifications_read_at else None
    today = today or datetime.now(timezone.utc).date()

    items: list[Notification] = []

    def add(
        item_id: str,
        kind: str,
        title: str,
        detail: str | None,
        href: str | None,
        when: datetime,
        level: str,
        always_unread: bool = False,
    ) -> None:
        when = _aware(when)
        unread = always_unread or read_at is None or when > read_at
        items.append(
            Notification(
                id=item_id,
                kind=kind,
                title=title,
                detail=detail,
                href=href,
                occurred_at=when,
                unread=unread,
                level=level,
            )
        )

    if settings.processing_updates:
        for cv in _cvs(db, candidate)[:20]:
            if cv.processing_status == "processed" and cv.review_status == "pending_review":
                add(
                    f"cv-{cv.id}-ready",
                    "cv",
                    "CV ready for review",
                    cv.original_filename,
                    "/cv",
                    cv.created_at,
                    "success",
                )
            elif cv.processing_status in FAILED_CV:
                add(
                    f"cv-{cv.id}-failed",
                    "cv",
                    "CV processing failed",
                    cv.original_filename,
                    "/cv",
                    cv.created_at,
                    "error",
                )

    applications = {app.id: app for app in _applications(db, candidate)}
    if applications and settings.application_updates:
        titles = dict(
            db.execute(
                select(JobDescription.id, JobDescription.job_title).where(
                    JobDescription.id.in_({a.job_description_id for a in applications.values()})
                )
            ).all()
        )
        for event in db.scalars(
            select(JobApplicationEvent)
            .where(
                JobApplicationEvent.application_id.in_(list(applications)),
                JobApplicationEvent.event_type.in_(list(NOTIFY_EVENTS)),
            )
            .order_by(JobApplicationEvent.occurred_at.desc())
            .limit(30)
        ):
            app = applications.get(event.application_id)
            add(
                f"app-event-{event.id}",
                "application",
                EVENT_TITLES.get(event.event_type, event.event_type),
                titles.get(app.job_description_id) if app else None,
                f"/applications/{event.application_id}",
                event.occurred_at,
                NOTIFY_EVENTS[event.event_type],
            )

    if applications and settings.application_updates:
        for event, sent in db.execute(
            select(EmployerApplicationEvent, EmployerApplication)
            .join(EmployerApplication, EmployerApplication.id == EmployerApplicationEvent.employer_application_id)
            .where(
                EmployerApplication.application_id.in_(list(applications)),
                EmployerApplicationEvent.kind == "stage_changed",
            )
            .order_by(EmployerApplicationEvent.occurred_at.desc())
            .limit(30)
        ):
            add(
                f"employer-event-{event.id}",
                "application",
                f"Employer update: {STAGE_LABELS.get(event.stage, event.stage)}",
                titles.get(applications[sent.application_id].job_description_id),
                f"/applications/{sent.application_id}",
                event.occurred_at,
                "success" if event.stage in ("interview", "offer", "hired") else "info",
            )

    if applications and settings.follow_up_reminders:
        for event in db.scalars(
            select(ApplicationTrackingEvent).where(
                ApplicationTrackingEvent.application_id.in_(list(applications)),
                ApplicationTrackingEvent.follow_up_on.is_not(None),
                ApplicationTrackingEvent.follow_up_done.is_(False),
                ApplicationTrackingEvent.follow_up_on <= today,
            )
        ):
            when = datetime.combine(event.follow_up_on, datetime.min.time(), tzinfo=timezone.utc)
            add(
                f"follow-up-{event.id}",
                "reminder",
                "Follow-up due",
                event.note[:120] if event.note else None,
                f"/applications/{event.application_id}",
                when,
                "warning",
                always_unread=True,
            )

    items.sort(key=lambda item: item.occurred_at, reverse=True)
    items = items[:40]
    return NotificationList(unread_count=sum(1 for i in items if i.unread), items=items)


def mark_notifications_read(db: Session, user: User) -> None:
    pref = get_preferences(db, user)
    now = datetime.now(timezone.utc)
    if pref is None:
        db.add(UserPreference(user_id=user.id, notifications_read_at=now, notification_settings={}))
    else:
        pref.notifications_read_at = now
    db.commit()


def save_notification_settings(db: Session, user: User, settings: NotificationPreferences) -> NotificationPreferences:
    pref = get_preferences(db, user)
    if pref is None:
        db.add(UserPreference(user_id=user.id, notification_settings=settings.model_dump()))
    else:
        pref.notification_settings = settings.model_dump()
    db.commit()
    return settings


# ---------------------------------------------------------------- analytics


def _bucket(value: date, start: date, weekly: bool) -> date:
    if not weekly:
        return value
    return value - timedelta(days=(value - start).days % 7)


def _series(dates: Iterable[datetime], start: date, end: date, weekly: bool) -> list[SeriesPoint]:
    counts = Counter()
    for value in dates:
        day = _aware(value).date()
        if start <= day <= end:
            counts[_bucket(day, start, weekly)] += 1
    step = 7 if weekly else 1
    points = []
    current = start
    while current <= end:
        points.append(SeriesPoint(period=current, count=counts.get(current, 0)))
        current += timedelta(days=step)
    return points


def build_analytics(db: Session, candidate: Candidate | None, days: int, today: date | None = None) -> Analytics:
    end = today or datetime.now(timezone.utc).date()
    start = end - timedelta(days=days - 1)
    weekly = days > 31

    if candidate is None:
        empty = _series([], start, end, weekly)
        return Analytics(
            days=days,
            cv_uploads=empty,
            matches_run=empty,
            applications_created=empty,
            application_status=[],
            application_stages=[],
            match_score_bands=[],
            interview_readiness=[],
            totals={},
        )

    since = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    cv_dates = db.scalars(
        select(CVDocument.created_at).where(CVDocument.candidate_id == candidate.id, CVDocument.created_at >= since)
    ).all()
    match_dates = db.scalars(
        select(CandidateJobMatch.created_at).where(
            CandidateJobMatch.candidate_id == candidate.id, CandidateJobMatch.created_at >= since
        )
    ).all()
    applications = _applications(db, candidate)
    app_dates = [a.created_at for a in applications if _aware(a.created_at) >= since]

    status_counts = Counter(a.status for a in applications)
    stages = Counter(latest_tracking_stages(db, [a.id for a in applications if a.status == "approved"]).values())

    bands = Counter()
    for match, _job in latest_matches(db, candidate):
        score = match.match_score
        if score is None:
            bands["unscored"] += 1
        elif score >= 75:
            bands["75-100"] += 1
        elif score >= 50:
            bands["50-74"] += 1
        elif score >= 25:
            bands["25-49"] += 1
        else:
            bands["0-24"] += 1

    readiness = Counter()
    for prep in db.scalars(select(InterviewPreparation).where(InterviewPreparation.candidate_id == candidate.id)):
        total = len((prep.questions or {}).get("questions") or [])
        answers = prep.answers or {}
        ready = sum(1 for a in answers.values() if isinstance(a, dict) and a.get("status") == "ready")
        practising = sum(1 for a in answers.values() if isinstance(a, dict) and a.get("status") == "practising")
        readiness["ready"] += ready
        readiness["practising"] += practising
        readiness["not_started"] += max(total - ready - practising, 0)

    return Analytics(
        days=days,
        cv_uploads=_series(cv_dates, start, end, weekly),
        matches_run=_series(match_dates, start, end, weekly),
        applications_created=_series(app_dates, start, end, weekly),
        application_status=[CountByKey(key=k, count=status_counts.get(k, 0)) for k in APPLICATION_STATUSES],
        application_stages=[CountByKey(key=k, count=stages.get(k, 0)) for k in TRACKING_ORDER],
        match_score_bands=[
            CountByKey(key=k, count=bands.get(k, 0)) for k in ("75-100", "50-74", "25-49", "0-24", "unscored")
        ],
        interview_readiness=[
            CountByKey(key=k, count=readiness.get(k, 0)) for k in ("ready", "practising", "not_started")
        ],
        totals={
            "cv_uploads": len(cv_dates),
            "matches_run": len(match_dates),
            "applications_created": len(app_dates),
        },
    )


# ---------------------------------------------------------------- skill gap


def build_skill_gap(db: Session, candidate: Candidate) -> SkillGap:
    skills = candidate_skills(db, candidate)
    details = load_details(candidate)
    saved_ids = set(db.scalars(select(SavedJob.job_description_id).where(SavedJob.candidate_id == candidate.id)))

    required = Counter()
    preferred = Counter()
    titles: dict[str, list[str]] = {}
    strengths = Counter()
    jobs: list[SkillGapJob] = []

    matches = latest_matches(db, candidate)
    for match, job in matches:
        result = _skills(match)
        missing_required = list(result.get("missing_skills") or [])
        missing_preferred = list(result.get("missing_preferred_skills") or [])
        matched = list(result.get("matched_skills") or [])
        for skill in missing_required:
            required[skill] += 1
            titles.setdefault(skill, []).append(job.job_title)
        for skill in missing_preferred:
            preferred[skill] += 1
            titles.setdefault(skill, []).append(job.job_title)
        for skill in matched:
            strengths[skill] += 1
        jobs.append(
            SkillGapJob(
                job_description_id=job.id,
                job_title=job.job_title,
                company_name=job.company_name,
                score=match.match_score,
                required_coverage=result.get("required_skill_coverage"),
                matched_skills=matched,
                missing_required=missing_required,
                missing_preferred=missing_preferred,
                saved=job.id in saved_ids,
            )
        )

    all_missing = set(required) | set(preferred)
    missing_items = sorted(
        (
            SkillGapItem(
                skill=skill,
                jobs_requiring=required.get(skill, 0),
                jobs_preferring=preferred.get(skill, 0),
                job_titles=sorted(set(titles.get(skill, [])))[:5],
            )
            for skill in all_missing
        ),
        key=lambda item: (-item.jobs_requiring, -item.jobs_preferring, item.skill.lower()),
    )

    recommendations: list[str] = []
    total = len(matches)
    if not skills:
        recommendations.append(
            "Approve a CV or add skills to your profile so CareerOS can compare them with job requirements."
        )
    if total == 0:
        recommendations.append("Match your CV against jobs on the Jobs page to see which skills employers ask for.")
    for item in missing_items[:3]:
        if item.jobs_requiring:
            recommendations.append(
                f"{item.skill} is required by {item.jobs_requiring} of the {total} job{'s' if total != 1 else ''} "
                "you matched. If you have used it, add evidence of it to your CV; otherwise consider learning it."
            )
        elif item.jobs_preferring:
            recommendations.append(
                f"{item.skill} is a preferred skill in {item.jobs_preferring} job{'s' if item.jobs_preferring != 1 else ''}; "
                "it can strengthen an application but is not required."
            )
    if strengths:
        top = ", ".join(skill for skill, _ in strengths.most_common(3))
        recommendations.append(f"Your strongest matched skills are {top}. Lead with evidence of them in applications.")

    return SkillGap(
        candidate_skills=skills,
        target_roles=details.preferences.target_roles,
        jobs_analysed=total,
        missing_skills=missing_items[:30],
        strengths=[CountByKey(key=k, count=v) for k, v in strengths.most_common(12)],
        jobs=sorted(jobs, key=lambda j: j.score if j.score is not None else -1, reverse=True),
        recommendations=recommendations,
    )
