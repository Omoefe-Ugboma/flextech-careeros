"""Fill a demonstration CareerOS with a realistic, fully fictional dataset.

    python -m scripts.seed_showcase seed  --synthetic-data-only
    python -m scripts.seed_showcase check --synthetic-data-only
    python -m scripts.seed_showcase reset --synthetic-data-only            (shows what would go)
    python -m scripts.seed_showcase reset --synthetic-data-only --execute

``seed`` adds what is missing and never changes a record that exists, so
it can be repeated. It drives the application's own functions, so their
checks all apply. ``reset`` removes only the accounts and organisations
listed in showcase_data.py and what belongs to them.

No AI request is made (written content stands in for the AI, inside this
process only, and passes the same evidence checks), no email is sent and
no alert is raised. Each account gets its own random password, which is
hashed and forgotten: visitors open the demo without one
(app/services/auth/demo.py), and scripts/demo_credentials.py can issue one.

Append-only history cannot be deleted by design: after a reset it stays
with its links cleared, as when an account is deleted. The security log
(audit_events) always carries the real time. The other dates are spread
over the previous weeks when a row is inserted.

Plan and report: docs/demo/.
"""

from __future__ import annotations

import io
import logging
import re
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import delete, event, func, select, update

from scripts.demo_credentials import unknown_password_hash
from scripts.showcase_data import (
    APPLICATIONS,
    CANDIDATES,
    INTERVIEWS,
    JOBS,
    ORGANIZATIONS,
    SHARING,
    STAFF,
)

COMMANDS = ("seed", "check", "reset")
# Beside the CV files while a seed runs. Still there afterwards: the run was
# interrupted, and only a reset is sure to repair what it left.
MARKER = Path("storage/showcase-seeding")
FICTIONAL_JOB = "This is a fictional vacancy created for the CareerOS demonstration. Please do not apply."


class ShowcaseError(Exception):
    """A reason to stop, safe to print."""


def candidate_emails() -> dict[str, str]:
    return {key: person["cv"]["email"] for key, person in CANDIDATES.items()}


def account_emails() -> list[str]:
    return [*candidate_emails().values(), *(email for _, email, _, _ in STAFF.values())]


# --- Text built from the data -------------------------------------------------


def job_text(job: dict) -> str:
    def bullets(items):
        return "\n".join(f"- {item}" for item in items)

    parts = [
        job["about"],
        f"What you will do\n{bullets(job['responsibilities'])}",
        f"What you need\n{bullets(job['required'])}",
    ]
    if job["preferred"]:
        parts.append(f"Good to have\n{bullets(job['preferred'])}")
    if job["qualifications"]:
        parts.append(f"Qualifications\n{bullets(job['qualifications'])}")
    if job["experience"]:
        parts.append(f"Experience\n{job['experience']}")
    parts.append(f"Contract\n{job['employment_type']}")
    parts.append(FICTIONAL_JOB)
    return "\n\n".join(parts)


def cv_file(cv: dict | None) -> bytes:
    """A Word CV, or one without any readable text when ``cv`` is None."""
    from docx import Document

    document = Document()
    document.core_properties.author = "synthetic"
    if cv is not None:
        document.add_heading(cv["full_name"], level=0)
        document.add_paragraph(cv["professional_headline"])
        document.add_paragraph(f"{cv['email']} | {cv['phone']} | {cv['location']}")
        document.add_heading("Profile", level=1)
        document.add_paragraph(cv["professional_summary"])
        document.add_heading("Skills", level=1)
        document.add_paragraph(", ".join(cv["skills"]))
        document.add_heading("Experience", level=1)
        for role in cv["work_experience"]:
            document.add_heading(f"{role['job_title']}, {role['company']}, {role['location']}", level=2)
            document.add_paragraph(f"{role['start_date']} - {role['end_date']}")
            for line in role["responsibilities"]:
                document.add_paragraph(line, style="List Bullet")
        document.add_heading("Education", level=1)
        for item in cv["education"]:
            document.add_paragraph(f"{item['qualification']}, {item['institution']}")
            document.add_paragraph(f"Subject: {item['field_of_study']}, {item['start_date']} - {item['end_date']}")
        if cv["projects"]:
            document.add_heading("Projects", level=1)
            for item in cv["projects"]:
                document.add_paragraph(f"{item['name']}: {item['description']} ({', '.join(item['technologies'])})")
        if cv["certifications"]:
            document.add_heading("Certificates", level=1)
            for item in cv["certifications"]:
                document.add_paragraph(f"{item['name']}, {item['issuing_organization']}, {item['date_obtained']}")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def cv_version(person: dict, index: int) -> dict:
    """An older approved CV shows fewer skills than the current one."""
    cv = person["cv"]
    approved = [i for i, (_, result, _) in enumerate(person["cvs"]) if result == "approved"]
    if index in approved[:-1]:
        return {**cv, "skills": cv["skills"][:-3], "certifications": []}
    return cv


def profile_details(person: dict):
    from app.schemas.profile_details import ProfileDetails

    cv, sections = person["cv"], person["sections"]
    details: dict = {
        "languages": [{"language": name, "proficiency": level} for name, level in person["languages"]],
        "links": [{"label": label, "url": url} for label, url in person["links"]],
        "preferences": person["preferences"] or {},
    }
    if "skills" in sections:
        details["skills"] = cv["skills"]
    if "education" in sections:
        details["education"] = cv["education"]
    if "experience" in sections:
        details["experience"] = [
            {**{k: v for k, v in role.items() if k != "responsibilities"}, "description": ". ".join(role["responsibilities"]) + "."}
            for role in cv["work_experience"]
        ]  # fmt: skip
    if "certifications" in sections:
        details["certifications"] = [
            {"name": c["name"], "issuer": c["issuing_organization"], "year": c["date_obtained"]}
            for c in cv["certifications"]
        ]
    if "projects" in sections:
        details["projects"] = [{"name": p["name"], "description": p["description"]} for p in cv["projects"]]
    return ProfileDetails.model_validate(details)


