// Document questions and CV evidence (retrieval-augmented). The server
// decides which documents may be searched (your own approved CV, a
// published job, or a sharing candidate's CV for your organisation's
// job) and only answers from them; this file calls it and labels.

import api from "./api";
import { toApiError } from "./applicationsApi";
import { errorMessage } from "./careerApi";
import type { Tone } from "./format";

// Answers may index a CV and call the model: allow for the server's
// AI deadline, as other AI requests do.
const AI_TIMEOUT_MS = 150_000;

export const MAX_QUESTION_CHARS = 500;

export interface AnswerSource {
  id: string;
  kind: "cv" | "job";
  label: string;
  reference: string;
  text: string;
  similarity: number;
}

export interface Answer {
  answer: string;
  grounded: boolean;
  sources: AnswerSource[];
}

export interface EvidenceItem {
  reference: string;
  label: string;
  text: string;
  similarity: number;
}

export type RequirementKind = "required_skill" | "preferred_skill" | "qualification" | "experience";

export interface RequirementEvidence {
  requirement: string;
  kind: RequirementKind;
  supported: boolean;
  evidence: EvidenceItem[];
}

export interface JobEvidence {
  job_id: number;
  job_title: string;
  cv_document_id: number;
  supported: number;
  total: number;
  requirements: RequirementEvidence[];
}

export async function askDocuments(question: string, jobId?: number | null): Promise<Answer> {
  const body: { question: string; job_id?: number } = { question: question.trim() };
  if (jobId) body.job_id = jobId;
  return (await api.post<Answer>("/api/v1/assistant/ask", body, { timeout: AI_TIMEOUT_MS })).data;
}

export async function myJobEvidence(jobId: number): Promise<JobEvidence> {
  return (await api.get<JobEvidence>(`/api/v1/jobs/${jobId}/evidence`, { timeout: AI_TIMEOUT_MS })).data;
}

export async function sharedCandidateEvidence(organizationId: number, candidateId: number, jobId: number): Promise<JobEvidence> {
  return (await api.get<JobEvidence>(`/api/v1/candidate-access/candidates/${candidateId}/evidence`, {
    params: { organization_id: organizationId, job_id: jobId },
    timeout: AI_TIMEOUT_MS,
  })).data;
}

export const KIND_LABEL: Record<RequirementKind, string> = {
  required_skill: "Required skill",
  preferred_skill: "Preferred skill",
  qualification: "Qualification",
  experience: "Experience",
};

/** Requirements in the order a reader checks them: required first. */
export function orderRequirements(items: RequirementEvidence[]): RequirementEvidence[] {
  const rank: Record<RequirementKind, number> = { required_skill: 0, experience: 1, qualification: 2, preferred_skill: 3 };
  return [...items].sort((a, b) => rank[a.kind] - rank[b.kind]);
}

/** Similarity is closeness of meaning, not proof: described in words. */
export function closeness(similarity: number): { label: string; tone: Tone } {
  if (similarity >= 0.75) return { label: "Close match", tone: "green" };
  if (similarity >= 0.55) return { label: "Related", tone: "blue" };
  return { label: "Loosely related", tone: "gray" };
}

/** Problems the person can act on (no approved CV, daily limit, a
 * question that is too short) use the server's message. */
export function assistantErrorMessage(err: unknown, fallback: string): string {
  const error = toApiError(err);
  if (error.kind === "http" && (error.status === 409 || error.status === 429) && error.detail) return error.detail;
  return errorMessage(err, fallback);
}

export function questionProblem(question: string): string {
  const text = question.trim();
  if (text.length < 3) return "Ask a question of at least 3 characters.";
  if (text.length > MAX_QUESTION_CHARS) return `Keep your question under ${MAX_QUESTION_CHARS} characters.`;
  return "";
}
