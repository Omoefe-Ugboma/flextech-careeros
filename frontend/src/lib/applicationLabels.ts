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
  generation_interrupted: "Generation interrupted",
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

// ---------------------------------------------------------------------
// History events
//
// Descriptions are built from strict allowlists: known event types, and
// for each only the detail fields listed here, checked for type and
// range. Anything else (unknown types, unknown or malformed fields,
// hashes, IDs, raw JSON) is never shown.
// ---------------------------------------------------------------------

export type EventDescription = {
  title: string;
  detail: string | null;
};

const APPROVAL_CLEARED_REASONS: Record<string, string> = {
  edited: "because the content was edited",
  regenerated: "because the content was generated again",
  withdrawn: "because the application was withdrawn",
};

// A whole number from 0 to 1,000,000, or null.
function smallCount(value: unknown): number | null {
  return typeof value === "number" &&
    Number.isSafeInteger(value) &&
    value >= 0 &&
    value <= 1_000_000
    ? value
    : null;
}

function field(details: unknown, name: string): unknown {
  return typeof details === "object" && details !== null && !Array.isArray(details)
    ? (details as Record<string, unknown>)[name]
    : undefined;
}

// Known change groups only, by their labels.
function changeGroupLabels(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value
    .filter(
      (group): group is JobChangeGroup =>
        typeof group === "string" && Object.hasOwn(JOB_CHANGE_LABELS, group),
    )
    .map((group) => JOB_CHANGE_LABELS[group]);
}

export function describeEvent(eventType: string, details: unknown): EventDescription {
  switch (eventType) {
    case "created":
      return { title: "Application prepared", detail: null };

    case "generation_requested": {
      const attempt = smallCount(field(details, "generation_number"));
      return {
        title: "Generation requested",
        detail: attempt !== null && attempt > 0 ? `Attempt ${attempt}` : null,
      };
    }

    case "generation_completed": {
      const attempt = smallCount(field(details, "generation_number"));
      const version = smallCount(field(details, "content_version"));
      const parts: string[] = [];
      if (attempt !== null && attempt > 0) {
        parts.push(`attempt ${attempt}`);
      }
      if (version !== null) {
        parts.push(`saved as version ${version}`);
      }
      return {
        title: "Content generated",
        detail: parts.length > 0 ? capitalize(parts.join(", ")) : null,
      };
    }

    case "generation_failed": {
      const attempt = smallCount(field(details, "generation_number"));
      return {
        title: "Generation failed",
        detail:
          attempt !== null && attempt > 0
            ? `Attempt ${attempt}; previous content unchanged`
            : "Previous content unchanged",
      };
    }

    case "generation_interrupted": {
      const attempt = smallCount(field(details, "generation_number"));
      return {
        title: "Generation interrupted",
        detail:
          attempt !== null && attempt > 0
            ? `Attempt ${attempt}; nothing saved and not counted`
            : "Nothing saved and not counted",
      };
    }

    case "content_edited": {
      const parts: string[] = [];
      const version = smallCount(field(details, "content_version"));
      const removed = smallCount(field(details, "fit_points_removed"));
      if (field(details, "cover_letter_changed") === true) {
        parts.push("cover letter changed");
      }
      if (removed !== null && removed > 0) {
        parts.push(`${removed} fit point${removed === 1 ? "" : "s"} removed`);
      }
      if (version !== null) {
        parts.push(`saved as version ${version}`);
      }
      return {
        title: "Content edited",
        detail: parts.length > 0 ? capitalize(parts.join(", ")) : null,
      };
    }

    case "approved": {
      const version = smallCount(field(details, "content_version"));
      const groups =
        field(details, "job_change_acknowledged") === true
          ? changeGroupLabels(field(details, "job_changes"))
          : [];
      return {
        title: version !== null ? `Approved version ${version}` : "Approved",
        detail:
          groups.length > 0 ? `Job changes confirmed: ${groups.join(", ")}` : null,
      };
    }

    case "approval_invalidated": {
      const reason = field(details, "reason");
      const version = smallCount(field(details, "content_version"));
      const because =
        typeof reason === "string" && Object.hasOwn(APPROVAL_CLEARED_REASONS, reason)
          ? APPROVAL_CLEARED_REASONS[reason]
          : null;
      return {
        title: version !== null ? `Approval of version ${version} cleared` : "Approval cleared",
        detail: because ? capitalize(because) : null,
      };
    }

    case "withdrawn":
      return { title: "Application withdrawn", detail: null };

    default:
      return { title: "Other activity", detail: null };
  }
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
