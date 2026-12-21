// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import AdminUsersPage from "../AdminUsersPage";
import { mockApi, renderPage, workspaces } from "../../../test/render";

const base = { full_name: null, is_active: true, is_verified: true, created_at: "2026-12-01T00:00:00Z", platform_roles: [], memberships: [] };
const casey = { ...base, id: 1, email: "casey.candidate@example.com", platform_roles: ["platform_admin"] };
const dana = { ...base, id: 2, email: "dana.candidate@example.com", legal_hold: false };
const evan = { ...base, id: 3, email: "evan.held@example.com", legal_hold: true };

function server(users = [casey, dana, evan]) {
  let list = users.map((u) => ({ legal_hold: false, ...u }));
  return mockApi({
    "GET /api/v1/admin/users": () => ({ status: 200, data: { total: list.length, limit: 25, offset: 0, users: list } }),
    "POST /api/v1/admin/users/:id/legal-hold": (call: { url: string }) => {
      const id = Number(call.url.split("/")[5]);
      list = list.map((u) => (u.id === id ? { ...u, legal_hold: true } : u));
      return { status: 200, data: { hold: { id: 9 } } };
    },
    "POST /api/v1/admin/users/:id/legal-hold/release": (call: { url: string }) => {
      const id = Number(call.url.split("/")[5]);
      list = list.map((u) => (u.id === id ? { ...u, legal_hold: false } : u));
      return { status: 200, data: { hold: null } };
    },
  } as never);
}

function row(email: string) {
  return screen.getByText(email).closest("tr") as HTMLElement;
}

describe("Admin users: legal hold", () => {
  it("shows held accounts and offers no hold on your own account", async () => {
    server();
    renderPage(<AdminUsersPage />, { workspace: workspaces.platformAdmin() });
    await screen.findByText("evan.held@example.com");
    expect(within(row("evan.held@example.com")).getByText("Legal hold")).toBeInTheDocument();
    expect(within(row("evan.held@example.com")).getByRole("button", { name: "Release hold" })).toBeInTheDocument();
    expect(within(row("casey.candidate@example.com")).queryByRole("button", { name: /hold/i })).toBeNull();
  });

  it("needs a reason, then places the hold", async () => {
    const api = server();
    renderPage(<AdminUsersPage />, { workspace: workspaces.platformAdmin() });
    const user = userEvent.setup();
    await screen.findByText("dana.candidate@example.com");
    await user.click(within(row("dana.candidate@example.com")).getByRole("button", { name: "Legal hold" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/the user is not told/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Place hold" }));
    expect(api.calls("POST /api/v1/admin/users/:id/legal-hold")).toHaveLength(0);

    await user.type(within(dialog).getByLabelText(/Reason/), "Synthetic   litigation notice");
    await user.click(within(dialog).getByRole("button", { name: "Place hold" }));
    expect(await screen.findByText("Legal hold placed on dana.candidate@example.com.")).toBeInTheDocument();
    const [call] = api.calls("POST /api/v1/admin/users/:id/legal-hold");
    expect(call.url).toBe("/api/v1/admin/users/2/legal-hold");
    expect(api.body(call)).toEqual({ confirm: true, reason: "Synthetic litigation notice" });
    expect(await within(row("dana.candidate@example.com")).findByText("Legal hold", { selector: ".badge" })).toBeInTheDocument();
  });

  it("releases a hold with a reason", async () => {
    const api = server();
    renderPage(<AdminUsersPage />, { workspace: workspaces.platformAdmin() });
    const user = userEvent.setup();
    await screen.findByText("evan.held@example.com");
    await user.click(within(row("evan.held@example.com")).getByRole("button", { name: "Release hold" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Reason/), "Synthetic matter closed");
    await user.click(within(dialog).getByRole("button", { name: "Release hold" }));
    expect(await screen.findByText("Legal hold released for evan.held@example.com.")).toBeInTheDocument();
    expect(api.calls("POST /api/v1/admin/users/:id/legal-hold/release").map((c) => c.url)).toEqual([
      "/api/v1/admin/users/3/legal-hold/release",
    ]);
  });
});
