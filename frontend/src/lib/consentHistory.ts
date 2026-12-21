// Consent history: requests, decisions and views of shared data.
// Each audience gets its own server view; the server decides what each
// may see (candidates never see staff names; organisations see a
// candidate's name only while access is granted; platform admins see
// identifiers only).

import api from "./api";

export const CONSENT_EVENT_LABELS: Record<string, string> = {
  requested: "Access requested",
  granted: "Access granted",
  rejected: "Request declined",
  revoked: "Access revoked",
  viewed_profile: "Profile viewed",
  viewed_cvs: "Approved CV viewed",
  viewed_evidence: "CV compared with a job",
};

interface BaseEvent {
  id: number;
  event_type: string;
  label: string;
  previous_status: string | null;
  new_status: string;
  occurred_at: string;
}

export interface CandidateConsentEvent extends BaseEvent {
  organization_id: number;
  organization_name: string;
  actor_label: string;
}

export interface OrganizationConsentEvent extends BaseEvent {
  access_request_id: number | null;
  candidate_id: number | null;
  candidate_label: string;
  actor_label: string;
}

export interface PlatformConsentEvent extends BaseEvent {
  organization_id: number;
  organization_name: string;
  candidate_id: number;
  actor_user_id: number;
}

export interface ConsentPage<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface HistoryQuery {
  limit?: number;
  offset?: number;
  event_type?: string;
}

function clean(query: HistoryQuery): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  if (query.limit) out.limit = query.limit;
  if (query.offset) out.offset = query.offset;
  if (query.event_type) out.event_type = query.event_type;
  return out;
}

export async function myConsentHistory(query: HistoryQuery = {}, signal?: AbortSignal) {
  return (await api.get<ConsentPage<CandidateConsentEvent>>("/api/v1/candidate-access/history/mine", { params: clean(query), signal })).data;
}

export async function organizationConsentHistory(organizationId: number, query: HistoryQuery = {}, signal?: AbortSignal) {
  return (
    await api.get<ConsentPage<OrganizationConsentEvent>>("/api/v1/candidate-access/history", {
      params: { organization_id: organizationId, ...clean(query) },
      signal,
    })
  ).data;
}

export async function platformConsentEvents(query: HistoryQuery & { organization_id?: number } = {}, signal?: AbortSignal) {
  const params: Record<string, string | number> = clean(query);
  if (query.organization_id) params.organization_id = query.organization_id;
  return (await api.get<ConsentPage<PlatformConsentEvent>>("/api/v1/admin/consent-events", { params, signal })).data;
}

export function hasMore(page: ConsentPage<unknown>, loaded: number): boolean {
  return loaded < page.total;
}
