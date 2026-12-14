// Display text for application states, shared by the list and detail
// pages.

import type {
  ApplicationStatus,
  JobChangeGroup,
  ProcessingStatus,
} from "../types/application";

export const STATUS_LABELS: Record<ApplicationStatus, string> = {
  draft: "Draft",
  approved: "Approved",
  withdrawn: "Withdrawn",
};

export const PROCESSING_LABELS: Record<ProcessingStatus, string> = {
  not_started: "Not generated yet",
  pending: "Generating",
  generated: "Content ready",
  generation_failed: "Generation failed",
};

export const JOB_CHANGE_LABELS: Record<JobChangeGroup, string> = {
  job_title: "Job title",
  company_name: "Company",
  location: "Location",
  requirements: "Requirements",
  description: "Description",
};

// Unknown values from a newer backend are shown as they are, not hidden.
export function labelFor<T extends string>(
  labels: Record<T, string>,
  value: string,
): string {
  return (labels as Record<string, string>)[value] ?? value;
}

export function formatDate(value: string | null): string {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString();
}

export function formatDateTime(value: string | null): string {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString();
}

// "work_experience" -> "Work experience".
export function sectionLabel(section: string): string {
  const text = section.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
