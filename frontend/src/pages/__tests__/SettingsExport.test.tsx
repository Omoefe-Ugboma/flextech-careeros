// @vitest-environment jsdom
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SettingsPage from "../SettingsPage";
import { mockApi, renderPage } from "../../test/render";

const prefs = { status: 200, data: { application_updates: true, interview_reminders: true, job_matches: true } };
const deletion = {
  status: 200,
  data: { status: "none", requested_at: null, scheduled_for: null, grace_days: 30, can_request: true, blocked_reason: null },
};

describe("Settings: download my data", () => {
  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => "blob:synthetic");
    URL.revokeObjectURL = vi.fn();
  });
  afterEach(() => vi.restoreAllMocks());

  it("downloads the ZIP and confirms with its filename", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const server = mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": deletion,
      "GET /api/v1/account/ai-usage": { status: 200, data: { window_hours: 24, items: [] } },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "GET /api/v1/account/export": {
        status: 200,
        data: new Blob(["zip"]),
        headers: { "content-disposition": 'attachment; filename="careeros-data-20261221.zip"' },
      },
    });
    renderPage(<SettingsPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Download my data" }));
    expect(await screen.findByText("Your data was downloaded as careeros-data-20261221.zip.")).toBeInTheDocument();
    expect(click).toHaveBeenCalledOnce();
    expect(server.calls("GET /api/v1/account/export")[0].config.responseType).toBe("blob");
  });

  it("explains the hourly limit", async () => {
    mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": deletion,
      "GET /api/v1/account/ai-usage": { status: 200, data: { window_hours: 24, items: [] } },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "GET /api/v1/account/export": { status: 429, data: { detail: "limit" } },
    });
    renderPage(<SettingsPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Download my data" }));
    expect(await screen.findByText(/several times in the last hour/)).toBeInTheDocument();
  });

  it("reports other failures without a download", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    mockApi({
      "GET /api/v1/me/preferences/notifications": prefs,
      "GET /api/v1/account/deletion": deletion,
      "GET /api/v1/account/ai-usage": { status: 200, data: { window_hours: 24, items: [] } },
      "GET /api/v1/auth/sessions": { status: 200, data: [] },
      "GET /api/v1/account/export": { status: 500, data: { detail: "boom" } },
    });
    renderPage(<SettingsPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Download my data" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(click).not.toHaveBeenCalled();
  });
});
