// Typed calls for the career workspace endpoints. Errors are turned into
// safe messages with toApiError/messageFor (lib/applicationsApi.ts).

import axios from "axios";

import api from "./api";
import { messageFor, toApiError } from "./applicationsApi";
import type { Candidate, CandidateCreate } from "../types/candidate";
import type { CVDocument } from "../types/cv";
import type {
  ActivityItem,
  Analytics,
  Dashboard,
  InterviewPreparation,
  InterviewSummary,
  JobListing,
  JobSearchParams,
  JobSearchResult,
  NotificationList,
  NotificationPreferences,
  PracticeAnswer,
  ProfileDetails,
  ProfileDetailsRead,
  SkillGap,
  TrackingStage,
  TrackingSummary,
} from "../types/career";

const TIMEOUT = 30_000;
// Interview preparation calls the AI synchronously (same deadline as
// application generation, see GENERATE_TIMEOUT_MS).
export const AI_TIMEOUT_MS = 150_000;

// Like messageFor, but a 404 shows the server's own detail (it names
// what was not found) and a deliberate 502/503 (AI not configured, AI
// busy, AI response rejected) shows the server's safe message.
export function errorMessage(err: unknown, fallback: string): string {
  const error = toApiError(err);
  if (error.kind === "http") {
    if (error.status === 404) return error.detail ?? fallback;
    if ((error.status === 502 || error.status === 503) && error.detail) return error.detail;
    if (error.status === 409 || error.status === 400 || error.status === 422) return error.detail ?? fallback;
  }
  return messageFor(error, fallback);
}

export function isNotFound(err: unknown): boolean {
  return axios.isAxiosError(err) && err.response?.status === 404;
}

async function get<T>(url: string, signal?: AbortSignal, params?: object): Promise<T> {
  return (await api.get<T>(url, { timeout: TIMEOUT, signal, params })).data;
}

// --- candidate & profile -------------------------------------------------

export async function getCandidateOrNull(signal?: AbortSignal): Promise<Candidate | null> {
  try {
    return await get<Candidate>("/api/v1/candidates/me", signal);
  } catch (err) {
    if (isNotFound(err)) return null;
    throw err;
  }
}

export async function saveCandidate(existing: Candidate | null, body: CandidateCreate): Promise<Candidate> {
  const response = existing
    ? await api.put<Candidate>(`/api/v1/candidates/${existing.id}`, body, { timeout: TIMEOUT })
    : await api.post<Candidate>("/api/v1/candidates", body, { timeout: TIMEOUT });
  return response.data;
}

export const getProfileDetails = (signal?: AbortSignal) =>
  get<ProfileDetailsRead>("/api/v1/candidates/me/details", signal);

export async function saveProfileDetails(details: ProfileDetails): Promise<ProfileDetailsRead> {
  return (await api.put<ProfileDetailsRead>("/api/v1/candidates/me/details", details, { timeout: TIMEOUT })).data;
}

export async function listMyCVs(signal?: AbortSignal): Promise<CVDocument[]> {
  try {
    return await get<CVDocument[]>("/api/v1/candidates/me/cvs", signal);
  } catch (err) {
    if (isNotFound(err)) return [];
    throw err;
  }
}

export async function deleteCV(id: number): Promise<void> {
  await api.delete(`/api/v1/candidates/me/cvs/${id}`, { timeout: TIMEOUT });
}

