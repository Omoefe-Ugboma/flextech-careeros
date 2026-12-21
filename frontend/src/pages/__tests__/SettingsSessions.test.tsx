// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import SettingsPage from "../SettingsPage";
import { mockApi, renderPage } from "../../test/render";

const prefs = { status: 200, data: { application_updates: true, interview_reminders: true, job_matches: true } };
const deletion = { status: 200, data: { status: "none", requested_at: null, scheduled_for: null, grace_days: 30, can_request: true, blocked_reason: null } };

const laptop = { id: 3, device_label: "Firefox on Linux", created_at: "2026-12-21T09:00:00Z", last_used_at: "2026-12-21T10:00:00Z", expires_at: "2027-01-20T09:00:00Z", current: true };
const phone = { id: 2, device_label: "Safari on iOS", created_at: "2026-12-20T09:00:00Z", last_used_at: null, expires_at: "2027-01-19T09:00:00Z", current: false };
const tablet = { id: 1, device_label: "Chrome on Android", created_at: "2026-12-19T09:00:00Z", last_used_at: null, expires_at: "2027-01-18T09:00:00Z", current: false };

function routes(extra: Record<string, unknown> = {}, sessions: unknown[] = [laptop, phone, tablet]) {
  let list = sessions;
  return mockApi({
    "GET /api/v1/me/preferences/notifications": prefs,
    "GET /api/v1/account/deletion": deletion,
    "GET /api/v1/auth/sessions": () => ({ status: 200, data: list }),
    "DELETE /api/v1/auth/sessions/:id": (call: { url: string }) => {
      const id = Number(call.url.split("/").pop());
      list = list.filter((s) => (s as { id: number }).id !== id);
      return { status: 204, data: "" };
    },
    "POST /api/v1/auth/sessions/revoke-others": () => {
      const before = list.length;
      list = list.filter((s) => (s as { current: boolean }).current);
      return { status: 200, data: { revoked: before - list.length } };
    },
    ...extra,
  } as never);
}

describe("Settings: signed-in devices", () => {
  it("lists devices, marks this one and offers no sign-out for it", async () => {
    routes();
    renderPage(<SettingsPage />);
    const list = await screen.findByRole("list", { name: "Signed-in devices" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(within(items[0]).getByText("This device")).toBeInTheDocument();
    expect(within(items[0]).queryByRole("button")).toBeNull();
    expect(within(items[1]).getByRole("button", { name: "Sign out Safari on iOS" })).toBeInTheDocument();
  });

  it("signs out one other device", async () => {
    const server = routes();
    renderPage(<SettingsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sign out Safari on iOS" }));
    expect(await screen.findByText("Safari on iOS was signed out.")).toBeInTheDocument();
    expect(server.calls("DELETE /api/v1/auth/sessions/:id").map((c) => c.url)).toEqual(["/api/v1/auth/sessions/2"]);
    expect(screen.queryByRole("button", { name: "Sign out Safari on iOS" })).toBeNull();
  });

  it("signs out all other devices and keeps this one", async () => {
    const server = routes();
    renderPage(<SettingsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sign out all other devices" }));
    expect(await screen.findByText("2 other devices were signed out.")).toBeInTheDocument();
    expect(server.calls("POST /api/v1/auth/sessions/revoke-others")).toHaveLength(1);
    expect(within(screen.getByRole("list", { name: "Signed-in devices" })).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Sign out all other devices" })).toBeNull();
  });

  it("offers no bulk sign-out when this is the only device", async () => {
    routes({}, [laptop]);
    renderPage(<SettingsPage />);
    await screen.findByRole("list", { name: "Signed-in devices" });
    expect(screen.queryByRole("button", { name: "Sign out all other devices" })).toBeNull();
  });

  it("shows a failure and keeps the list", async () => {
    routes({ "DELETE /api/v1/auth/sessions/:id": { status: 500, data: { detail: "Something went wrong." } } });
    renderPage(<SettingsPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sign out Safari on iOS" }));
    expect(await screen.findByText(/Something went wrong|could not be signed out/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out Safari on iOS" })).toBeInTheDocument();
  });
});
