// Mirrors backend/app/schemas/job_application.py (milestone 3).

// zod/mini: the same package with a much smaller bundle footprint.
import * as z from "zod/mini";

// Candidate lifecycle: withdrawn is final.
export type ApplicationStatus = "draft" | "approved" | "withdrawn";

// AI generation lifecycle.
export type ProcessingStatus =
  | "not_started"
  | "pending"
  | "generated"
  | "generation_failed"
  // Abandoned, or the result could not be saved: nothing new was saved
  // and the generation was given back.
  | "generation_interrupted";

// Field groups of the job that can change after preparation
// (backend snapshots.JOB_CHANGE_GROUPS).
export type JobChangeGroup =
  | "job_title"
  | "company_name"
  | "location"
  | "requirements"
  | "description";

// The job as it was when the application was prepared.
export interface ApplicationJobSummary {
  job_title: string;
  company_name: string | null;
  location: string | null;
}

export interface CurrentApproval {
  id: number;
  content_version: number;
  approved_at: string;
}

// A CV entry cited as evidence, from the application's CV snapshot.
export interface EvidenceSource {
  section: string;
  fields: Record<string, string>;
  parent: Record<string, string> | null;
}

export interface ApplicationRead {
  id: number;
  job_description_id: number;
  cv_document_id: number;
  status: ApplicationStatus;
  processing_status: ProcessingStatus;
  generations_remaining: number;
  job: ApplicationJobSummary;
  job_changed_since_preparation: boolean;
  job_changes: JobChangeGroup[];
  live_job_hash: string | null;
  // Untyped in the API: validate with applicationContentSchema before use.
  content: unknown;
  content_version: number;
  content_hash: string | null;
  evidence_sources: Record<string, EvidenceSource>;
  current_approval: CurrentApproval | null;
  generated_at: string | null;
  edited_at: string | null;
  withdrawn_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationSummary {
  id: number;
  job_description_id: number;
  status: ApplicationStatus;
  processing_status: ProcessingStatus;
  job: ApplicationJobSummary;
  current_approval: CurrentApproval | null;
  withdrawn_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationCreateRequest {
  job_description_id: number;
}

export interface ApplicationGenerateRequest {
  content_version: number;
}

// The backend's limits for an edit (evidence.py): the cover letter once
// trimmed, and the number of fit points.
export const MAX_COVER_LETTER_LENGTH = 5_000;
export const MAX_FIT_POINTS = 5;

// Saving an edit: the new cover letter and the IDs of the fit points to
// keep. The server copies the kept fit points from its stored content;
// their text is never sent.
export interface ApplicationContentUpdateRequest {
  content_version: number;
  cover_letter: string;
  fit_point_ids: string[];
}

// Approving exactly the content that was reviewed. acknowledged_job_hash
// is the live_job_hash from the same response, when the job changed.
export interface ApplicationApproveRequest {
  content_version: number;
  content_hash: string;
  acknowledged_job_hash: string | null;
}

// An immutable approval record. approved_content is untyped in the API:
// validate it with applicationContentSchema before use.
export interface ApplicationApprovalRecord {
  id: number;
  content_version: number;
  content_hash: string;
  approved_content: unknown;
  approved_at: string;
}

// details holds backend values: only allowlisted fields are ever shown.
export interface ApplicationEvent {
  id: number;
  event_type: string;
  previous_status: string | null;
  new_status: string;
  details: unknown;
  occurred_at: string;
}

export interface ApplicationHistory {
  approvals: ApplicationApprovalRecord[];
  events: ApplicationEvent[];
}

// The stored content (backend evidence.py). Checked at runtime: the API
// declares it only as an object, and a page must not crash on a shape
// it does not expect.
export const evidenceReferenceSchema = z.object({
  source_id: z.string(),
  quote: z.string(),
});

export const fitPointSchema = z.object({
  id: z.string(),
  text: z.string(),
  requirement: z.object({
    id: z.string(),
    text: z.string(),
  }),
  evidence: z.array(evidenceReferenceSchema),
});

export const applicationContentSchema = z.object({
  cover_letter: z.string(),
  fit_points: z.array(fitPointSchema).check(z.maxLength(5)),
});

export type EvidenceReference = z.infer<typeof evidenceReferenceSchema>;
export type FitPoint = z.infer<typeof fitPointSchema>;
export type ApplicationContent = z.infer<typeof applicationContentSchema>;
