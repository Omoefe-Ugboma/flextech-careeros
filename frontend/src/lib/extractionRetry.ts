// Failed extraction retry (CVs and job descriptions). The server applies
// the policy (failed items only, 3 retries, a short wait between tries,
// no retry for failures a retry cannot fix); this file calls it and
// turns its fixed codes into plain words.

import api from "./api";
import type { CVDocument } from "../types/cv";
import type { Job } from "../types/job";

export interface ExtractionAttempt {
  attempt: number;
  trigger: "automatic" | "retry";
  outcome: string;
  failure_reason: string | null;
  finished_at: string;
}

export interface RetryStatus {
  can_retry: boolean;
  blocked_reason: string | null;
  retries_used: number;
  retries_allowed: number;
  retry_after_seconds: number | null;
  attempts: ExtractionAttempt[];
}

// Retries run the extraction again before the server replies.
export const RETRY_TIMEOUT_MS = 180_000;

export async function cvRetryStatus(cvId: number, signal?: AbortSignal): Promise<RetryStatus> {
  return (await api.get<RetryStatus>(`/api/v1/candidates/me/cvs/${cvId}/extraction`, { signal })).data;
}

export async function retryCV(cvId: number): Promise<CVDocument> {
  return (await api.post<CVDocument>(`/api/v1/candidates/me/cvs/${cvId}/retry`, null, { timeout: RETRY_TIMEOUT_MS })).data;
}

export async function jobRetryStatus(organizationId: number, jobId: number, signal?: AbortSignal): Promise<RetryStatus> {
  return (
    await api.get<RetryStatus>(`/api/v1/job-descriptions/${jobId}/extraction`, {
      params: { organization_id: organizationId },
      signal,
    })
  ).data;
}

export async function retryJob(organizationId: number, jobId: number): Promise<Job> {
  return (
    await api.post<Job>(`/api/v1/job-descriptions/${jobId}/retry-extraction`, null, {
      params: { organization_id: organizationId },
      timeout: RETRY_TIMEOUT_MS,
    })
  ).data;
}

export const FAILURE_REASONS: Record<string, string> = {
  // Reading the file
  no_readable_text: "No text could be read from the file (scanned images are not supported).",
  unreadable_document: "The file could not be read.",
  encrypted_document: "The file is password-protected.",
  too_many_pages: "The file has too many pages.",
  archive_limits: "The file is too complex to read safely.",
  too_long: "The text is too long.",
  parse_busy: "The server was busy reading files.",
  parse_timeout: "Reading the file took too long.",
  // The AI service
  ai_not_configured: "AI extraction is not set up on this server.",
  deadline_exceeded: "The AI service took too long to answer.",
  provider_timeout: "The AI service took too long to answer.",
  provider_unreachable: "The AI service could not be reached.",
  ai_busy: "The AI service was busy.",
  ai_budget_reached: "AI features had reached their limit for now. Try again later.",
  input_too_large: "The text is too long for AI extraction.",
  provider_quota_exhausted: "The AI service's usage limit was reached.",
  provider_rate_limited: "The AI service was handling too many requests.",
  provider_auth_failed: "The AI service refused the server's credentials.",
  invalid_ai_response: "The AI service returned an answer that could not be used.",
  provider_error: "The AI service reported an error.",
  unexpected_error: "Something unexpected went wrong.",
  processing_interrupted: "Processing was interrupted (for example by a server restart).",
};

export function failureReasonText(reason: string | null | undefined): string {
  if (!reason) return "The reason was not recorded.";
  return FAILURE_REASONS[reason] ?? "Something went wrong.";
}

export function blockedText(status: RetryStatus): string | null {
  switch (status.blocked_reason) {
    case null:
      return null;
    case "cooling_down":
      return `You can try again in ${status.retry_after_seconds ?? 60} seconds.`;
    case "retry_limit_reached":
      return `This has been retried ${status.retries_allowed} times, the most allowed.`;
    case "permanent_failure":
      return "Trying again will not help with this problem.";
    case "approved":
      return "Approved information is kept as it is.";
    case "archived":
      return "Archived jobs cannot be changed.";
    default:
      return "This cannot be retried.";
  }
}

export const OUTCOME_LABELS: Record<string, string> = {
  processed: "Succeeded",
  failed: "Could not read the file",
  extraction_failed: "AI extraction failed",
};
