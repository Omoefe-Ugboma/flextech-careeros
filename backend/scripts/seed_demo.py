"""Seed a CareerOS database with synthetic demo data.

Creates, once (re-running changes nothing that already exists):
- a verified job seeker, "Alex Synthetic", with an approved CV;
- a verified company administrator and the verified organisation
  "Demo Widgets Ltd", with four published jobs;
- the CV file itself, generated from the same synthetic data.

All data is fictional (example.com addresses, 555 phone numbers). No AI
call is made: the CV and job requirements are pre-extracted.

The candidate's password comes from the DEMO_PASSWORD environment
variable (at least 12 characters); the release checks sign in with it. It
is never printed, logged or stored except as a password hash. The
employer's is random and unknown. Both accounts are view-only
(app/core/demo_accounts.py).

Usage (from backend/, after migrations):
    python -m scripts.seed_demo --synthetic-data-only
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

DATA_FILE = Path(__file__).with_name("demo_data.json")
CANDIDATE_EMAIL = "demo.candidate@example.com"
EMPLOYER_EMAIL = "demo.employer@example.com"
ORGANIZATION_NAME = "Demo Widgets Ltd"
ORGANIZATION_EMAIL = "hiring@demo-widgets.example.com"
MIN_PASSWORD_LENGTH = 12


def build_cv_file(cv: dict, path: Path) -> int:
    from docx import Document

    doc = Document()
    doc.add_heading(cv["full_name"], level=0)
    doc.add_paragraph(f"{cv['email']} | {cv['phone']} | {cv['location']}")
    doc.add_heading("Summary", level=1)
    doc.add_paragraph(cv["professional_summary"])
    doc.add_heading("Experience", level=1)
    for job in cv["work_experience"]:
        doc.add_paragraph(f"{job['job_title']}, {job['company']}, {job['start_date']} - {job['end_date']}")
        for line in job["responsibilities"]:
            doc.add_paragraph(line, style="List Bullet")
    doc.add_heading("Education", level=1)
    for item in cv["education"]:
        doc.add_paragraph(f"{item['qualification']}, {item['institution']}, {item['start_date']} - {item['end_date']}")
    doc.add_heading("Skills", level=1)
    doc.add_paragraph(", ".join(cv["skills"]))
    doc.core_properties.author = "synthetic"
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    return path.stat().st_size


def main(argv: list[str]) -> int:
    if "--synthetic-data-only" not in argv:
        print("Refusing to run: pass --synthetic-data-only to confirm this database may hold demo data.")
        return 2
    password = os.environ.get("DEMO_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Refusing to run: set DEMO_PASSWORD (at least {MIN_PASSWORD_LENGTH} characters).")
        return 2

    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Candidate, CVDocument, JobDescription
    from app.models.organization import Organization
    from app.models.organization_membership import OrganizationMembership
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.password import hash_password
    from scripts.demo_credentials import unknown_password_hash

    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    created: list[str] = []

    with SessionLocal() as db:

        def get_or_create_user(email: str, role: str, make_hash) -> User:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, hashed_password=make_hash(), is_active=True, is_verified=True)
                db.add(user)
                db.flush()
                db.add(UserRole(user_id=user.id, role=role))
                created.append(f"user {email} ({role})")
            return user

        # Job seeker with an approved CV.
        seeker = get_or_create_user(CANDIDATE_EMAIL, "job_seeker", lambda: hash_password(password))
        candidate = db.scalar(select(Candidate).where(Candidate.user_id == seeker.id))
        if candidate is None:
            cv = data["candidate_cv"]
            candidate = Candidate(
                user_id=seeker.id,
                full_name=cv["full_name"],
                email=CANDIDATE_EMAIL,
                phone=cv.get("phone"),
                location=cv.get("location"),
                professional_headline=data.get("candidate_headline"),
                professional_summary=cv.get("professional_summary"),
            )
            db.add(candidate)
            db.flush()
            stored = f"demo-{uuid.uuid4().hex}.docx"
            path = Path("storage/cvs") / stored
            size = build_cv_file(cv, path)
            db.add(
                CVDocument(
                    candidate_id=candidate.id,
                    is_active=True,
                    original_filename=data["cv_original_filename"],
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
            created.append("candidate Alex Synthetic with an approved CV")

        # Verified employer organisation with published jobs.
        employer = get_or_create_user(EMPLOYER_EMAIL, "company_admin", unknown_password_hash)
        organization = db.scalar(select(Organization).where(Organization.company_email == ORGANIZATION_EMAIL))
        if organization is None:
            organization = Organization(
                name=ORGANIZATION_NAME,
                company_email=ORGANIZATION_EMAIL,
                website="https://demo-widgets.example.com",
                description="A fictional company for CareerOS demonstrations.",
                is_active=True,
                is_verified=True,
            )
            db.add(organization)
            db.flush()
            created.append(f"organisation {ORGANIZATION_NAME}")
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == employer.id,
                OrganizationMembership.organization_id == organization.id,
            )
        )
        if membership is None:
            db.add(
                OrganizationMembership(
                    user_id=employer.id,
                    organization_id=organization.id,
                    role="company_admin",
                    membership_status="active",
                )
            )
        existing_titles = set(
            db.scalars(select(JobDescription.job_title).where(JobDescription.organization_id == organization.id))
        )
        for job in data["jobs"]:
            if job["job_title"] in existing_titles:
                continue
            db.add(
                JobDescription(
                    organization_id=organization.id,
                    company_name=ORGANIZATION_NAME,
                    job_title=job["job_title"],
                    location=job["location"],
                    original_description=job["original_description"],
                    extracted_data=job["extracted_data"],
                    processing_status="processed",
                    visibility_status="published",
                    source="synthetic",
                )
            )
            created.append(f"published job {job['job_title']}")
        db.commit()

    if created:
        print("Created:\n  " + "\n  ".join(created))
    else:
        print("Demo data already present; nothing changed.")
    print(f"Release check sign-in: {CANDIDATE_EMAIL} (password: the DEMO_PASSWORD you set). View-only.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
