// @vitest-environment jsdom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import EmployerJobsPage from "../EmployerJobsPage";
import { mockApi, renderPage } from "../../test/render";

const DESCRIPTION = "We are looking for a backend engineer who writes Python and SQL every day.";

const job = (overrides: Record<string, unknown> = {}) => ({
  id: 5,
  job_title: "Backend Engineer",
  company_name: "Northwind Synthetic Ltd",
  location: "Leeds",
  original_description: DESCRIPTION,
  extracted_data: {
    responsibilities: [],
    required_skills: ["Python"],
    preferred_skills: [],
    qualifications: [],
    experience_requirement: null,
    employment_type: null,
  },
  processing_status: "processed",
  visibility_status: "published",
  created_at: "2026-12-17T10:00:00Z",
  ...overrides,
});

const workspace = {
  status: 200,
  data: {
    roles: [],
    organizations: [
      { id: 3, name: "Northwind Synthetic Ltd", role: "company_admin", membership_status: "active", is_verified: true, is_active: true, can_manage_jobs: true },
    ],
  },
};

async function openEditor(jobs: unknown[]) {
  const server = mockApi({
    "GET /api/v1/me/workspace": workspace,
    "GET /api/v1/job-descriptions": { status: 200, data: jobs },
    "PATCH /api/v1/job-descriptions/:id": (call) => ({ status: 200, data: job({ ...JSON.parse(call.config.data), visibility_status: "draft" }) }),
  });
  renderPage(<EmployerJobsPage />);
  const card = (await screen.findByRole("heading", { name: "Backend Engineer" })).closest("li")!;
  const user = userEvent.setup();
  return { server, card, user };
}

describe("employer job editing", () => {
  it("edits the title, sends only that field, and explains the return to draft", async () => {
    const { server, card, user } = await openEditor([job()]);
    await user.click(within(card).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Backend Engineer" });
    expect(within(form).getByText(/returns this job to draft/)).toBeInTheDocument();
    const title = within(form).getByLabelText("Job title");
    await user.clear(title);
    await user.type(title, "Senior Backend Engineer");
    await user.click(within(form).getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      '"Senior Backend Engineer" was updated. It is back in draft and hidden from job seekers until you publish it again.',
    );
    const [patch] = server.calls("PATCH /api/v1/job-descriptions/:id");
    expect(JSON.parse(patch.config.data)).toEqual({ job_title: "Senior Backend Engineer" });
    expect(patch.config.params).toEqual({ organization_id: 3 });
    expect(patch.config.timeout).toBe(30_000);
  });

  it("a changed description uses the extraction timeout and says requirements were re-extracted", async () => {
    const { server, card, user } = await openEditor([job({ visibility_status: "draft" })]);
    await user.click(within(card).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Backend Engineer" });
    const text = within(form).getByLabelText("Job description");
    await user.type(text, " Kubernetes is a plus.");
    await user.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Its requirements were extracted again");
    expect(server.calls("PATCH /api/v1/job-descriptions/:id")[0].config.timeout).toBe(150_000);
  });

  it("validates before sending and sends nothing when nothing changed", async () => {
    const { server, card, user } = await openEditor([job()]);
    await user.click(within(card).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Backend Engineer" });
    const text = within(form).getByLabelText("Job description");
    await user.clear(text);
    await user.type(text, "too short");
    await user.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(within(form).getByText(/at least 50 characters/)).toBeInTheDocument();
    await user.click(within(form).getByRole("button", { name: "Cancel" }));
    await user.click(within(card).getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Nothing changed.");
    expect(server.calls("PATCH /api/v1/job-descriptions/:id")).toHaveLength(0);
  });

  it("archived jobs have no Edit button", async () => {
    const { card } = await openEditor([job({ visibility_status: "archived" })]);
    expect(within(card).queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("shows the server's conflict message (archived elsewhere)", async () => {
    mockApi({
      "GET /api/v1/me/workspace": workspace,
      "GET /api/v1/job-descriptions": { status: 200, data: [job()] },
      "PATCH /api/v1/job-descriptions/:id": { status: 409, data: { detail: "Archived job descriptions cannot be edited." } },
    });
    renderPage(<EmployerJobsPage />);
    const card = (await screen.findByRole("heading", { name: "Backend Engineer" })).closest("li")!;
    const user = userEvent.setup();
    await user.click(within(card).getByRole("button", { name: "Edit" }));
    const title = screen.getByRole("form", { name: "Edit Backend Engineer" }).querySelector("input")!;
    await user.type(title, " II");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Archived job descriptions cannot be edited."));
    // The form stays open with the user's text.
    expect(screen.getByRole("form", { name: "Edit Backend Engineer" })).toBeInTheDocument();
  });
});
