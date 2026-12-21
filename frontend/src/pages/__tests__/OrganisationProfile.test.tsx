// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import OrganisationProfilePage from "../OrganisationProfilePage";
import AdminOrganisationsPage from "../admin/AdminOrganisationsPage";
import { changedProfileFields, validateProfileDraft } from "../../lib/organizationProfile";
import { mockApi, renderPage, workspaces } from "../../test/render";

const profile = (overrides: Record<string, unknown> = {}) => ({
  id: 1,
  name: "Northwind Synthetic Ltd",
  company_email: "hr@northwind.example.com",
  website: null,
  contact_phone: "+44 20 7946 0000",
  description: null,
  is_verified: true,
  can_edit: true,
  pending_change: null,
  latest_decision: null,
  ...overrides,
});

const pendingChange = {
  id: 4,
  status: "pending",
  proposed: { name: "Northwind Holdings" },
  previous: { name: "Northwind Synthetic Ltd" },
  review_reason: null,
  created_at: "2026-12-21T09:00:00Z",
  reviewed_at: null,
};

describe("organisation profile helpers", () => {
  it("sends only changed, trimmed fields", () => {
    const p = profile() as never;
    expect(changedProfileFields(p, { name: " Northwind  Synthetic Ltd ", website: "", contact_phone: "+44 20 7946 0000", description: "" })).toEqual({});
    expect(changedProfileFields(p, { name: "Northwind Synthetic Ltd", website: " https://nw.example.com ", contact_phone: "", description: "Hi" })).toEqual({
      website: "https://nw.example.com",
      contact_phone: "",
      description: "Hi",
    });
  });

  it("validates like the server", () => {
    const ok = { name: "Acme", website: "", contact_phone: "", description: "" };
    expect(validateProfileDraft(ok)).toEqual({});
    expect(validateProfileDraft({ ...ok, website: "javascript:alert(1)" }).website).toBeTruthy();
    expect(validateProfileDraft({ ...ok, website: "http://acme.example.com" }).website).toBeTruthy();
    expect(validateProfileDraft({ ...ok, name: "x" }).name).toBeTruthy();
    expect(validateProfileDraft({ ...ok, contact_phone: "call me" }).contact_phone).toBeTruthy();
  });
});

describe("organisation profile page", () => {
  it("company admins edit; the result says what applied and what awaits review", async () => {
    const server = mockApi({
      "GET /api/v1/organizations/:id/profile": { status: 200, data: profile() },
      "PATCH /api/v1/organizations/:id/profile": {
        status: 200,
        data: { profile: profile({ description: "We make synthetic widgets.", pending_change: pendingChange }), applied: ["description"], awaiting_review: ["name"] },
      },
    });
    renderPage(<OrganisationProfilePage />, { workspace: workspaces.companyAdmin() });
    const user = userEvent.setup();
    const name = await screen.findByLabelText(/^Name/);
    await user.clear(name);
    await user.type(name, "Northwind Holdings");
    await user.type(screen.getByLabelText(/^Description/), "We make synthetic widgets.");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Description updated. Name sent for review.")).toBeInTheDocument();
    expect(JSON.parse(server.calls("PATCH /api/v1/organizations/:id/profile")[0].config.data)).toEqual({
      name: "Northwind Holdings",
      description: "We make synthetic widgets.",
    });
    expect(screen.getByText("Waiting for review")).toBeInTheDocument();
    expect(screen.getByText(/Name: Northwind Synthetic Ltd → Northwind Holdings/)).toBeInTheDocument();
  });

  it("refuses an unsafe website before sending", async () => {
    const server = mockApi({ "GET /api/v1/organizations/:id/profile": { status: 200, data: profile() } });
    renderPage(<OrganisationProfilePage />, { workspace: workspaces.companyAdmin() });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/^Website/), "javascript:alert(1)");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(screen.getByText(/starting with https:\/\//)).toBeInTheDocument();
    expect(server.calls("PATCH /api/v1/organizations/:id/profile")).toHaveLength(0);
  });

  it("recruiters see the details read-only", async () => {
    mockApi({ "GET /api/v1/organizations/:id/profile": { status: 200, data: profile({ can_edit: false }) } });
    renderPage(<OrganisationProfilePage />, { workspace: workspaces.recruiter() });
    expect(await screen.findByText("Read only")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });

  it("shows a rejection with its reason", async () => {
    mockApi({
      "GET /api/v1/organizations/:id/profile": {
        status: 200,
        data: profile({ latest_decision: { ...pendingChange, status: "rejected", review_reason: "Does not match company records" } }),
      },
    });
    renderPage(<OrganisationProfilePage />, { workspace: workspaces.companyAdmin() });
    expect(await screen.findByText("Change not approved")).toBeInTheDocument();
    expect(screen.getByText(/Reason: Does not match company records/)).toBeInTheDocument();
  });

  it("withdraws a pending change", async () => {
    let withdrawn = false;
    const server = mockApi({
      "GET /api/v1/organizations/:id/profile": () => ({ status: 200, data: profile({ pending_change: withdrawn ? null : pendingChange }) }),
      "DELETE /api/v1/organizations/:id/profile/pending-change": () => {
        withdrawn = true;
        return { status: 204 };
      },
    });
    renderPage(<OrganisationProfilePage />, { workspace: workspaces.companyAdmin() });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Withdraw change" }));
    expect(await screen.findByText("The change was withdrawn.")).toBeInTheDocument();
    expect(server.calls("DELETE /api/v1/organizations/:id/profile/pending-change")).toHaveLength(1);
    expect(screen.queryByText("Waiting for review")).not.toBeInTheDocument();
  });
});

describe("platform admin review of profile changes", () => {
  it("approves with confirmation; rejection needs a reason", async () => {
    const server = mockApi({
      "GET /api/v1/admin/organizations": { status: 200, data: [] },
      "GET /api/v1/admin/organization-profile-changes": {
        status: 200,
        data: [{ ...pendingChange, organization_id: 1, organization_name: "Northwind Synthetic Ltd", requested_by_user_id: 2 }],
      },
      "POST /api/v1/admin/organization-profile-changes/:id/approve": { status: 200, data: {} },
      "POST /api/v1/admin/organization-profile-changes/:id/reject": { status: 200, data: {} },
    });
    renderPage(<AdminOrganisationsPage />, { workspace: workspaces.platformAdmin() });
    const list = await screen.findByRole("list", { name: "Requested profile changes" });
    expect(within(list).getByText("Northwind Holdings")).toBeInTheDocument();
    const user = userEvent.setup();

    await user.click(within(list).getByRole("button", { name: "Reject change" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Reject change" }));
    expect(server.calls("POST /api/v1/admin/organization-profile-changes/:id/reject")).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await user.click(within(list).getByRole("button", { name: "Approve change" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve change" }));
    expect(await screen.findByText("The change for Northwind Synthetic Ltd was approved.")).toBeInTheDocument();
    expect(JSON.parse(server.calls("POST /api/v1/admin/organization-profile-changes/:id/approve")[0].config.data)).toEqual({ confirm: true });
  });
});
