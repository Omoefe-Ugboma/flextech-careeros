"""Structured candidate profile sections (candidates.profile_details).

Every list is bounded and every string is length-limited, so a profile
cannot grow without limit. Dates are free text ("2021", "Mar 2021",
"Present") because CVs write them that way.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

Short = Field(default=None, max_length=150)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EducationItem(_Strict):
    institution: str = Field(min_length=1, max_length=150)
    qualification: str | None = Field(default=None, max_length=150)
    field_of_study: str | None = Field(default=None, max_length=150)
    start_date: str | None = Field(default=None, max_length=30)
    end_date: str | None = Field(default=None, max_length=30)


class ExperienceItem(_Strict):
    job_title: str = Field(min_length=1, max_length=150)
    company: str = Field(min_length=1, max_length=150)
    location: str | None = Field(default=None, max_length=150)
    start_date: str | None = Field(default=None, max_length=30)
    end_date: str | None = Field(default=None, max_length=30)
    description: str | None = Field(default=None, max_length=3000)


class CertificationItem(_Strict):
    name: str = Field(min_length=1, max_length=150)
    issuer: str | None = Field(default=None, max_length=150)
    year: str | None = Field(default=None, max_length=30)


class LanguageItem(_Strict):
    language: str = Field(min_length=1, max_length=60)
    proficiency: Literal["basic", "conversational", "professional", "fluent", "native"] = "professional"


class ProjectItem(_Strict):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    url: HttpUrl | None = None


class LinkItem(_Strict):
    label: str = Field(min_length=1, max_length=60)
    url: HttpUrl


class CareerPreferences(_Strict):
    target_roles: list[str] = Field(default_factory=list, max_length=10)
    preferred_locations: list[str] = Field(default_factory=list, max_length=10)
    work_arrangements: list[Literal["onsite", "hybrid", "remote"]] = Field(
        default_factory=list, max_length=3
    )
    employment_types: list[
        Literal["full_time", "part_time", "contract", "temporary", "internship"]
    ] = Field(default_factory=list, max_length=5)
    seniority: Literal["entry", "junior", "mid", "senior", "lead", "principal"] | None = None
    notice_period: str | None = Field(default=None, max_length=60)
    salary_expectation: str | None = Field(default=None, max_length=60)
    open_to_relocation: bool = False

    @field_validator("target_roles", "preferred_locations")
    @classmethod
    def _limit_items(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if any(len(item) > 100 for item in cleaned):
            raise ValueError("Each entry must be at most 100 characters.")
        return cleaned


class ProfileDetails(_Strict):
    skills: list[str] = Field(default_factory=list, max_length=100)
    education: list[EducationItem] = Field(default_factory=list, max_length=20)
    experience: list[ExperienceItem] = Field(default_factory=list, max_length=30)
    certifications: list[CertificationItem] = Field(default_factory=list, max_length=30)
    languages: list[LanguageItem] = Field(default_factory=list, max_length=20)
    projects: list[ProjectItem] = Field(default_factory=list, max_length=30)
    links: list[LinkItem] = Field(default_factory=list, max_length=10)
    preferences: CareerPreferences = Field(default_factory=CareerPreferences)

    @field_validator("skills")
    @classmethod
    def _clean_skills(cls, value: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in value:
            skill = (item or "").strip()
            if not skill:
                continue
            if len(skill) > 60:
                raise ValueError("Each skill must be at most 60 characters.")
            if skill.lower() not in seen:
                seen.add(skill.lower())
                cleaned.append(skill)
        return cleaned


class CompletenessItem(BaseModel):
    key: str
    label: str
    complete: bool
    weight: int


class ProfileCompleteness(BaseModel):
    percent: int
    items: list[CompletenessItem]


class ProfileDetailsRead(BaseModel):
    details: ProfileDetails
    completeness: ProfileCompleteness