# --- What stands in for the AI ------------------------------------------------


def _mentions(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()) is not None


def _items(cv_input: dict) -> list[tuple[str, str]]:
    """(label, longest text) of each CV item the AI would have received."""
    return [(item["id"], max(item["fields"].values(), key=len)) for item in cv_input["cv_items"]]


def application_output(letter: str, cv: dict, cv_input: dict, job_input: dict):
    """The written letter, and one fit point for each required skill the CV
    shows in use. validate_generation checks every quote again."""
    from app.schemas.application_generation import ApplicationGenerationOutput

    points = []
    for requirement in job_input["requirements"]:
        if not requirement["id"].startswith(("required_skills", "preferred_skills")):
            continue
        skill = requirement["text"]
        for label, text in _items(cv_input):
            match = re.match(r"work_experience\[(\d+)\]\.responsibilities", label)
            if match and _mentions(text, skill):
                role = cv["work_experience"][int(match.group(1))]
                points.append(
                    {
                        "statement": f"{skill}: used at work as {role['job_title']} at {role['company']}.",
                        "requirement_id": requirement["id"],
                        "evidence": [{"source_id": label, "quote": text}],
                    }
                )
                break
    return ApplicationGenerationOutput.model_validate({"cover_letter": letter, "fit_points": points[:5]})


def interview_output(questions: list[tuple], cv_input: dict):
    from app.schemas.interview_preparation import InterviewPreparationOutput

    items = _items(cv_input)
    result = []
    for category, question, rationale, steps, phrases, _answer, _status in questions:
        labels = []
        for phrase in phrases:
            found = [label for label, text in items if phrase.lower() in text.lower()]
            if not found:
                raise ShowcaseError(f"No CV evidence contains {phrase!r}; fix showcase_data.py.")
            # The most specific evidence: a described duty before a bare skill.
            labels.append(next((label for label in found if "responsibilities" in label), found[0]))
        result.append(
            {
                "category": category,
                "question": question,
                "rationale": rationale,
                "answer_structure": steps,
                "cv_evidence_ids": labels,
            }
        )
    return InterviewPreparationOutput.model_validate({"questions": result})


class _StandIn:
    """What the next "AI" call returns. Raises if an exception is set."""

    def __init__(self) -> None:
        self.make = None

    def __call__(self, *args):
        if self.make is None:
            raise ShowcaseError("An AI call was attempted without written content.")
        make, self.make = self.make, None
        return make(*args)


@contextmanager
def offline(stand_in: _StandIn):
    """For this process and this block only: written content instead of the
    AI, no email provider, no alert channel. Everything is put back."""
    from app.core import alerts
    from app.core.config import settings
    from app.services import ai_usage
    from app.services.career import interview
    from app.services.cv import processing as cv_processing
    from app.services.job_application import generation
    from app.services.job_description import processing as job_processing

    def nothing(*_args, **_kwargs):
        return None

    changes = [
        (cv_processing, "extract_candidate_information", stand_in),
        (job_processing, "extract_job_requirements", stand_in),
        (generation, "generate_application_content", stand_in),
        (interview, "generate_questions", stand_in),
        # No AI call is made, so none is counted as made.
        (ai_usage, "reserve", nothing),
        (alerts, "monitor", SimpleNamespace(failed=nothing, worked=nothing, raise_alert=nothing, record_response=nothing)),
        (settings, "ALERT_WEBHOOK_URL", None),
        (settings, "RESEND_API_KEY", None),
        # Generation refuses to start without a key. This one is not a key,
        # so even an unexpected call could not succeed or cost anything.
        (settings, "OPENAI_API_KEY", "not-a-key-showcase-seed"),
    ]  # fmt: skip
    before = [(target, name, getattr(target, name)) for target, name, _ in changes]
    previous_level = logging.root.manager.disable
    logging.disable(logging.ERROR)  # the deliberate CV failures would log
    try:
        for target, name, value in changes:
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in before:
            setattr(target, name, value)
        logging.disable(previous_level)


# --- Dates --------------------------------------------------------------------


