"""Dashboard, analytics, activity, notifications and skill-gap responses.
Every number is computed from the signed-in user's own records."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class CountByKey(BaseModel):
    key: str
    count: int


class DashboardCVs(BaseModel):
    total: int
    approved: int
    awaiting_review: int
    processing: int
    failed: int
    has_active: bool


class DashboardJobs(BaseModel):
    available: int
    saved: int
    matched: int
    average_match: float | None
    best_match: float | None


class DashboardApplications(BaseModel):
    total: int
    by_status: list[CountByKey]
    awaiting_review: int
    by_stage: list[CountByKey]


class RecentDocument(BaseModel):
    id: int
    original_filename: str
    processing_status: str
    review_status: str
    created_at: datetime


class NextAction(BaseModel):
    key: str
    title: str
    description: str
    href: str


class TopMatch(BaseModel):
    job_description_id: int
    job_title: str
    company_name: str | None
    score: float | None
    matched_skills: int
    missing_skills: int


class Dashboard(BaseModel):
    has_profile: bool
    full_name: str | None
    profile_completeness: int
    cvs: DashboardCVs
    jobs: DashboardJobs
    applications: DashboardApplications
    interview_preparations: int
    recent_documents: list[RecentDocument]
    top_matches: list[TopMatch]
    next_actions: list[NextAction]
    top_missing_skills: list[CountByKey]


class ActivityItem(BaseModel):
    id: str
    kind: str
    title: str
    detail: str | None = None
    href: str | None = None
    occurred_at: datetime


class Notification(ActivityItem):
    unread: bool
    level: str = "info"


class NotificationList(BaseModel):
    unread_count: int
    items: list[Notification]


class NotificationPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    processing_updates: bool = True
    application_updates: bool = True
    follow_up_reminders: bool = True


class SeriesPoint(BaseModel):
    period: date
    count: int


class Analytics(BaseModel):
    days: int
    cv_uploads: list[SeriesPoint]
    matches_run: list[SeriesPoint]
    applications_created: list[SeriesPoint]
    application_status: list[CountByKey]
    application_stages: list[CountByKey]
    match_score_bands: list[CountByKey]
    interview_readiness: list[CountByKey]
    totals: dict[str, int]


class SkillGapItem(BaseModel):
    skill: str
    jobs_requiring: int
    jobs_preferring: int
    job_titles: list[str]


class SkillGapJob(BaseModel):
    job_description_id: int
    job_title: str
    company_name: str | None
    score: float | None
    required_coverage: float | None
    matched_skills: list[str]
    missing_required: list[str]
    missing_preferred: list[str]
    saved: bool


class SkillGap(BaseModel):
    candidate_skills: list[str]
    target_roles: list[str]
    jobs_analysed: int
    missing_skills: list[SkillGapItem]
    strengths: list[CountByKey]
    jobs: list[SkillGapJob]
    recommendations: list[str] = Field(default_factory=list)
