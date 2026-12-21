import { describe, expect, it } from "vitest";

import {
  availableActions,
  canEdit,
  changedFields,
  draftFromJob,
  employerErrorMessage,
  isEmployer,
  isJobSeeker,
  managedOrganizations,
  statusLabel,
  toCreateBody,
  validateDraft,
  type Workspace,
} from "./employerJobs";
import type { Job } from "../types/job";

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 1,
    job_title: "Data Analyst",
    company_name: "Example Ltd",
    location: null,
    original_description: "x".repeat(60),
    extracted_data: {
      responsibilities: [],
      required_skills: ["SQL"],
      preferred_skills: [],
      qualifications: [],
      experience_requirement: null,
      employment_type: null,
    },
    processing_status: "processed",
    visibility_status: "draft",
    created_at: "2026-12-17T10:00:00Z",
    ...overrides,
  };
}

const valid = { job_title: "Data Analyst", location: "", original_description: "d".repeat(50) };

describe("validateDraft", () => {
  it("accepts a valid draft", () => {
    expect(validateDraft(valid)).toEqual({});
  });

  it("rejects a short title and description, counting trimmed text", () => {
    const errors = validateDraft({ job_title: " a ", location: "", original_description: ` ${"d".repeat(49)} ` });
    expect(errors.job_title).toBeDefined();
    expect(errors.original_description).toContain("50");
  });

  it("rejects text over the limits", () => {
    const errors = validateDraft({
      job_title: "t".repeat(256),
      location: "l".repeat(256),
      original_description: "d".repeat(30_001),
    });
    expect(Object.keys(errors).sort()).toEqual(["job_title", "location", "original_description"]);
  });
});

describe("toCreateBody", () => {
  it("trims values and sends a blank location as null", () => {
    expect(toCreateBody({ job_title: "  Analyst ", location: "  ", original_description: " text " })).toEqual({
      job_title: "Analyst",
      location: null,
      original_description: "text",
    });
  });

  it("never sends a company name (the server uses the verified organisation's)", () => {
    expect(toCreateBody(valid)).not.toHaveProperty("company_name");
  });
});

describe("availableActions mirrors the backend rules", () => {
  it("publishes only a processed draft with extracted data", () => {
    expect(availableActions(job())).toEqual(["publish"]);
    expect(availableActions(job({ processing_status: "failed" }))).toEqual([]);
    expect(availableActions(job({ extracted_data: null }))).toEqual([]);
  });

  it("archives only a published job", () => {
    expect(availableActions(job({ visibility_status: "published" }))).toEqual(["archive"]);
    expect(availableActions(job({ visibility_status: "archived" }))).toEqual([]);
  });
});

describe("statusLabel", () => {
  it("describes each state", () => {
    expect(statusLabel(job())).toContain("ready to publish");
    expect(statusLabel(job({ processing_status: "pending" }))).toContain("extracting");
    expect(statusLabel(job({ processing_status: "failed" }))).toContain("could not");
    expect(statusLabel(job({ processing_status: "extraction_failed" }))).toContain("could not");
    expect(statusLabel(job({ visibility_status: "published" }))).toContain("Published");
    expect(statusLabel(job({ visibility_status: "archived" }))).toBe("Archived");
  });
});

describe("workspace helpers", () => {
  const workspace: Workspace = {
    roles: ["company_admin"],
    organizations: [
      { id: 1, name: "A", role: "company_admin", membership_status: "active", is_verified: true, is_active: true, can_manage_jobs: true },
      { id: 2, name: "B", role: "recruiter", membership_status: "active", is_verified: false, is_active: true, can_manage_jobs: false },
    ],
  };

  it("returns only organisations whose jobs can be managed", () => {
    expect(managedOrganizations(workspace).map((o) => o.id)).toEqual([1]);
  });

  it("identifies employers and job seekers", () => {
    expect(isEmployer(workspace)).toBe(true);
    expect(isJobSeeker(workspace)).toBe(false);
    expect(isEmployer({ roles: ["job_seeker"], organizations: [] })).toBe(false);
    expect(isJobSeeker({ roles: ["job_seeker"], organizations: [] })).toBe(true);
  });
});

describe("employerErrorMessage", () => {
  const http = (status: number, detail: string | null = null) =>
    ({ kind: "http", status, code: null, detail, requestId: null }) as const;

  it("explains permission, conflict, validation and busy errors", () => {
    expect(employerErrorMessage(http(403), "x")).toContain("verified");
    expect(employerErrorMessage(http(409, "Only draft job descriptions can be published."), "x")).toBe(
      "Only draft job descriptions can be published.",
    );
    expect(employerErrorMessage(http(422), "x")).toContain("not valid");
    expect(employerErrorMessage(http(503), "x")).toContain("busy");
  });

  it("never shows a server error's detail", () => {
    expect(employerErrorMessage(http(500, "internal"), "Could not save.")).toBe("Could not save.");
  });

  it("warns that a timed-out create may have been saved", () => {
    expect(employerErrorMessage({ kind: "timeout" }, "x")).toContain("may have been saved");
  });
});

describe("job editing helpers", () => {
  it("round-trips a saved job into a draft with no changes", () => {
    const saved = job({ location: "Leeds" });
    expect(changedFields(saved, draftFromJob(saved))).toEqual({});
    expect(changedFields(job(), draftFromJob(job()))).toEqual({});
  });

  it("sends only changed, trimmed fields", () => {
    const saved = job({ location: "Leeds" });
    expect(changedFields(saved, { ...draftFromJob(saved), job_title: "  Senior Data Analyst " })).toEqual({
      job_title: "Senior Data Analyst",
    });
    expect(changedFields(saved, { ...draftFromJob(saved), location: "   " })).toEqual({ location: null });
    const description = "y".repeat(60);
    expect(changedFields(saved, { ...draftFromJob(saved), original_description: description })).toEqual({
      original_description: description,
    });
  });

  it("whitespace-only differences in the description are not changes", () => {
    const saved = job();
    expect(changedFields(saved, { ...draftFromJob(saved), original_description: `  ${saved.original_description}\n` })).toEqual({});
  });

  it("archived jobs cannot be edited; drafts and published jobs can", () => {
    expect(canEdit(job({ visibility_status: "archived" }))).toBe(false);
    expect(canEdit(job({ visibility_status: "draft" }))).toBe(true);
    expect(canEdit(job({ visibility_status: "published" }))).toBe(true);
  });
});
