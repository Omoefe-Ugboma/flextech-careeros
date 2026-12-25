// Typed calls to the job application API (/api/v1/job-applications)
// and safe handling of its errors.
//
// Errors are never shown or logged as raw objects: toApiError keeps
// only the HTTP status and the error body's code, detail and request
// ID, which the backend writes as fixed, safe messages.

import axios from "axios";

import api from "./api";
import {
  applicationContentSchema,
  type ApplicationApproveRequest,
  type ApplicationContent,
  type ApplicationContentUpdateRequest,
  type ApplicationCreateRequest,
  type ApplicationGenerateRequest,
  type ApplicationHistory,
  type ApplicationRead,
  type ApplicationSummary,
} from "../types/application";

const BASE = "/api/v1/job-applications";

// Generation is synchronous on the server, which stops waiting for the
// AI after OPENAI_DEADLINE_SECONDS (132 s, backend/app/core/config.py).
// 150 s leaves time for the database work and the response. Keep it
// above that setting if it changes.
export const GENERATE_TIMEOUT_MS = 150_000;

// Every other application request.
export const REQUEST_TIMEOUT_MS = 30_000;

export async function listApplications(
  signal?: AbortSignal,
): Promise<ApplicationSummary[]> {
  const response = await api.get<ApplicationSummary[]>(BASE, {
    timeout: REQUEST_TIMEOUT_MS,
    signal,
  });
  return response.data;
}

// Read only: never starts or repeats a generation (Refresh uses this).
export async function getApplication(
  applicationId: number,
  signal?: AbortSignal,
): Promise<ApplicationRead> {
  const response = await api.get<ApplicationRead>(`${BASE}/${applicationId}`, {
    timeout: REQUEST_TIMEOUT_MS,
    signal,
  });
  return response.data;
}

export async function createApplication(
  jobDescriptionId: number,
): Promise<ApplicationRead> {
  const body: ApplicationCreateRequest = { job_description_id: jobDescriptionId };
  const response = await api.post<ApplicationRead>(BASE, body, {
    timeout: REQUEST_TIMEOUT_MS,
  });
  return response.data;
}

// Starts one generation. Never retried automatically: a timeout or a
// lost connection leaves the outcome unknown (the server may still
// finish), and a repeated request could use another attempt.
export async function generateApplication(
  applicationId: number,
  contentVersion: number,
  signal?: AbortSignal,
): Promise<ApplicationRead> {
  const body: ApplicationGenerateRequest = { content_version: contentVersion };
  const response = await api.post<ApplicationRead>(
    `${BASE}/${applicationId}/generate`,
    body,
    { timeout: GENERATE_TIMEOUT_MS, signal },
  );
  return response.data;
}

export async function withdrawApplication(
  applicationId: number,
): Promise<ApplicationRead> {
  const response = await api.post<ApplicationRead>(
    `${BASE}/${applicationId}/withdraw`,
    undefined,
    { timeout: REQUEST_TIMEOUT_MS },
  );
  return response.data;
}

// Saves the candidate's edit. contentVersion is the version the edit
// started from, so an edit of an older version is refused (409).
export async function updateApplicationContent(
  applicationId: number,
  body: ApplicationContentUpdateRequest,
): Promise<ApplicationRead> {
  const response = await api.put<ApplicationRead>(
    `${BASE}/${applicationId}/content`,
    body,
    { timeout: REQUEST_TIMEOUT_MS },
  );
  return response.data;
}

// Approves exactly the version and hash that were reviewed. Nothing is
// sent to an employer.
export async function approveApplication(
  applicationId: number,
  body: ApplicationApproveRequest,
): Promise<ApplicationRead> {
  const response = await api.post<ApplicationRead>(
    `${BASE}/${applicationId}/approve`,
    body,
    { timeout: REQUEST_TIMEOUT_MS },
  );
  return response.data;
}

// Read only: approvals and events, oldest first.
export async function getApplicationHistory(
  applicationId: number,
  signal?: AbortSignal,
): Promise<ApplicationHistory> {
  const response = await api.get<ApplicationHistory>(
    `${BASE}/${applicationId}/history`,
    { timeout: REQUEST_TIMEOUT_MS, signal },
  );
  return response.data;
}

// The content in the expected shape, or null when there is none or it
// does not match (then the page says it cannot be displayed).
export function parseContent(content: unknown): ApplicationContent | null {
  if (content === null || content === undefined) {
    return null;
  }
  const result = applicationContentSchema.safeParse(content);
  return result.success ? result.data : null;
}

