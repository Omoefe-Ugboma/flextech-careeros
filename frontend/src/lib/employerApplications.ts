// Applications sent to employers through CareerOS, and the employer's
// pipeline. Off unless the server says otherwise (publicConfig.ts). The
// server enforces every rule; this file only calls it and labels.

import api from "./api";
import type { Tone } from "./format";

export const STAGES = ["received", "reviewing", "interview", "offer", "hired", "not_selected"] as const;
export type Stage = (typeof STAGES)[number];

export const STAGE_VIEW: Record<Stage, { label: string; tone: Tone; candidate: string }> = {
  received: { label: "Received", tone: "blue", candidate: "Received by the employer" },
  reviewing: { label: "In review", tone: "violet", candidate: "The employer is reviewing it" },
  interview: { label: "Interview", tone: "amber", candidate: "Moved to interview" },
  offer: { label: "Offer", tone: "green", candidate: "Moved to offer" },
  hired: { label: "Hired", tone: "green", candidate: "Marked as hired" },
  not_selected: { label: "Not selected", tone: "gray", candidate: "Not selected this time" },
};

export interface SendingStatus {
  sent: {
    stage: Stage;
    content_version: number;
    submitted_at: string;
    stage_changed_at: string;
    withdrawn_at: string | null;
    history: { kind: string; stage: Stage | null; occurred_at: string }[];
  } | null;
  can_send: boolean;
  reason_code: string | null;
  reason: string | null;
}

export interface ReceivedApplication {
  id: number;
  candidate_name: string;
  candidate_headline: string | null;
  job_id: number;
  job_title: string;
  stage: Stage;
  submitted_at: string;
  stage_changed_at: string;
}

export interface ReceivedList {
  total: number;
  counts: Record<Stage, number>;
  items: ReceivedApplication[];
}

export interface ReceivedDetail extends ReceivedApplication {
  email: string;
  phone: string | null;
  location: string | null;
  cover_letter: string;
  fit_points: string[];
  cv: Record<string, unknown>;
  events: { kind: string; stage: Stage | null; note: string | null; actor: string | null; occurred_at: string }[];
}

export const PAGE_SIZE = 50;

export async function sendingStatus(applicationId: number, signal?: AbortSignal): Promise<SendingStatus> {
  return (await api.get<SendingStatus>(`/api/v1/job-applications/${applicationId}/employer`, { signal })).data;
}

export async function sendToEmployer(applicationId: number, contentVersion: number): Promise<SendingStatus> {
  const body = { content_version: contentVersion };
  return (await api.post<SendingStatus>(`/api/v1/job-applications/${applicationId}/employer`, body)).data;
}

const received = (organizationId: number) => `/api/v1/organizations/${organizationId}/applications`;

export async function receivedApplications(
  organizationId: number,
  filter: { stage?: Stage; job_id?: number; offset?: number },
  signal?: AbortSignal,
): Promise<ReceivedList> {
  const params = { ...filter, limit: PAGE_SIZE };
  return (await api.get<ReceivedList>(received(organizationId), { params, signal })).data;
}

export async function receivedApplication(organizationId: number, id: number, signal?: AbortSignal): Promise<ReceivedDetail> {
  return (await api.get<ReceivedDetail>(`${received(organizationId)}/${id}`, { signal })).data;
}

export async function changeStage(
  organizationId: number, id: number, expected: Stage, stage: Stage, note: string,
): Promise<ReceivedDetail> {
  const body = { expected_stage: expected, stage, note: note.trim() || null };
  return (await api.post<ReceivedDetail>(`${received(organizationId)}/${id}/stage`, body)).data;
}

export async function addNote(organizationId: number, id: number, note: string): Promise<ReceivedDetail> {
  return (await api.post<ReceivedDetail>(`${received(organizationId)}/${id}/notes`, { note: note.trim() })).data;
}
