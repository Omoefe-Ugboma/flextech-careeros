"""
Snapshots of the approved CV and of the job, taken when an application
is created. Generation later works from these copies only, never from
the live records, which can change (a company may edit a job).
"""

import copy
import hashlib
import json
from typing import Any

from app.models.job_description import JobDescription


# An allowlist, so a field added to CV extraction later is not copied
# (or sent to the AI) without a decision. Email, phone and location are
# deliberately left out: the application content does not need them.
CV_SNAPSHOT_FIELDS = (
    "full_name",
    "professional_headline",
    "professional_summary",
    "skills",
    "education",
    "work_experience",
    "projects",
    "certifications",
)


def build_cv_snapshot(approved_data: dict[str, Any]) -> dict[str, Any]:
    snapshot = {
        field: copy.deepcopy(approved_data[field])
        for field in CV_SNAPSHOT_FIELDS
        if field in approved_data
    }

    # Where each previous job was based is not needed for the
    # application content either. Entries keep their positions, so
    # evidence that refers to an entry by index is unaffected.
    for entry in snapshot.get("work_experience") or []:
        if isinstance(entry, dict):
            entry.pop("location", None)

    return snapshot


def build_job_snapshot(job: JobDescription) -> dict[str, Any]:
    return {
        "job_title": job.job_title,
        "company_name": job.company_name,
        "location": job.location,
        "original_description": job.original_description,
        "extracted_data": copy.deepcopy(job.extracted_data),
    }


def canonical_hash(value: Any) -> str:
    """SHA-256 of the canonical JSON form of ``value``: the same data
    always gives the same hash, whatever the key order."""

    canonical = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