export type ApiError =
  | {
      kind: "http";
      status: number;
      // null when the body has no specific code; the backend's generic
      // codes ("conflict", "not_found", ...) are kept as they are.
      code: string | null;
      detail: string | null;
      requestId: string | null;
    }
  // No response arrived: the request may or may not have been processed.
  | { kind: "timeout" }
  | { kind: "network" }
  // Cancelled by the page (for example when leaving it).
  | { kind: "cancelled" }
  | { kind: "unexpected" };

function stringOrNull(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

export function toApiError(err: unknown): ApiError {
  if (axios.isCancel(err)) {
    return { kind: "cancelled" };
  }

  if (!axios.isAxiosError(err)) {
    return { kind: "unexpected" };
  }

  if (err.code === "ERR_CANCELED") {
    return { kind: "cancelled" };
  }

  if (err.response) {
    const data: unknown = err.response.data;
    const body =
      typeof data === "object" && data !== null
        ? (data as Record<string, unknown>)
        : {};

    return {
      kind: "http",
      status: err.response.status,
      code: stringOrNull(body.code),
      // A validation error's detail is a list: not shown.
      detail: stringOrNull(body.detail),
      requestId: stringOrNull(body.request_id),
    };
  }

  if (err.code === "ECONNABORTED" || err.code === "ETIMEDOUT") {
    return { kind: "timeout" };
  }

  return { kind: "network" };
}

// Messages for specific codes. Anything else falls back to the
// server's own detail for client errors, or to the caller's fallback.
const CODE_MESSAGES: Record<string, string> = {
  ai_not_configured: "AI features are not available on this server at the moment. Nothing was started.",
  ai_busy: "The AI service is busy. Nothing was started; try again in a moment.",
  ai_budget_reached: "AI features have reached their limit for now. Nothing was started; try again later.",
  application_exists: "You already have an active application for this job.",
  generation_in_progress:
    "Content is already being generated for this application. Refresh to see when it has finished.",
  content_version_conflict:
    "This application changed since you loaded it. It has been reloaded with its latest state.",
  generation_limit_reached:
    "You have used all the generations allowed for this application.",
  application_withdrawn: "This application has been withdrawn.",
  no_content: "There is no content yet. Generate it first.",
  content_hash_mismatch:
    "The content changed since you reviewed it. It has been reloaded; review it again before approving.",
  content_invalid:
    "This application's content can no longer be verified against your CV and the job. Generate it again.",
  job_change_not_acknowledged:
    "The job changed again. Review the changes and confirm again before approving.",
  job_not_eligible: "This job is no longer open for applications.",
};

export function messageFor(error: ApiError, fallback: string): string {
  switch (error.kind) {
    case "http":
      if (error.code && CODE_MESSAGES[error.code]) {
        return CODE_MESSAGES[error.code];
      }
      if (error.status === 401) {
        return "Your session has ended. Please sign in again.";
      }
      if (error.code === "demo_view_only" && error.detail) {
        return error.detail;
      }
      if (error.status === 403) {
        return error.detail ?? "Only verified job seekers can prepare applications.";
      }
      if (error.status === 404) {
        return "This application could not be found.";
      }
      if (error.status >= 500) {
        return "Something went wrong on our side. Please try again.";
      }
      return error.detail ?? fallback;
    case "timeout":
    case "network":
      return "We could not reach the server. Check your connection and try again.";
    case "cancelled":
    case "unexpected":
      return fallback;
  }
}

// 503 answers the server sends only when it refused before starting
// anything (AI not configured; no free AI slot): definite, like a 4xx.
const DEFINITE_REFUSALS = new Set(["ai_not_configured", "ai_busy", "ai_budget_reached"]);

// The outcome is "unknown" unless the server answered with a client
// error (4xx) or a definite refusal, which means it refused and nothing
// changed. 408 (Request Timeout) is the exception: the request may still
// have been processed.
export function outcomeIsUnknown(error: ApiError): boolean {
  if (error.kind === "http" && error.status === 503 && error.code && DEFINITE_REFUSALS.has(error.code)) {
    return false;
  }
  return error.kind !== "http" || error.status === 408 || error.status >= 500;
}

export function requestIdOf(error: ApiError): string | null {
  return error.kind === "http" ? error.requestId : null;
}
