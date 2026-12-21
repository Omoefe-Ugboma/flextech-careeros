// @vitest-environment jsdom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import EmployerCandidatesPage from "../../../pages/EmployerCandidatesPage";
import SharingPage from "../../../pages/SharingPage";
import AdminAuditPage from "../../../pages/admin/AdminAuditPage";
import { mockApi, renderPage, workspaces } from "../../../test/render";

const event = (id: number, extra: Record<string, unknown>) => ({
  id,
  label: "x",
  previous_status: null,
  new_status: "pending",
  occurred_at: "2026-12-01T10:00:00Z",
  ...extra,
});

const page = (items: unknown[], total = items.length) => ({ status: 200, data: { items, total, limit: 20, offset: 0 } });

describe("candidate consent history (Sharing page)", () => {
  it("lists events with organisation names and no staff names", async () => {
    mockApi({
      "GET /api/v1/candidate-access/requests/mine": { status: 200, data: [] },
      "GET /api/v1/candidate-access/history/mine": page([
        event(2, { event_type: "granted", organization_id: 7, organization_name: "Northwind Synthetic Ltd", actor_label: "You" }),
        event(1, { event_type: "requested", organization_id: 7, organization_name: "Northwind Synthetic Ltd", actor_label: "Northwind Synthetic Ltd team member" }),
      ]),
    });
    renderPage(<SharingPage />);
    const list = await screen.findByRole("list", { name: "History" });
    expect(within(list).getByText("Access granted")).toBeInTheDocument();
    expect(within(list).getByText("Access requested")).toBeInTheDocument();
    expect(within(list).getByText(/by Northwind Synthetic Ltd team member/)).toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 2")).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({
      "GET /api/v1/candidate-access/requests/mine": { status: 200, data: [] },
      "GET /api/v1/candidate-access/history/mine": page([]),
    });
    renderPage(<SharingPage />);
    expect(await screen.findByText("No consent activity yet")).toBeInTheDocument();
  });

  it("shows an error with a retry action", async () => {
    let calls = 0;
    mockApi({
      "GET /api/v1/candidate-access/requests/mine": { status: 200, data: [] },
      "GET /api/v1/candidate-access/history/mine": () => (++calls === 1 ? { status: 500 } : page([])),
    });
    renderPage(<SharingPage />);
    expect(await screen.findByText("History unavailable")).toBeInTheDocument();
    await userEvent.setup().click(screen.getAllByRole("button", { name: "Try again" }).at(-1)!);
    expect(await screen.findByText("No consent activity yet")).toBeInTheDocument();
  });

  it("filters by event type and loads older entries", async () => {
    const server = mockApi({
      "GET /api/v1/candidate-access/requests/mine": { status: 200, data: [] },
      "GET /api/v1/candidate-access/history/mine": (call) => {
        const offset = Number(call.config.params?.offset ?? 0);
        return page([event(100 - offset, { event_type: "revoked", organization_id: 7, organization_name: "N", actor_label: "You" })], 2);
      },
    });
    renderPage(<SharingPage />);
    await screen.findByText("Showing 1 of 2");
    await userEvent.setup().click(screen.getByRole("button", { name: "Load older entries" }));
    await screen.findByText("Showing 2 of 2");
    await userEvent.setup().selectOptions(screen.getByLabelText("Filter consent events"), "revoked");
    await waitFor(() =>
      expect(server.calls("GET /api/v1/candidate-access/history/mine").some((c) => c.config.params?.event_type === "revoked")).toBe(true),
    );
  });
});

describe("organisation consent history (Candidates page)", () => {
  const routes = {
    "GET /api/v1/candidate-access/requests": { status: 200, data: [] },
    "GET /api/v1/organizations/:id/jobs": { status: 200, data: [] },
    "GET /api/v1/job-descriptions": { status: 200, data: [] },
  };

  it("company admins see the history with the server's candidate labels", async () => {
    mockApi({
      ...routes,
      "GET /api/v1/candidate-access/history": page([
        event(1, { event_type: "revoked", access_request_id: 4, candidate_id: null, candidate_label: "Candidate not sharing (Request #4)", actor_label: "The candidate" }),
      ]),
    });
    renderPage(<EmployerCandidatesPage />, { workspace: workspaces.companyAdmin() });
    expect(await screen.findByText("Consent history")).toBeInTheDocument();
    expect(await screen.findByText("Candidate not sharing (Request #4)")).toBeInTheDocument();
  });

  it("recruiters do not get the history at all (no request is made)", async () => {
    const server = mockApi(routes);
    renderPage(<EmployerCandidatesPage />, { workspace: workspaces.recruiter() });
    await screen.findByText("Ask a candidate to share");
    expect(screen.queryByText("Consent history")).not.toBeInTheDocument();
    expect(server.calls("GET /api/v1/candidate-access/history")).toHaveLength(0);
  });
});

describe("platform consent events (Audit page)", () => {
  it("lists identifiers, not names", async () => {
    mockApi({
      "GET /api/v1/admin/audit-events": { status: 200, data: { events: [], next_before_id: null } },
      "GET /api/v1/admin/consent-events": page([
        event(1, { event_type: "viewed_profile", organization_id: 7, organization_name: "Northwind Synthetic Ltd", candidate_id: 12, actor_user_id: 3 }),
      ]),
    });
    renderPage(<AdminAuditPage />, { workspace: workspaces.platformAdmin() });
    expect(await screen.findByText(/candidate #12 · by user #3/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Candidate consent events" })).getByText("Profile viewed")).toBeInTheDocument();
  });
});
