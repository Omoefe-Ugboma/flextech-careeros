"""Readable names for chunk references, for people (never for the AI)."""

import re

_SECTIONS = {
    "professional_headline": "Headline",
    "professional_summary": "Summary",
    "skills": "Skill",
    "work_experience": "Experience",
    "education": "Education",
    "projects": "Project",
    "certifications": "Certification",
    "required_skills": "Required skill",
    "preferred_skills": "Preferred skill",
    "qualifications": "Qualification",
    "responsibilities": "Responsibility",
    "experience_requirement": "Experience required",
    "description": "Job description",
}


def label_for(item_ref: str) -> str:
    base = re.split(r"[\[#.]", item_ref, maxsplit=1)[0]
    name = _SECTIONS.get(base, base.replace("_", " ").capitalize())
    if ".responsibilities" in item_ref:
        return "Experience (responsibility)"
    return name
