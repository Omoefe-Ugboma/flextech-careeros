from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class JobDescriptionCreate(BaseModel):
    job_title: str = Field(min_length=2, max_length=255)
    company_name: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=255)
    original_description: str = Field(min_length=50)


class JobDescriptionUpdate(BaseModel):
    job_title: str | None = Field(default=None, min_length=2, max_length=255)
    location: str | None = Field(default=None, max_length=255)
    original_description: str | None = Field(default=None, min_length=50)

    @model_validator(mode="after")
    def validate_update_fields(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")

        if "job_title" in self.model_fields_set and self.job_title is None:
            raise ValueError("Job title cannot be null.")

        if "original_description" in self.model_fields_set and self.original_description is None:
            raise ValueError("Job description cannot be null.")

        return self


class JobDescriptionExtraction(BaseModel):
    responsibilities: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    experience_requirement: str | None = None
    employment_type: str | None = None


class JobDescriptionRead(BaseModel):
    id: int
    job_title: str
    company_name: str | None
    location: str | None
    original_description: str
    extracted_data: dict | None
    processing_status: str
    # A fixed reason code while extraction has failed (Feature E).
    processing_failure_reason: str | None = None
    visibility_status: str
    source: str = "manual"
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class JobListing(JobDescriptionRead):
    seniority: str | None = None
    employment_type: str | None = None
    is_saved: bool = False
    match_score: float | None = None
    has_application: bool = False


class JobSearchResult(BaseModel):
    total: int
    items: list[JobListing]
    # Filter values present in the published jobs, for the filter menus.
    locations: list[str]
    employment_types: list[str]
    seniorities: list[str]
    sources: list[str]
