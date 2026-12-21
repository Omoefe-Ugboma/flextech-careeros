// Employer job screen: typed calls to the existing job-description API
// (/api/v1/job-descriptions, which enforces access itself) and the
// workspace endpoint, plus pure helpers the page uses (tested in
// employerJobs.test.ts).

import api from "./api";
import { toApiError, type ApiError } from "./applicationsApi";
import type { Job } from "../types/job";

const JOBS = "/api/v1/job-descriptions";

// Creating a job runs the AI extraction before the response (the
// server stops waiting after OPENAI_DEADLINE_SECONDS, 132 s).
export const CREATE_TIMEOUT_MS = 150_000;
export const REQUEST_TIMEOUT_MS = 30_000;

// Mirrors backend/app/schemas/job_description.py (JobDescriptionCreate).
export const TITLE_MIN = 2;
export const TITLE_MAX = 255;
export const LOCATION_MAX = 255;
export const DESCRIPTION_MIN = 50;
// OPENAI_MAX_JOB_CHARS (approved production value): longer text is refused.
export const DESCRIPTION_MAX = 30_000;

export interface WorkspaceOrganization {
  id: number;
  name: string;
  role: string;
  membership_status: string;
  is_verified: boolean;
  is_active: boolean;
  can_manage_jobs: boolean;
}

export interface Workspace {
  roles: string[];
  organizations: WorkspaceOrganization[];
}

export interface JobDraft {
  job_title: string;
  location: string;
  original_description: string;
}

export async function getWorkspace(signal?: AbortSignal): Promise<Workspace> {
  const response = await api.get<Workspace>("/api/v1/me/workspace", {
    timeout: REQUEST_TIMEOUT_MS,
    signal,
  });
  return response.data;
}

export async function listOrganizationJobs(
  organizationId: number,
  signal?: AbortSignal,
): Promise<Job[]> {
  const response = await api.get<Job[]>(JOBS, {
    params: { organization_id: organizationId },
    timeout: REQUEST_TIMEOUT_MS,
    signal,
  });
  return response.data;
}

// Never retried automatically: a lost response leaves the outcome
// unknown, and a repeat would create (and pay to extract) a second job.
export async function createJob(organizationId: number, draft: JobDraft): Promise<Job> {
  const response = await api.post<Job>(JOBS, toCreateBody(draft), {
    params: { organization_id: organizationId },
    timeout: CREATE_TIMEOUT_MS,
  });
  return response.data;
}

export async function publishJob(organizationId: number, jobId: number): Promise<Job> {
  const response = await api.post<Job>(`${JOBS}/${jobId}/publish`, null, {
    params: { organization_id: organizationId },
    timeout: REQUEST_TIMEOUT_MS,
  });
  return response.data;
}

export async function archiveJob(organizationId: number, jobId: number): Promise<Job> {
  const response = await api.post<Job>(`${JOBS}/${jobId}/archive`, null, {
    params: { organization_id: organizationId },
    timeout: REQUEST_TIMEOUT_MS,
  });
  return response.data;
}

// Sends only the fields that changed. A changed description makes the
// server extract requirements again before replying (long timeout).
// Every edit returns the job to draft: it must be published again.
export async function updateJob(organizationId: number, job: Job, draft: JobDraft): Promise<Job> {
  const changes = changedFields(job, draft);
  const response = await api.patch<Job>(`${JOBS}/${job.id}`, changes, {
    params: { organization_id: organizationId },
    timeout: "original_description" in changes ? CREATE_TIMEOUT_MS : REQUEST_TIMEOUT_MS,
  });
  return response.data;
}

// ---- Pure helpers ----

export function draftFromJob(job: Job): JobDraft {
  return { job_title: job.job_title, location: job.location ?? "", original_description: job.original_description };
}

