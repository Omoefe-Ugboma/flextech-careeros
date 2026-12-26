// Candidate consent: organisations ask, candidates decide, and an
// organisation sees a candidate's details only while access is granted.
// The server enforces every rule; this file only calls it and labels.

import api from "./api";
import { toApiError } from "./applicationsApi";
import { errorMessage } from "./careerApi";
import type { Stage } from "./employerApplications";
import type { Tone } from "./format";

export type AccessStatus = "pending" | "granted" | "rejected" | "revoked";
export type Decision = "granted" | "rejected" | "revoked";
// "paused": the candidate asked for their account to be deleted, so
// nothing is shared (the organisation's view only).
export type OrganizationAccessStatus = AccessStatus | "paused";

export interface CandidateAccessRequest {
  id: number;
  candidate_id: number;
  organization_id: number;
  organization_name: string;
  requested_by_user_id: number;
  access_status: AccessStatus;
  requested_at: string;
  granted_at: string | null;
  revoked_at: string | null;
}

export interface OrganizationAccessRequest {
  id: number;
  candidate_id: number | null;
  candidate_name: string | null;
  candidate_headline: string | null;
  access_status: OrganizationAccessStatus;
  requested_at: string;
  granted_at: string | null;
  revoked_at: string | null;
  requested_by: string | null;
}

export interface AccessRequestSent {
  status: "sent";
  message: string;
}

export interface SharedCandidate {
  id: number;
  full_name: string;
  email: string;
  phone: string | null;
  location: string | null;
  professional_headline: string | null;
  professional_summary: string | null;
  created_at: string;
}

export interface SharedCV {
  id: number;
  candidate_id: number;
  original_filename: string;
  file_type: string;
  file_size: number;
  approved_data: Record<string, unknown>;
  review_status: "approved";
  reviewed_at: string;
  created_at: string;
}

export interface OrganizationInsights {
  jobs: { draft: number; published: number; archived: number };
  candidate_access: Record<AccessStatus, number>;
  team: { administrators: number; recruiters: number; pending_invitations: number };
  // Received applications by stage; null while that feature is off.
  applications: Record<Stage, number> | null;
  activity: {
    kind: "team" | "candidate_access";
    label: string;
    actor: string | null;
    candidate_name: string | null;
    occurred_at: string;
  }[];
}

// --- Candidate ------------------------------------------------------------

export async function myAccessRequests(signal?: AbortSignal): Promise<CandidateAccessRequest[]> {
  return (await api.get<CandidateAccessRequest[]>("/api/v1/candidate-access/requests/mine", { signal })).data;
}

export async function decideAccess(requestId: number, decision: Decision): Promise<void> {
  await api.patch(`/api/v1/candidate-access/requests/${requestId}/decision`, { decision });
}

/** What the candidate can do with a request in its current state. */
export function availableDecisions(status: AccessStatus): Decision[] {
  if (status === "pending") return ["granted", "rejected"];
  if (status === "granted") return ["revoked"];
  return [];
}

// --- Organisation -----------------------------------------------------------

const params = (organizationId: number) => ({ params: { organization_id: organizationId } });

export async function requestAccessByEmail(organizationId: number, email: string): Promise<AccessRequestSent> {
  const body = { email: email.trim().toLowerCase() };
  return (await api.post<AccessRequestSent>("/api/v1/candidate-access/requests/by-email", body, params(organizationId))).data;
}

export async function organizationAccessRequests(organizationId: number, signal?: AbortSignal): Promise<OrganizationAccessRequest[]> {
  return (await api.get<OrganizationAccessRequest[]>("/api/v1/candidate-access/requests", { ...params(organizationId), signal })).data;
}

export async function sharedCandidate(organizationId: number, candidateId: number, signal?: AbortSignal) {
  const [profile, cvs] = await Promise.all([
    api.get<SharedCandidate>(`/api/v1/candidate-access/candidates/${candidateId}`, { ...params(organizationId), signal }),
    api.get<SharedCV[]>(`/api/v1/candidate-access/candidates/${candidateId}/cvs`, { ...params(organizationId), signal }),
  ]);
  return { profile: profile.data, cvs: cvs.data };
}

export async function organizationInsights(organizationId: number, signal?: AbortSignal): Promise<OrganizationInsights> {
  return (await api.get<OrganizationInsights>(`/api/v1/organizations/${organizationId}/insights`, { signal })).data;
}

// --- Labels -------------------------------------------------------------------

export const CANDIDATE_VIEW: Record<AccessStatus, { label: string; tone: Tone }> = {
  pending: { label: "Waiting for your decision", tone: "amber" },
  granted: { label: "Sharing", tone: "green" },
  rejected: { label: "Declined", tone: "gray" },
  revoked: { label: "Sharing stopped", tone: "gray" },
};

export const ORGANIZATION_VIEW: Record<OrganizationAccessStatus, { label: string; tone: Tone }> = {
  paused: { label: "Not sharing at present", tone: "gray" },
  pending: { label: "Awaiting the candidate", tone: "amber" },
  granted: { label: "Access granted", tone: "green" },
  rejected: { label: "Declined", tone: "gray" },
  revoked: { label: "Access withdrawn", tone: "gray" },
};

export const DECISION_LABEL: Record<Decision, string> = {
  granted: "Share my profile",
  rejected: "Decline",
  revoked: "Stop sharing",
};

/** The parts of an approved CV worth showing, read defensively: the data
 * is the candidate-approved extraction, but only known fields of the
 * expected types are displayed. */
export function cvSummary(data: Record<string, unknown>) {
  const strings = (value: unknown) => (Array.isArray(value) ? value.filter((v): v is string => typeof v === "string" && v.trim() !== "") : []);
  const records = (value: unknown) =>
    Array.isArray(value) ? value.filter((v): v is Record<string, unknown> => typeof v === "object" && v !== null) : [];
  const text = (value: unknown) => (typeof value === "string" && value.trim() ? value.trim() : null);
  return {
    skills: strings(data.skills),
    experience: records(data.work_experience)
      .map((e) => ({ title: text(e.job_title), company: text(e.company), dates: [text(e.start_date), text(e.end_date)].filter(Boolean).join(" – ") }))
      .filter((e) => e.title || e.company),
    education: records(data.education)
      .map((e) => ({ qualification: text(e.qualification), field: text(e.field_of_study), institution: text(e.institution) }))
      .filter((e) => e.qualification || e.institution),
  };
}

/** Server messages for the cases a person can act on (daily limit,
 * request already decided, invalid address); a generic one otherwise. */
export function consentErrorMessage(err: unknown, fallback: string): string {
  const error = toApiError(err);
  if (error.kind === "http" && error.status === 429 && error.detail) return error.detail;
  return errorMessage(err, fallback);
}