export async function downloadCV(id: number, filename: string): Promise<void> {
  const response = await api.get<Blob>(`/api/v1/candidates/me/cvs/${id}/download`, {
    timeout: 60_000,
    responseType: "blob",
  });
  const url = URL.createObjectURL(response.data);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// --- insights ------------------------------------------------------------

export const getDashboard = (signal?: AbortSignal) => get<Dashboard>("/api/v1/me/dashboard", signal);
export const getAnalytics = (days: number, signal?: AbortSignal) =>
  get<Analytics>("/api/v1/me/analytics", signal, { days });
export const getActivity = (signal?: AbortSignal, limit = 30) =>
  get<ActivityItem[]>("/api/v1/me/activity", signal, { limit });
export const getNotifications = (signal?: AbortSignal) => get<NotificationList>("/api/v1/me/notifications", signal);
export const getSkillGap = (signal?: AbortSignal) => get<SkillGap>("/api/v1/me/skill-gap", signal);
export const getNotificationPreferences = (signal?: AbortSignal) =>
  get<NotificationPreferences>("/api/v1/me/preferences/notifications", signal);

export async function markNotificationsRead(): Promise<void> {
  await api.post("/api/v1/me/notifications/read", undefined, { timeout: TIMEOUT });
}

export async function saveNotificationPreferences(body: NotificationPreferences): Promise<NotificationPreferences> {
  return (await api.put<NotificationPreferences>("/api/v1/me/preferences/notifications", body, { timeout: TIMEOUT })).data;
}

// --- jobs ----------------------------------------------------------------

export function searchJobs(params: JobSearchParams, signal?: AbortSignal): Promise<JobSearchResult> {
  const clean = Object.fromEntries(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== "" && value !== false),
  );
  return get<JobSearchResult>("/api/v1/jobs/search", signal, { ...clean, limit: 100 });
}

export const getJob = (id: number, signal?: AbortSignal) => get<JobListing>(`/api/v1/jobs/${id}`, signal);

export async function setJobSaved(id: number, saved: boolean): Promise<void> {
  if (saved) await api.put(`/api/v1/jobs/${id}/save`, undefined, { timeout: TIMEOUT });
  else await api.delete(`/api/v1/jobs/${id}/save`, { timeout: TIMEOUT });
}

// --- tracking ------------------------------------------------------------

export const getTracking = (applicationId: number, signal?: AbortSignal) =>
  get<TrackingSummary>(`/api/v1/job-applications/${applicationId}/tracking`, signal);

export async function addTrackingEvent(
  applicationId: number,
  body: { stage: TrackingStage; occurred_on: string; note?: string | null; follow_up_on?: string | null },
): Promise<TrackingSummary> {
  return (
    await api.post<TrackingSummary>(`/api/v1/job-applications/${applicationId}/tracking`, body, { timeout: TIMEOUT })
  ).data;
}

export async function completeFollowUp(applicationId: number, eventId: number): Promise<TrackingSummary> {
  return (
    await api.post<TrackingSummary>(
      `/api/v1/job-applications/${applicationId}/tracking/${eventId}/follow-up-done`,
      undefined,
      { timeout: TIMEOUT },
    )
  ).data;
}

// --- interview preparation ----------------------------------------------

export const listInterviews = (signal?: AbortSignal) =>
  get<InterviewSummary[]>("/api/v1/interview-preparations", signal);
export const getInterview = (id: number, signal?: AbortSignal) =>
  get<InterviewPreparation>(`/api/v1/interview-preparations/${id}`, signal);

export async function createInterview(jobDescriptionId: number): Promise<InterviewPreparation> {
  return (
    await api.post<InterviewPreparation>(
      "/api/v1/interview-preparations",
      { job_description_id: jobDescriptionId },
      { timeout: AI_TIMEOUT_MS },
    )
  ).data;
}

export async function updateInterview(
  id: number,
  body: { notes?: string | null; answers?: Record<string, PracticeAnswer> },
): Promise<InterviewPreparation> {
  return (await api.patch<InterviewPreparation>(`/api/v1/interview-preparations/${id}`, body, { timeout: TIMEOUT })).data;
}

export async function deleteInterview(id: number): Promise<void> {
  await api.delete(`/api/v1/interview-preparations/${id}`, { timeout: TIMEOUT });
}

// --- account -------------------------------------------------------------

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await api.post(
    "/api/v1/auth/change-password",
    { current_password: currentPassword, new_password: newPassword },
    { timeout: TIMEOUT },
  );
}

export async function requestPasswordReset(email: string): Promise<void> {
  await api.post("/api/v1/auth/forgot-password", { email }, { timeout: TIMEOUT });
}

export async function resetPassword(token: string, newPassword: string): Promise<void> {
  await api.post("/api/v1/auth/reset-password", { token, new_password: newPassword }, { timeout: TIMEOUT });
}

export async function resendVerification(email: string): Promise<string> {
  const response = await api.post<{ message: string }>(
    "/api/v1/auth/resend-verification",
    { email },
    { timeout: TIMEOUT },
  );
  return response.data.message;
}