/** The PATCH body: only what differs from the saved job (trimmed). */
export function changedFields(job: Job, draft: JobDraft): Partial<ReturnType<typeof toCreateBody>> {
  const body = toCreateBody(draft);
  const changes: Partial<ReturnType<typeof toCreateBody>> = {};
  if (body.job_title !== job.job_title) changes.job_title = body.job_title;
  if ((body.location ?? null) !== (job.location ?? null)) changes.location = body.location;
  if (body.original_description !== job.original_description) changes.original_description = body.original_description;
  return changes;
}

/** Archived jobs are closed for good; everything else can be edited. */
export function canEdit(job: Job): boolean {
  return job.visibility_status !== "archived";
}

export function toCreateBody(draft: JobDraft) {
  const location = draft.location.trim();
  return {
    job_title: draft.job_title.trim(),
    location: location.length > 0 ? location : null,
    original_description: draft.original_description.trim(),
  };
}

// One message per invalid field; empty when the draft can be sent.
export function validateDraft(draft: JobDraft): Partial<Record<keyof JobDraft, string>> {
  const errors: Partial<Record<keyof JobDraft, string>> = {};
  const body = toCreateBody(draft);
  if (body.job_title.length < TITLE_MIN) {
    errors.job_title = "Enter a job title.";
  } else if (body.job_title.length > TITLE_MAX) {
    errors.job_title = `Use at most ${TITLE_MAX} characters.`;
  }
  if ((body.location ?? "").length > LOCATION_MAX) {
    errors.location = `Use at most ${LOCATION_MAX} characters.`;
  }
  if (body.original_description.length < DESCRIPTION_MIN) {
    errors.original_description = `Describe the role in at least ${DESCRIPTION_MIN} characters.`;
  } else if (body.original_description.length > DESCRIPTION_MAX) {
    errors.original_description = `Use at most ${DESCRIPTION_MAX.toLocaleString("en-GB")} characters.`;
  }
  return errors;
}

// The first organisation whose jobs this user can manage, if any.
export function managedOrganizations(workspace: Workspace): WorkspaceOrganization[] {
  return workspace.organizations.filter((o) => o.can_manage_jobs);
}

export function isEmployer(workspace: Workspace): boolean {
  return workspace.organizations.length > 0;
}

export function isJobSeeker(workspace: Workspace): boolean {
  return workspace.roles.includes("job_seeker");
}

export type JobAction = "publish" | "archive";

// Mirrors the backend rules: only a processed draft can be published,
// and only a published job can be archived.
export function availableActions(job: Job): JobAction[] {
  if (job.visibility_status === "draft" && job.processing_status === "processed" && job.extracted_data) {
    return ["publish"];
  }
  if (job.visibility_status === "published") {
    return ["archive"];
  }
  return [];
}

export function statusLabel(job: Job): string {
  if (job.visibility_status === "archived") return "Archived";
  if (job.visibility_status === "published") return "Published: visible to job seekers";
  switch (job.processing_status) {
    case "processed":
      return "Draft: requirements extracted, ready to publish";
    case "pending":
    case "processing":
      return "Draft: extracting requirements";
    case "extraction_failed":
    case "failed":
      return "Draft: requirements could not be extracted";
    default:
      return "Draft";
  }
}

export function employerErrorMessage(error: ApiError, fallback: string): string {
  switch (error.kind) {
    case "http":
      if (error.status === 401) return "Your session has ended. Please sign in again.";
      if (error.status === 403) {
        return "Your organisation must be verified, and your membership active, to manage jobs.";
      }
      if (error.status === 409 && error.detail) return error.detail;
      if (error.status === 422) return "Some details are not valid. Check the form and try again.";
      if (error.status === 503) return "The service is busy. Wait a moment and try again.";
      if (error.status >= 400 && error.status < 500 && error.detail) return error.detail;
      return fallback;
    case "timeout":
      return "No reply arrived in time. Refresh the list before trying again: the job may have been saved.";
    case "network":
      return "Could not reach CareerOS. Check your connection and refresh the list.";
    default:
      return fallback;
  }
}

export function errorMessageFor(err: unknown, fallback: string): string {
  return employerErrorMessage(toApiError(err), fallback);
}
