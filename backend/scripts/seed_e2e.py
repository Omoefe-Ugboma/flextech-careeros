"""Seed the synthetic dataset for the browser acceptance suite.

    APP_ENV=test DATABASE_URL=.../careeros_e2e E2E_PASSWORD=... \\
        python -m scripts.seed_e2e

Fictional people and organisations only (example.com addresses). It
refuses to run unless APP_ENV is "test" and the database name ends in
"_e2e", so it can never write to development or production. It expects
an empty, freshly migrated database (scripts/e2e_server.py creates one)
and refuses if any account already exists.

Accounts (all with the E2E_PASSWORD password, all email-verified):

    platform admin   paula.platform@example.com   (granted through the provisioning service, audited)
    company admin    ada.admin@example.com         Northwind Synthetic Ltd (approved)
    recruiter        rita.recruiter@example.com    Northwind Synthetic Ltd
    company admin    bo.admin@example.com          Contoso Synthetic Ltd (approved; isolation checks)
    company admin    pat.pending@example.com       Pending Synthetic Ltd (awaiting review)
    candidate        casey.candidate@example.com   approved CV (Python backend)
    candidate        dana.candidate@example.com    approved CV (data analyst)
    candidate        evan.new@example.com          no profile, no CV (empty states)

Jobs: Northwind has three published jobs and one draft; Contoso has one
published job. Job and CV text use the "Label: value" lines that the
fake AI provider reads (app/integrations/fake_ai.py).
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.engine import make_url

PASSWORD_MIN = 12

PLATFORM_ADMIN = "paula.platform@example.com"
NORTHWIND_ADMIN = "ada.admin@example.com"
RECRUITER = "rita.recruiter@example.com"
CONTOSO_ADMIN = "bo.admin@example.com"
PENDING_ADMIN = "pat.pending@example.com"
CASEY = "casey.candidate@example.com"
DANA = "dana.candidate@example.com"
EVAN = "evan.new@example.com"

CASEY_CV = {
    "full_name": "Casey Candidate",
    "email": CASEY,
    "phone": "+44 20 5555 0101",
    "location": "Leeds, UK",
    "professional_headline": "Backend engineer",
    "professional_summary": "Builds reliable Python services.",
    "skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
    "work_experience": [
        {
            "job_title": "Software Engineer",
            "company": "Example Widgets Ltd",
            "location": "Leeds",
            "start_date": "2021",
            "end_date": "present",
            "responsibilities": ["Built FastAPI payment services", "Ran PostgreSQL migrations"],
        }
    ],
    "education": [
        {"qualification": "BSc", "field_of_study": "Computer Science", "institution": "University of Northfield"}
    ],
    "projects": [],
    "certifications": [],
}
DANA_CV = {
    "full_name": "Dana Candidate",
    "email": DANA,
    "phone": "+44 20 5555 0102",
    "location": "Bristol, UK",
    "professional_headline": "Data analyst",
    "professional_summary": "Turns data into decisions.",
    "skills": ["SQL", "Power BI", "Excel"],
    "work_experience": [
        {
            "job_title": "Data Analyst",
            "company": "Sample Retail Ltd",
            "location": "Bristol",
            "start_date": "2020",
            "end_date": "present",
            "responsibilities": ["Built weekly sales dashboards", "Wrote SQL reports"],
        }
    ],
    "education": [{"qualification": "BA", "field_of_study": "Economics", "institution": "Example University"}],
    "projects": [],
    "certifications": [],
}


def job_text(title: str, required: str, preferred: str, responsibilities: str) -> str:
    return (
        f"{title} at a fictional company (synthetic data).\n"
        f"Required skills: {required}\n"
        f"Preferred skills: {preferred}\n"
        f"Responsibilities: {responsibilities}\n"
        "Employment type: Full-time\n"
    )


def extraction(required: str, preferred: str, responsibilities: str) -> dict:
    split = lambda v, s=",": [p.strip() for p in v.split(s) if p.strip()]  # noqa: E731
    return {
        "required_skills": split(required),
        "preferred_skills": split(preferred),
        "responsibilities": split(responsibilities, ";"),
        "qualifications": [],
        "experience_requirement": None,
        "employment_type": "full-time",
    }


NORTHWIND_JOBS = [
    ("Backend Engineer", "Leeds", "Python, FastAPI, PostgreSQL", "Docker", "Build APIs; Review code", "published"),
    ("Data Analyst", "Bristol", "SQL, Power BI", "Excel", "Build dashboards; Present insights", "published"),
    ("Frontend Developer", "Remote", "React, TypeScript", "CSS", "Build screens; Write tests", "published"),
    ("Platform Engineer (draft)", "Leeds", "Kubernetes, Terraform", "Go", "Run infrastructure", "draft"),
]
CONTOSO_JOBS = [("Contoso Support Engineer", "London", "Linux, SQL", "Python", "Support customers", "published")]


def cv_document_text(cv: dict) -> str:
    lines = [
        f"Name: {cv['full_name']}",
        f"Headline: {cv['professional_headline']}",
        f"Summary: {cv['professional_summary']}",
        f"Skills: {', '.join(cv['skills'])}",
    ]
    for job in cv["work_experience"]:
        lines.append(
            f"Experience: {job['job_title']} | {job['company']} | {job['start_date']} | {job['end_date']} | "
            + "; ".join(job["responsibilities"])
        )
    for item in cv["education"]:
        lines.append(f"Education: {item['qualification']} | {item['field_of_study']} | {item['institution']}")
    return "\n".join(lines)


def build_docx(text: str, path: Path) -> int:
    from docx import Document

    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    document.core_properties.author = "synthetic"
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path.stat().st_size


def refuse(message: str) -> int:
    print(f"Refusing to seed: {message}")
    return 2


def main() -> int:
    from app.core.config import settings

    if settings.APP_ENV != "test":
        return refuse("APP_ENV must be 'test'.")
    database = make_url(settings.DATABASE_URL).database or ""
    if not database.endswith("_e2e"):
        return refuse("the database name must end in '_e2e'.")
    password = os.environ.get("E2E_PASSWORD", "")
    if len(password) < PASSWORD_MIN:
        return refuse(f"set E2E_PASSWORD (at least {PASSWORD_MIN} characters).")

    from app.core.database import SessionLocal
    from app.models import Candidate, CVDocument, JobDescription
    from app.models.organization import Organization
    from app.models.organization_membership import OrganizationMembership
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.password import hash_password
    from scripts import platform_admin_provisioning

    hashed = hash_password(password)
    summary: dict[str, object] = {}

    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(User)):
            return refuse("the database already holds accounts (expected a fresh database).")

        def user(email: str, name: str, role: str | None) -> User:
            record = User(email=email, full_name=name, hashed_password=hashed, is_active=True, is_verified=True)
            db.add(record)
            db.flush()
            if role:
                db.add(UserRole(user_id=record.id, role=role))
            return record

        def organisation(name: str, email: str, verified: bool) -> Organization:
            record = Organization(
                name=name,
                company_email=email,
                website=f"https://{email.split('@')[1]}",
                description="A fictional organisation for automated tests.",
                is_active=True,
                is_verified=verified,
            )
            db.add(record)
            db.flush()
            return record

        def member(person: User, org: Organization, role: str, status: str = "active") -> None:
            db.add(
                OrganizationMembership(user_id=person.id, organization_id=org.id, role=role, membership_status=status)
            )

        def candidate(person: User, cv: dict | None, headline: str | None) -> Candidate:
            record = Candidate(
                user_id=person.id,
                full_name=person.full_name,
                email=person.email,
                phone=cv.get("phone") if cv else None,
                location=cv.get("location") if cv else None,
                professional_headline=headline,
                professional_summary=cv.get("professional_summary") if cv else None,
            )
            db.add(record)
            db.flush()
            if cv:
                stored = f"e2e-{uuid.uuid4().hex}.docx"
                path = Path("storage/cvs") / stored
                size = build_docx(cv_document_text(cv), path)
                db.add(
                    CVDocument(
                        candidate_id=record.id,
                        is_active=True,
                        original_filename=f"{person.full_name.split()[0].lower()}-cv.docx",
                        stored_filename=stored,
                        file_path=path.as_posix(),
                        file_type="docx",
                        file_size=size,
                        processing_status="processed",
                        extracted_data=cv,
                        review_status="approved",
                        approved_data=cv,
                    )
                )
            return record

        def jobs(org: Organization, specs) -> list[int]:
            ids = []
            for title, location, required, preferred, responsibilities, visibility in specs:
                record = JobDescription(
                    organization_id=org.id,
                    company_name=org.name,
                    job_title=title,
                    location=location,
                    original_description=job_text(title, required, preferred, responsibilities),
                    extracted_data=extraction(required, preferred, responsibilities),
                    processing_status="processed",
                    visibility_status=visibility,
                    source="synthetic",
                )
                db.add(record)
                db.flush()
                ids.append(record.id)
            return ids

        user(PLATFORM_ADMIN, "Paula Platform", None)
        northwind = organisation("Northwind Synthetic Ltd", "jobs@northwind.example.com", True)
        contoso = organisation("Contoso Synthetic Ltd", "jobs@contoso.example.com", True)
        pending = organisation("Pending Synthetic Ltd", "jobs@pending.example.com", False)
        member(user(NORTHWIND_ADMIN, "Ada Admin", "company_admin"), northwind, "company_admin")
        member(user(RECRUITER, "Rita Recruiter", None), northwind, "recruiter")
        member(user(CONTOSO_ADMIN, "Bo Admin", "company_admin"), contoso, "company_admin")
        member(user(PENDING_ADMIN, "Pat Pending", "company_admin"), pending, "company_admin", "pending")
        casey = candidate(user(CASEY, "Casey Candidate", "job_seeker"), CASEY_CV, "Backend engineer")
        dana = candidate(user(DANA, "Dana Candidate", "job_seeker"), DANA_CV, "Data analyst")
        user(EVAN, "Evan New", "job_seeker")
        summary["northwind_jobs"] = jobs(northwind, NORTHWIND_JOBS)
        summary["contoso_jobs"] = jobs(contoso, CONTOSO_JOBS)
        db.flush()
        # The platform admin is granted exactly as an operator would.
        platform_admin_provisioning.grant(db, PLATFORM_ADMIN, "Browser acceptance suite", "seed_e2e")
        db.commit()
        summary.update(
            organizations={"northwind": northwind.id, "contoso": contoso.id, "pending": pending.id},
            candidates={"casey": casey.id, "dana": dana.id},
        )

    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
