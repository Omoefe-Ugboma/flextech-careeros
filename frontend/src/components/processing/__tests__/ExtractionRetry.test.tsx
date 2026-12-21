// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import CVPage from "../../../pages/CVPage";
import EmployerJobsPage from "../../../pages/EmployerJobsPage";
import { mockApi, renderPage } from "../../../test/render";

const candidate = { id: 7, user_id: 1, full_name: "Casey Candidate", email: "casey.candidate@example.com" };

const cv = (overrides: Record<string, unknown> = {}) => ({
  id: 11,
  candidate_id: 7,
  original_filename: "casey.pdf",
  stored_filename: "x.pdf",
  file_type: "pdf",
  file_size: 1000,
  processing_status: "extraction_failed",
  processing_failure_reason: "provider_unreachable",
  extracted_data: null,
  approved_data: null,
  review_status: "pending_review",
  reviewed_at: null,
  created_at: "2026-12-20T10:00:00Z",
  is_active: false,
  ...overrides,
});

const status = (overrides: Record<string, unknown> = {}) => ({
  status: 200,
  data: {
    can_retry: true,
    blocked_reason: null,
    retries_used: 1,
    retries_allowed: 3,
    retry_after_seconds: null,
    attempts: [
      { attempt: 2, trigger: "retry", outcome: "extraction_failed", failure_reason: "provider_unreachable", finished_at: "2026-12-20T10:05:00Z" },
      { attempt: 1, trigger: "automatic", outcome: "extraction_failed", failure_reason: "provider_timeout", finished_at: "2026-12-20T10:00:00Z" },
    ],
    ...overrides,
  },
});

describe("CV extraction retry", () => {
  it("explains the failure, shows retries left and the history", async () => {
    mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": { status: 200, data: [cv()] },
      "GET /api/v1/candidates/me/cvs/:id/extraction": status(),
    });
    renderPage(<CVPage />);
    expect(await screen.findByText("The AI service could not be reached.")).toBeInTheDocument();
    expect(await screen.findByText("2 of 3 retries left.")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Show attempts (2)" }));
    const attempts = screen.getByRole("list", { name: "Extraction attempts" });
    expect(within(attempts).getAllByRole("listitem")).toHaveLength(2);
    expect(within(attempts).getByText("The AI service took too long to answer.")).toBeInTheDocument();
  });

  it("retries, reloads, and shows the review once it succeeds", async () => {
    let processed = false;
    const server = mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": () => ({
        status: 200,
        data: [processed ? cv({ processing_status: "processed", processing_failure_reason: null, extracted_data: { skills: ["SQL"] } }) : cv()],
      }),
      "GET /api/v1/candidates/me/cvs/:id/extraction": status(),
      "POST /api/v1/candidates/me/cvs/:id/retry": () => {
        processed = true;
        return { status: 200, data: cv({ processing_status: "processed" }) };
      },
    });
    renderPage(<CVPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Extraction succeeded. Review the extracted information.")).toBeInTheDocument();
    expect(server.calls("POST /api/v1/candidates/me/cvs/:id/retry")).toHaveLength(1);
    expect(server.calls("POST /api/v1/candidates/me/cvs/:id/retry")[0].config.timeout).toBe(180_000);
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it.each([
    ["retry_limit_reached", "This has been retried 3 times, the most allowed."],
    ["permanent_failure", "Trying again will not help with this problem."],
  ])("no retry button when blocked (%s), with what to do instead", async (blocked, text) => {
    mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": { status: 200, data: [cv()] },
      "GET /api/v1/candidates/me/cvs/:id/extraction": status({ can_retry: false, blocked_reason: blocked }),
    });
    renderPage(<CVPage />);
    expect(await screen.findByText(new RegExp(text.replace(/[.]/g, "\\.")))).toBeInTheDocument();
    expect(screen.getByText(/upload a text-based PDF or DOCX/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("shows the wait time when cooling down", async () => {
    mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": { status: 200, data: [cv()] },
      "GET /api/v1/candidates/me/cvs/:id/extraction": status({ can_retry: false, blocked_reason: "cooling_down", retry_after_seconds: 42 }),
    });
    renderPage(<CVPage />);
    expect(await screen.findByText(/You can try again in 42 seconds\./)).toBeInTheDocument();
  });

  it("checks again by itself when the wait is over", async () => {
    let calls = 0;
    mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": { status: 200, data: [cv()] },
      "GET /api/v1/candidates/me/cvs/:id/extraction": () =>
        ++calls === 1 ? status({ can_retry: false, blocked_reason: "cooling_down", retry_after_seconds: 1 }) : status(),
    });
    renderPage(<CVPage />);
    expect(await screen.findByText(/You can try again in 1 seconds\./)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Try again" }, { timeout: 3000 })).toBeInTheDocument();
  });

  it("shows the server's refusal (e.g. a concurrent retry) and refreshes the status", async () => {
    const server = mockApi({
      "GET /api/v1/candidates/me": { status: 200, data: candidate },
      "GET /api/v1/candidates/me/cvs": { status: 200, data: [cv()] },
      "GET /api/v1/candidates/me/cvs/:id/extraction": status(),
      "POST /api/v1/candidates/me/cvs/:id/retry": { status: 409, data: { detail: "This CV is already being processed. Refresh to see the result." } },
    });
    renderPage(<CVPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("This CV is already being processed. Refresh to see the result.")).toBeInTheDocument();
    expect(server.calls("GET /api/v1/candidates/me/cvs/:id/extraction").length).toBeGreaterThanOrEqual(2);
  });
});

describe("job extraction retry", () => {
  const workspace = {
    status: 200,
    data: {
      roles: [],
      organizations: [
        { id: 3, name: "Northwind Synthetic Ltd", role: "recruiter", membership_status: "active", is_verified: true, is_active: true, can_manage_jobs: true },
      ],
    },
  };
  const failedJob = {
    id: 9,
    job_title: "Platform Engineer",
    company_name: "Northwind Synthetic Ltd",
    location: null,
    original_description: "x".repeat(60),
    extracted_data: null,
    processing_status: "extraction_failed",
    processing_failure_reason: "provider_timeout",
    visibility_status: "draft",
    created_at: "2026-12-20T10:00:00Z",
  };

  it("retries a failed job for its organisation and reports the result", async () => {
    const server = mockApi({
      "GET /api/v1/me/workspace": workspace,
      "GET /api/v1/job-descriptions": { status: 200, data: [failedJob] },
      "GET /api/v1/job-descriptions/:id/extraction": status({ retries_used: 0 }),
      "POST /api/v1/job-descriptions/:id/retry-extraction": { status: 200, data: { ...failedJob, processing_status: "processed" } },
    });
    renderPage(<EmployerJobsPage />);
    expect(await screen.findByText("The AI service took too long to answer.")).toBeInTheDocument();
    await userEvent.setup().click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent('The requirements of "Platform Engineer" were extracted.');
    expect(server.calls("POST /api/v1/job-descriptions/:id/retry-extraction")[0].config.params).toEqual({ organization_id: 3 });
  });
});