class Clock:
    """The moment a new row belongs to. ``stamp`` fills in dates a service
    left to the database, when the row is inserted."""

    def __init__(self, start: datetime) -> None:
        self.start = start
        self.now = start

    def at(self, day: int, hour: int = 9, minute: int = 0) -> datetime:
        moment = (self.start - timedelta(days=day)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        # Never in the future, and in order when several fall on one day.
        latest = self.start - timedelta(minutes=max(1, (24 - hour) * 2 - minute // 30))
        self.now = min(moment, latest)
        return self.now

    def stamp(self, session, _context, _instances) -> None:
        from app import models
        from app.models.organization_membership import OrganizationMembership
        from app.models.user import User

        columns = {
            User: ("created_at", "updated_at"),
            models.Organization: ("created_at", "updated_at"),
            OrganizationMembership: ("created_at", "updated_at"),
            models.Candidate: ("created_at", "updated_at"),
            models.CVDocument: ("created_at",),
            models.JobDescription: ("created_at",),
            models.ExtractionAttempt: ("finished_at",),
            models.CandidateJobMatch: ("created_at",),
            models.SavedJob: ("created_at",),
            models.JobApplication: ("created_at", "updated_at"),
            models.JobApplicationEvent: ("occurred_at",),
            models.JobApplicationApproval: ("approved_at",),
            models.ApplicationTrackingEvent: ("created_at",),
            models.InterviewPreparation: ("created_at", "updated_at"),
            models.CandidateOrganizationAccess: ("requested_at",),
            models.CandidateAccessAuditEvent: ("occurred_at",),
        }
        for row in session.new:
            for name in columns.get(type(row), ()):
                if getattr(row, name) is None:
                    setattr(row, name, self.now)


# --- The employer's side of an application ------------------------------------

PIPELINE_NOTES = {
    "reviewing": "Meets the main requirements. Reading the cover letter with the hiring manager.",
    "interview": "Invited to interview.",
    "offer": "The panel agreed to make an offer.",
    "not_selected": "Another candidate was a closer fit. Worth contacting for later roles.",
}


def received_applications() -> list[dict]:
    """Applications the candidate sent for a job that is still open."""
    from app.core.config import settings

    if not settings.EMPLOYER_APPLICATIONS_ENABLED:
        return []
    return [
        item
        for item in APPLICATIONS
        if item["state"] == "approved"
        and item["tracking"]
        and JOBS[item["job"]].get("status", "published") == "published"
    ]


def pipeline_steps(item: dict) -> list[tuple[str, int, str]]:
    """The employer's moves that agree with the candidate's own timeline."""
    steps = []
    for stage, day, _note, _follow_up in item["tracking"][1:]:
        wanted = {"note": "reviewing", "rejected": "not_selected"}.get(stage, stage)
        if not steps or wanted not in ("reviewing", steps[-1][0]):
            steps.append((wanted, day, PIPELINE_NOTES[wanted]))
    return steps


# --- Seed ---------------------------------------------------------------------


class Seeder:
    def __init__(self, db, start: datetime) -> None:
        self.db = db
        self.clock = Clock(start)
        self.ai = _StandIn()
        self.created: Counter[str] = Counter()
        self.users: dict = {}
        self.organizations: dict = {}
        self.jobs: dict = {}
        self.candidates: dict = {}

    def run(self) -> Counter[str]:
        self.refuse_foreign_accounts()
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        MARKER.touch(exist_ok=False)
        event.listen(self.db, "before_flush", self.clock.stamp)
        try:
            with offline(self.ai):
                self.seed_organizations()
                self.seed_jobs()
                self.seed_candidates()
                for item in sorted(self.match_plan(), key=lambda i: -i[2]):
                    self.seed_match(*item)
                for item in sorted(APPLICATIONS, key=lambda i: -i["day"]):
                    self.seed_application(item)
                for item in sorted(INTERVIEWS, key=lambda i: -i["day"]):
                    self.seed_interview(item)
                self.seed_received()
                self.seed_sharing()
                self.seed_invitations()
        finally:
            event.remove(self.db, "before_flush", self.clock.stamp)
        MARKER.unlink()
        return self.created

    def set(self, model, record_id: int, **values) -> None:
        """Dates a service set to the current time, on ordinary rows only.
        Append-only rows are never updated (the database refuses)."""
        self.db.execute(update(model).where(model.id == record_id).values(**values))
        self.db.commit()
        self.db.expire_all()

    # Accounts and organisations

    def refuse_foreign_accounts(self) -> None:
        """The addresses cannot receive email, so nobody else can verify
        one. An unverified account or organisation with one was registered
        by a visitor."""
        from app.models.organization import Organization
        from app.models.user import User

        foreign = self.db.scalars(
            select(User.email).where(User.email.in_(account_emails()), User.is_verified.is_(False))
        ).all()
        if foreign:
            raise ShowcaseError(
                f"{len(foreign)} showcase address(es) belong to an unverified account this command did not create."
            )
        emails = [data["email"] for data in ORGANIZATIONS.values()]
        if self.db.scalar(
            select(Organization.id)
            .where(Organization.company_email.in_(emails), Organization.is_verified.is_(False))
            .limit(1)
        ):
            raise ShowcaseError("A showcase address belongs to an organisation this command did not create.")
        if MARKER.exists() or unfinished(self.db):
            raise ShowcaseError("An earlier run was interrupted, or is still running. Run reset --execute, then seed.")

    def user(self, email: str, name: str, role: str | None):
        from app.models.user import User
        from app.models.user_role import UserRole

        record = self.db.scalar(select(User).where(User.email == email))
        if record is None:
            record = User(
                email=email, full_name=name, hashed_password=unknown_password_hash(), is_active=True, is_verified=True
            )
            self.db.add(record)
            self.db.flush()
            if role:
                self.db.add(UserRole(user_id=record.id, role=role))
            self.db.commit()
            self.created["accounts"] += 1
        return record

    def seed_organizations(self) -> None:
        from app.models.organization import Organization
        from app.models.organization_membership import OrganizationMembership

        for key, data in ORGANIZATIONS.items():
            self.clock.at(data["day"])
            record = self.db.scalar(select(Organization).where(Organization.company_email == data["email"]))
            if record is None:
                record = Organization(
                    name=data["name"],
                    company_email=data["email"],
                    website=data["website"],
                    contact_phone=data["phone"],
                    description=data["description"],
                    is_active=True,
                    is_verified=True,
                )
                self.db.add(record)
                self.db.commit()
                self.created["organisations"] += 1
            self.organizations[key] = record
        for key, (name, email, org, role) in STAFF.items():
            self.clock.at(ORGANIZATIONS[org]["day"] - 1, hour=10)
            person = self.user(email, name, role if role == "company_admin" else None)
            self.users[key] = person
            organization = self.organizations[org]
            member = self.db.scalar(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.user_id == person.id,
                    OrganizationMembership.organization_id == organization.id,
                )
            )
            if member is None:
                self.db.add(
                    OrganizationMembership(
                        user_id=person.id, organization_id=organization.id, role=role, membership_status="active"
                    )
                )
                self.db.commit()
                self.created["team members"] += 1

    def seed_invitations(self) -> None:
        """One open invitation each. The link is discarded, so it can never
        be used, and no email is sent. It expires like any other."""
        from app.models.organization_invitation import OrganizationInvitation
        from app.services.organizations import invitations

        for key, data in ORGANIZATIONS.items():
            organization = self.organizations[key]
            exists = self.db.scalar(
                select(OrganizationInvitation.id).where(
                    OrganizationInvitation.organization_id == organization.id,
                    OrganizationInvitation.email == data["invite"],
                )
            )
            if exists is None:
                admin = next(self.users[k] for k, v in STAFF.items() if v[2] == key and v[3] == "company_admin")
                invitations.create_invitation(self.db, organization.id, admin, data["invite"])
                self.db.commit()
                self.created["recruiter invitations"] += 1

    # Jobs

    def seed_jobs(self) -> None:
        from app.api import job_descriptions as api
        from app.models import JobDescription
        from app.schemas.job_description import JobDescriptionCreate, JobDescriptionExtraction

        for key, job in sorted(JOBS.items(), key=lambda pair: -pair[1]["day"]):
            organization, author = self.organizations[job["org"]], self.users[job["by"]]
            wanted = job.get("status", "published")
            record = self.db.scalar(
                select(JobDescription).where(
                    JobDescription.organization_id == organization.id, JobDescription.job_title == job["title"]
                )
            )
            if record is None:
                self.clock.at(job["day"], hour=11)
                extraction = JobDescriptionExtraction(
                    responsibilities=job["responsibilities"],
                    required_skills=job["required"],
                    preferred_skills=job["preferred"],
                    qualifications=job["qualifications"],
                    experience_requirement=job["experience"],
                    employment_type=job["employment_type"],
                )
                self.ai.make = lambda _text, value=extraction: value
                record = api.create_job_description(
                    job_data=JobDescriptionCreate(
                        job_title=job["title"], location=job["location"], original_description=job_text(job)
                    ),
                    organization_id=organization.id,
                    current_user=author,
                    db=self.db,
                )
                # Labelled before anyone can see it.
                record.source = "synthetic"
                self.db.commit()
                self.created["jobs"] += 1
            elif wanted == "published" and record.visibility_status == "archived":
                # Kept and archived by an earlier reset: make it visible again.
                record.visibility_status = "draft"
                self.db.commit()
                self.created["jobs published again"] += 1
            if wanted != "draft" and record.visibility_status == "draft":
                target = dict(job_description_id=record.id, organization_id=organization.id, current_user=author)
                api.publish_job_description(**target, db=self.db)
                if wanted == "archived":
                    api.archive_job_description(**target, db=self.db)
            self.jobs[key] = record

    # Candidates

    def seed_candidates(self) -> None:
        from app.api import candidates as api
        from app.api.jobs import save_job
        from app.models import Candidate, SavedJob
        from app.models.user_preference import UserPreference
        from app.schemas.candidate import CandidateCreate
        from app.services.career.insights import mark_notifications_read
        from app.services.career.profile import save_details

        for key, person in CANDIDATES.items():
            cv = person["cv"]
            self.clock.at(person["day"], hour=8)
            user = self.user(cv["email"], cv["full_name"], "job_seeker")
            self.users[key] = user
            candidate = self.db.scalar(select(Candidate).where(Candidate.user_id == user.id))
            if candidate is None:
                full = person.get("headline", True)
                candidate = api.create_candidate(
                    CandidateCreate(
                        full_name=cv["full_name"],
                        email=cv["email"],
                        phone=cv["phone"] if full else None,
                        location=cv["location"],
                        professional_headline=cv["professional_headline"] if full else None,
                        professional_summary=cv["professional_summary"] if full else None,
                    ),
                    db=self.db,
                    current_user=user,
                )
                save_details(self.db, candidate, profile_details(person))
                self.created["candidate profiles"] += 1
            self.candidates[key] = candidate
            for index, (filename, result, day) in enumerate(person["cvs"]):
                self.seed_cv(user, candidate, cv_version(person, index), filename, result, day)
            newest = min(day for _, _, day in person["cvs"])
            for offset, job in enumerate(person["saved"]):
                exists = self.db.scalar(
                    select(SavedJob.id).where(
                        SavedJob.candidate_id == candidate.id, SavedJob.job_description_id == self.jobs[job].id
                    )
                )
                if exists is None:
                    self.clock.at(max(newest - 1, 0), hour=18, minute=offset * 5)
                    save_job(self.jobs[job].id, current_user=user, db=self.db)
                    self.created["saved jobs"] += 1
            if self.db.get(UserPreference, user.id) is None:
                # Older notifications have been read; the latest are new.
                mark_notifications_read(self.db, user)
                self.db.execute(
                    update(UserPreference)
                    .where(UserPreference.user_id == user.id)
                    .values(notifications_read_at=self.clock.at(10))
                )
                self.db.commit()
                self.db.expire_all()

    def seed_cv(self, user, candidate, cv: dict, filename: str, result: str, day: int) -> None:
        import httpx
        import openai
        from fastapi import UploadFile

        from app.api import candidates as api
        from app.core import release_controls
        from app.core.config import settings
        from app.models import Candidate, CVDocument
        from app.schemas.cv_extraction import CVExtraction

        exists = self.db.scalar(
            select(CVDocument.id).where(
                CVDocument.candidate_id == candidate.id, CVDocument.original_filename == filename
            )
        )
        if exists is not None:
            return

        def extract(_text):
            if result == "ai_failed":
                raise openai.APITimeoutError(request=httpx.Request("POST", "https://showcase.invalid"))
            return CVExtraction.model_validate(cv)

        self.ai.make = None if result == "unreadable" else extract
        self.clock.at(day, hour=12)
        document = api.upload_candidate_cv(
            candidate_id=candidate.id,
            file=UploadFile(filename=filename, file=io.BytesIO(cv_file(None if result == "unreadable" else cv))),
            data_acknowledgement=release_controls.required_acknowledgement(
                settings.DATA_MODE, settings.PRIVACY_NOTICE_VERSION
            ),
            db=self.db,
            current_user=user,
        )
        expected = {"unreadable": "failed", "ai_failed": "extraction_failed"}.get(result, "processed")
        if document.processing_status != expected:
            raise ShowcaseError(f"{filename}: expected {expected}, found {document.processing_status}.")
        self.created["CVs"] += 1
        if result == "approved":
            target = dict(candidate_id=candidate.id, cv_document_id=document.id, db=self.db, current_user=user)
            api.approve_candidate_cv(**target)
            api.activate_candidate_cv(**target)
            self.set(CVDocument, document.id, reviewed_at=self.clock.at(day, hour=12, minute=30))
        self.set(Candidate, candidate.id, updated_at=self.clock.at(day, hour=12, minute=30))

    # Matching, applications and interviews

    def match_plan(self):
        for key, person in CANDIDATES.items():
            for job, day in person["matches"]:
                yield key, job, day

    def seed_match(self, person: str, job: str, day: int) -> None:
        from app.models import CandidateJobMatch
        from app.services.career.profile import active_approved_cv
        from app.services.matching.match_service import run_candidate_job_match

        candidate, record = self.candidates[person], self.jobs[job]
        exists = self.db.scalar(
            select(CandidateJobMatch.id)
            .where(CandidateJobMatch.candidate_id == candidate.id, CandidateJobMatch.job_description_id == record.id)
            .limit(1)
        )
        if exists is not None:
            return
        cv = active_approved_cv(self.db, candidate)
        if cv is None:
            raise ShowcaseError(f"{person} has no active approved CV. Reset the dataset, then seed it again.")
        self.clock.at(day, hour=14)
        run_candidate_job_match(
            self.db,
            candidate_id=candidate.id,
            cv_document_id=cv.id,
            job_description_id=record.id,
            candidate_owner_user_id=self.users[person].id,
        )
        self.created["match assessments"] += 1

    def seed_application(self, item: dict) -> None:
        from app.models import JobApplication
        from app.schemas.application_tracking import TrackingEventCreate
        from app.services.career import tracking
        from app.services.job_application import approval, editing, generation, service
        from app.services.job_application.snapshots import canonical_hash

        person, job, day = item["candidate"], self.jobs[item["job"]], item["day"]
        candidate, user = self.candidates[person], self.users[person]
        exists = self.db.scalar(
            select(JobApplication.id)
            .where(JobApplication.candidate_id == candidate.id, JobApplication.job_description_id == job.id)
            .limit(1)
        )
        if exists is not None:
            return
        cv = CANDIDATES[person]["cv"]
        final = f"Dear hiring team,\n\n{item['letter']}\n\nKind regards,\n{cv['full_name']}"
        opening = f"Dear hiring team,\n\nI am writing to apply for the role of {JOBS[item['job']]['title']}. "
        first = final.replace("Dear hiring team,\n\n", opening) if item.get("edited") else final

        started = self.clock.at(day, hour=15)
        application = service.create_application(self.db, user_id=user.id, job_description_id=job.id)
        application_id = application.id
        generated = self.clock.at(day, hour=15, minute=4)
        self.ai.make = lambda cv_input, job_input: application_output(first, cv, cv_input, job_input)
        generation.generate_for_candidate(
            self.db, user_id=user.id, application_id=application_id, expected_content_version=0
        )
        dates = {"generated_at": generated, "updated_at": generated}

        def current():
            self.db.expire_all()
            return self.db.get(JobApplication, application_id)

        application = current()
        if application.processing_status != "generated" or not application.content["fit_points"]:
            raise ShowcaseError(f"{person} / {item['job']}: the written content did not pass the evidence checks.")
        if item.get("edited"):
            dates["edited_at"] = dates["updated_at"] = self.clock.at(day, hour=15, minute=40)
            editing.update_content(
                self.db,
                user_id=user.id,
                application_id=application_id,
                expected_content_version=application.content_version,
                cover_letter=final,
                fit_point_ids=[point["id"] for point in application.content["fit_points"]],
            )
            application = current()
        if item["state"] == "approved":
            dates["updated_at"] = self.clock.at(day, hour=16)
            approval.approve_application(
                self.db,
                user_id=user.id,
                application_id=application_id,
                expected_content_version=application.content_version,
                expected_content_hash=canonical_hash(application.content),
                acknowledged_job_hash=None,
            )
        elif item["state"] == "withdrawn":
            dates["withdrawn_at"] = dates["updated_at"] = self.clock.at(item["withdrawn_day"], hour=10)
            service.withdraw_application(self.db, user_id=user.id, application_id=application_id)
        for index, (stage, when, note, follow_up) in enumerate(item["tracking"]):
            moment = self.clock.at(when, hour=17, minute=index * 5)
            tracking.record_event(
                self.db,
                current(),
                TrackingEventCreate(
                    stage=stage,
                    occurred_on=moment.date(),
                    note=note,
                    follow_up_on=None if follow_up is None else (self.clock.start - timedelta(days=follow_up)).date(),
                ),
            )
        self.set(JobApplication, application_id, created_at=started, **dates)
        self.created["applications"] += 1
        self.created["application progress entries"] += len(item["tracking"])

    def seed_received(self) -> None:
        """The same applications as the employer sees them, moved along by
        the job's own recruiter. Only while that feature is switched on."""
        from app.models import JobApplication, JobApplicationApproval
        from app.services import employer_applications as pipeline

        real_now, pipeline._now = pipeline._now, lambda: self.clock.now
        try:
            for item in sorted(received_applications(), key=lambda i: -i["tracking"][0][1]):
                user, job = self.users[item["candidate"]], self.jobs[item["job"]]
                application = self.db.scalar(
                    select(JobApplication)
                    .where(
                        JobApplication.candidate_id == self.candidates[item["candidate"]].id,
                        JobApplication.job_description_id == job.id,
                        JobApplication.status == "approved",
                    )
                    .limit(1)
                )
                if application is None or pipeline.sent_record(self.db, application.id) is not None:
                    continue
                application_id = application.id
                version = self.db.get(JobApplicationApproval, application.current_approval_id).content_version
                self.clock.at(item["tracking"][0][1], hour=17)
                pipeline.send(self.db, user=user, application_id=application_id, content_version=version)
                record, stage = pipeline.sent_record(self.db, application_id), "received"
                for wanted, day, note in pipeline_steps(item):
                    self.clock.at(day, hour=16)
                    pipeline.change_stage(
                        self.db,
                        job.organization_id,
                        record.id,
                        actor=self.users[JOBS[item["job"]]["by"]],
                        expected=stage,
                        stage=wanted,
                        note=note,
                    )
                    stage = wanted
                self.created["applications received by employers"] += 1
        finally:
            pipeline._now = real_now

    def seed_interview(self, item: dict) -> None:
        from app.models import InterviewPreparation
        from app.schemas.interview_preparation import InterviewPreparationUpdate
        from app.services.career import interview

        person, job = item["candidate"], self.jobs[item["job"]]
        candidate = self.candidates[person]
        exists = self.db.scalar(
            select(InterviewPreparation.id)
            .where(
                InterviewPreparation.candidate_id == candidate.id,
                InterviewPreparation.job_description_id == job.id,
            )
            .limit(1)
        )
        if exists is not None:
            return
        self.clock.at(item["day"], hour=19)
        self.ai.make = lambda cv_input, _job_input: interview_output(item["questions"], cv_input)
        record = interview.create_preparation(self.db, candidate, job.id, user_id=self.users[person].id)
        answers = {
            f"q{number}": {"answer": question[5] or "", "status": question[6]}
            for number, question in enumerate(item["questions"], start=1)
            if question[6] != "not_started"
        }
        interview.update_preparation(
            self.db, record, InterviewPreparationUpdate.model_validate({"notes": item["notes"], "answers": answers})
        )
        self.set(InterviewPreparation, record.id, updated_at=self.clock.at(max(item["day"] - 1, 0), hour=20))
        self.created["interview preparations"] += 1

    # Consent

    def seed_sharing(self) -> None:
        from app.models import CandidateOrganizationAccess as Access
        from app.services.candidate_access_service import (
            create_candidate_access_request,
            update_candidate_access_decision,
        )

        steps = []
        for org, recruiter, person, asked, outcome, decided, revoked in SHARING:
            pair = (self.candidates[person].id, self.organizations[org].id)
            exists = self.db.scalar(
                select(Access.id).where(Access.candidate_id == pair[0], Access.organization_id == pair[1])
            )
            if exists is not None:
                continue
            steps.append((asked, 10, pair, "ask", self.users[recruiter].id))
            if decided is not None:
                first = "rejected" if outcome == "rejected" else "granted"
                steps.append((decided, 13, pair, first, self.users[person].id))
            if revoked is not None:
                steps.append((revoked, 13, pair, "revoked", self.users[person].id))
        # In date order, so the history reads in the order it happened.
        for day, hour, pair, step, user_id in sorted(steps, key=lambda s: (-s[0], s[1])):
            moment = self.clock.at(day, hour=hour)
            if step == "ask":
                create_candidate_access_request(
                    self.db, candidate_id=pair[0], organization_id=pair[1], requested_by_user_id=user_id
                )
                self.created["profile sharing requests"] += 1
                continue
            access_id = self.db.scalar(
                select(Access.id).where(Access.candidate_id == pair[0], Access.organization_id == pair[1])
            )
            update_candidate_access_decision(
                self.db, access_request_id=access_id, candidate_owner_user_id=user_id, decision=step
            )
            column = {"granted": "granted_at", "revoked": "revoked_at"}.get(step)
            if column:
                self.set(Access, access_id, **{column: moment})


# --- Check --------------------------------------------------------------------


def showcase_ids(db) -> tuple[list[int], list[int], list[int], list[int]]:
    """Users, candidates, organisations and jobs of the dataset."""
    from app.models import Candidate, JobDescription
    from app.models.organization import Organization
    from app.models.user import User

    users = list(db.scalars(select(User.id).where(User.email.in_(account_emails()), User.is_verified.is_(True))))
    emails = [data["email"] for data in ORGANIZATIONS.values()]
    organizations = list(
        db.scalars(
            select(Organization.id).where(Organization.company_email.in_(emails), Organization.is_verified.is_(True))
        )
    )
    candidates = list(db.scalars(select(Candidate.id).where(Candidate.user_id.in_(users))))
    jobs = list(db.scalars(select(JobDescription.id).where(JobDescription.organization_id.in_(organizations))))
    return users, candidates, organizations, jobs


def unfinished(db) -> int:
    """Records an interrupted run left half-made. Crash recovery would send
    such a CV or job to the paid AI once it is ten minutes old."""
    from app import models

    _, candidates, _, jobs = showcase_ids(db)

    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    return (
        count(
            models.CVDocument,
            models.CVDocument.candidate_id.in_(candidates),
            models.CVDocument.processing_status.in_(("uploaded", "text_extracted")),
        )
        + count(
            models.JobDescription,
            models.JobDescription.id.in_(jobs),
            models.JobDescription.processing_status == "pending",
        )
        + count(
            models.JobApplication,
            models.JobApplication.candidate_id.in_(candidates),
            models.JobApplication.processing_status == "pending",
        )
    )


def expected_counts() -> dict[str, int]:
    return {
        "accounts": len(account_emails()),
        "organisations": len(ORGANIZATIONS),
        "team members": len(STAFF),
        "published jobs": sum(1 for job in JOBS.values() if job.get("status", "published") == "published"),
        "candidate profiles": len(CANDIDATES),
        "CVs": sum(len(p["cvs"]) for p in CANDIDATES.values()),
        "approved CVs": sum(result == "approved" for p in CANDIDATES.values() for _, result, _ in p["cvs"]),
        "match assessments": sum(len(p["matches"]) for p in CANDIDATES.values()),
        "saved jobs": sum(len(p["saved"]) for p in CANDIDATES.values()),
        "applications": len(APPLICATIONS),
        "approved applications": sum(a["state"] == "approved" for a in APPLICATIONS),
        "application progress entries": sum(len(a["tracking"]) for a in APPLICATIONS),
        "applications received by employers": len(received_applications()),
        "interview preparations": len(INTERVIEWS),
        "interview preparations with notes": sum(bool(i["notes"]) for i in INTERVIEWS),
        "profile sharing requests": len(SHARING),
        "answered sharing requests": sum(outcome != "pending" for _, _, _, _, outcome, _, _ in SHARING),
    }


def actual_counts(db) -> dict[str, int]:
    from app import models
    from app.core.config import settings
    from app.models.employer_application import EmployerApplication
    from app.models.organization_membership import OrganizationMembership

    users, candidates, organizations, jobs = showcase_ids(db)

    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    def owned(model) -> int:
        return count(model, model.candidate_id.in_(candidates))

    applications = select(models.JobApplication.id).where(models.JobApplication.candidate_id.in_(candidates))
    published = (
        models.JobDescription.id.in_(jobs),
        models.JobDescription.visibility_status == "published",
        models.JobDescription.source == "synthetic",
    )
    return {
        "accounts": len(users),
        "organisations": len(organizations),
        "team members": count(OrganizationMembership, OrganizationMembership.organization_id.in_(organizations)),
        "published jobs": count(models.JobDescription, *published),
        "candidate profiles": len(candidates),
        "CVs": owned(models.CVDocument),
        "approved CVs": count(
            models.CVDocument,
            models.CVDocument.candidate_id.in_(candidates),
            models.CVDocument.review_status == "approved",
        ),
        "match assessments": owned(models.CandidateJobMatch),
        "saved jobs": owned(models.SavedJob),
        "applications": owned(models.JobApplication),
        "approved applications": count(
            models.JobApplication,
            models.JobApplication.candidate_id.in_(candidates),
            models.JobApplication.status == "approved",
        ),
        "application progress entries": count(
            models.ApplicationTrackingEvent, models.ApplicationTrackingEvent.application_id.in_(applications)
        ),
        "applications received by employers": count(
            EmployerApplication, EmployerApplication.application_id.in_(applications)
        )
        if settings.EMPLOYER_APPLICATIONS_ENABLED
        else 0,
        "interview preparations": owned(models.InterviewPreparation),
        "interview preparations with notes": count(
            models.InterviewPreparation,
            models.InterviewPreparation.candidate_id.in_(candidates),
            func.length(models.InterviewPreparation.notes) > 0,
        ),
        "profile sharing requests": count(
            models.CandidateOrganizationAccess,
            models.CandidateOrganizationAccess.organization_id.in_(organizations),
        ),
        "answered sharing requests": count(
            models.CandidateOrganizationAccess,
            models.CandidateOrganizationAccess.organization_id.in_(organizations),
            models.CandidateOrganizationAccess.access_status != "pending",
        ),
    }


def check(db) -> int:
    """More than expected is fine (visitors add records); less is not."""
    actual = actual_counts(db)
    missing = 0
    for name, wanted in expected_counts().items():
        short = actual[name] < wanted
        missing += short
        print(f"  {'MISSING' if short else 'ok':8} {name}: {actual[name]} (dataset has {wanted})")
    broken = unfinished(db)
    if broken:
        print(f"  UNFINISHED records: {broken}")
    if MARKER.exists():
        print("The last seed was interrupted, or is still running. Run reset --execute, then seed.")
        return 1
    if missing or broken:
        print("The dataset is incomplete. Run seed; if it is still incomplete, run reset --execute and seed again.")
        return 1
    print("The dataset is complete.")
    return 0


# --- Reset --------------------------------------------------------------------


def reset(db, *, execute: bool) -> int:
    from app import models
    from app.models.organization import Organization
    from app.models.organization_membership import OrganizationMembership
    from app.models.user import User
    from app.services import legal_hold
    from app.services.account_deletion import _remove_file

    users, candidates, organizations, jobs = showcase_ids(db)
    if any(legal_hold.is_held(db, user_id) for user_id in users):
        raise ShowcaseError("A showcase account is under a legal hold. Nothing was removed.")

    # Anything another person has attached to these records is theirs: the
    # job or organisation it needs is kept.
    Access = models.CandidateOrganizationAccess
    kept_jobs: set[int] = set()
    for model in (models.JobApplication, models.CandidateJobMatch, models.SavedJob, models.InterviewPreparation):
        kept_jobs |= set(
            db.scalars(
                select(model.job_description_id).where(
                    model.job_description_id.in_(jobs), model.candidate_id.not_in(candidates)
                )
            )
        )
    # Other members' postings: only this command labels a job synthetic.
    joined = select(OrganizationMembership.organization_id).where(
        OrganizationMembership.organization_id.in_(organizations), OrganizationMembership.user_id.not_in(users)
    )
    others_jobs = set(
        db.scalars(
            select(models.JobDescription.id).where(
                models.JobDescription.organization_id.in_(joined), models.JobDescription.source != "synthetic"
            )
        )
    )
    kept_jobs -= others_jobs
    jobs = [job for job in jobs if job not in others_jobs]
    kept_organizations = set(
        db.scalars(select(models.JobDescription.organization_id).where(models.JobDescription.id.in_(kept_jobs)))
    )
    kept_organizations |= set(
        db.scalars(
            select(Access.organization_id).where(
                Access.organization_id.in_(organizations), Access.candidate_id.not_in(candidates)
            )
        )
    )
    kept_organizations |= set(db.scalars(joined))
    # A request to share records who asked, and the database keeps them.
    kept_users = set(
        db.scalars(
            select(Access.requested_by_user_id).where(
                Access.requested_by_user_id.in_(users), Access.candidate_id.not_in(candidates)
            )
        )
    )

    print("Showcase records found:")
    for name, number in actual_counts(db).items():
        print(f"  {name}: {number}")
    if kept_jobs or kept_organizations or kept_users:
        print(
            f"Kept because other people use them: {len(kept_jobs)} job(s, archived), "
            f"{len(kept_organizations)} organisation(s), {len(kept_users)} account(s)."
        )
    if not execute:
        print("Nothing was removed. Add --execute to remove them.")
        return 0

    files = list(db.scalars(select(models.CVDocument.file_path).where(models.CVDocument.candidate_id.in_(candidates))))
    Job = models.JobDescription
    # Candidates first: their applications hold the jobs in place.
    db.execute(delete(models.Candidate).where(models.Candidate.id.in_(candidates)))
    db.execute(delete(Job).where(Job.id.in_(jobs), Job.id.not_in(kept_jobs)))
    db.execute(update(Job).where(Job.id.in_(kept_jobs)).values(visibility_status="archived"))
    db.execute(
        delete(Organization).where(Organization.id.in_(organizations), Organization.id.not_in(kept_organizations))
    )
    db.execute(delete(User).where(User.id.in_(users), User.id.not_in(kept_users)))
    # All of it, or none of it. Files only once the database agrees.
    db.commit()
    removed = sum(1 for path in files if _remove_file(path))
    MARKER.unlink(missing_ok=True)
    print(f"Removed. CV files deleted: {removed}. Append-only history was kept, without links.")
    return 0


# --- Command ------------------------------------------------------------------


def main(argv: list[str], *, start: datetime | None = None) -> int:
    commands = [a for a in argv if not a.startswith("--")]
    unknown = {a for a in argv if a.startswith("--")} - {"--synthetic-data-only", "--execute"}
    if len(commands) != 1 or commands[0] not in COMMANDS or unknown:
        print("Usage: python -m scripts.seed_showcase seed|check|reset --synthetic-data-only [--execute]")
        return 2
    if "--synthetic-data-only" not in argv:
        print("Refusing to run: pass --synthetic-data-only to confirm this database may hold demo data.")
        return 2

    from app.core import release_controls
    from app.core.config import settings

    if settings.DATA_MODE != release_controls.DEMO:
        print("Refusing to run: this server is not in demonstration mode.")
        return 2
    command = commands[0]

    from app.core.database import SessionLocal

    with SessionLocal() as db:
        try:
            if command == "check":
                return check(db)
            if command == "reset":
                return reset(db, execute="--execute" in argv)
            created = Seeder(db, start or datetime.now(timezone.utc)).run()
        except ShowcaseError as problem:
            db.rollback()
            print(f"Stopped: {problem}")
            return 1
    if created:
        print("Created:")
        for name, number in created.items():
            print(f"  {name}: {number}")
    else:
        print("The showcase dataset is already present; nothing changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
