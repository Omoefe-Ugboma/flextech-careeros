// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import SettingsPage from "../SettingsPage";
import { mockApi, renderPage } from "../../test/render";

const prefs = { status: 200, data: { application_updates: true, interview_reminders: true, job_matches: true } };
const none: Record<string, unknown> = { status: "none", requested_at: null, scheduled_for: null, grace_days: 30, can_request: true, blocked_reason: null };
const scheduled = { ...none, status: "scheduled", requested_at: "2026-12-21T10:00:00Z", scheduled_for: "2027-01-20T10:00:00Z", can_request: false };

describe("Settings: delete account", () => {
  it("needs the password and the exact phrase, then signs out", async () => {
    const logout = vi.fn(async () => {});
    const server = mockApi({
      "GET /api/v1/me/preferences/notifications": { status: 200, data: prefs.data },
      "GET /api/v1/account/deletion": { status: 200, data: none },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "POST /api/v1/account/deletion": { status: 200, data: scheduled },
    });
    renderPage(<SettingsPage />, { auth: { logout } });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Delete my account" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText("Current password"), "synthetic-password-123");
    await user.type(within(dialog).getByLabelText(/Type DELETE MY ACCOUNT/), "delete my account");
    await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));
    expect(within(dialog).getByText("Type DELETE MY ACCOUNT to confirm.")).toBeInTheDocument();
    expect(server.calls("POST /api/v1/account/deletion")).toHaveLength(0);

    await user.clear(within(dialog).getByLabelText(/Type DELETE MY ACCOUNT/));
    await user.type(within(dialog).getByLabelText(/Type DELETE MY ACCOUNT/), "DELETE MY ACCOUNT");
    await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));
    expect(await screen.findByText(/Your account will be deleted on .* Sign in before then to cancel\./)).toBeInTheDocument();
    expect(JSON.parse(server.calls("POST /api/v1/account/deletion")[0].config.data)).toEqual({
      password: "synthetic-password-123",
      confirmation: "DELETE MY ACCOUNT",
    });
    expect(logout).toHaveBeenCalledOnce();
  });

  it("shows the server's refusal (wrong password) and stays signed in", async () => {
    const logout = vi.fn(async () => {});
    mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": { status: 200, data: none },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "POST /api/v1/account/deletion": { status: 400, data: { detail: "Your password is not correct." } },
    });
    renderPage(<SettingsPage />, { auth: { logout } });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Delete my account" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText("Current password"), "wrong-password-0000");
    await user.type(within(dialog).getByLabelText(/Type DELETE MY ACCOUNT/), "DELETE MY ACCOUNT");
    await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));
    expect(await within(dialog).findByText("Your password is not correct.")).toBeInTheDocument();
    expect(logout).not.toHaveBeenCalled();
  });

  it("a scheduled deletion can be cancelled", async () => {
    let state: Record<string, unknown> = scheduled;
    mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": () => ({ status: 200, data: state }),
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "DELETE /api/v1/account/deletion": () => {
        state = none;
        return { status: 200, data: none };
      },
    });
    renderPage(<SettingsPage />);
    expect(await screen.findByText("Deletion scheduled")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Keep my account" }));
    expect(await screen.findByText("Your account will not be deleted.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Delete my account" })).toBeInTheDocument();
  });

  it.each([
    ["platform_admin", /Platform administrator accounts cannot be deleted here/],
    ["sole_company_admin", /Invite another administrator before deleting your account/],
  ])("explains why %s cannot request deletion", async (reason, text) => {
    mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": { status: 200, data: { ...none, can_request: false, blocked_reason: reason } },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
    });
    renderPage(<SettingsPage />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete my account" })).not.toBeInTheDocument();
  });
});
