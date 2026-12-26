// @vitest-environment jsdom
import { screen } from "@testing-library/react";
import { expect, it } from "vitest";

import SettingsPage from "../SettingsPage";
import { mockApi, renderPage } from "../../test/render";

// cv/ai_extractor.py sends the whole CV text, so the page must say so.
it("says that reading a CV sends its contact details to the AI provider", async () => {
  mockApi({
    "GET /api/v1/me/preferences/notifications": { status: 200, data: { application_updates: true, interview_reminders: true, job_matches: true } },
    "GET /api/v1/account/deletion": {
      status: 200,
      data: { status: "none", requested_at: null, scheduled_for: null, grace_days: 30, can_request: true, blocked_reason: null },
    },
    "GET /api/v1/account/ai-usage": { status: 200, data: { window_hours: 24, items: [] } },
    "GET /api/v1/auth/sessions": { status: 200, data: [] },
  });
  renderPage(<SettingsPage />);
  expect(await screen.findByText(/sends its full text, contact details included, to our AI provider/)).toBeInTheDocument();
  expect(screen.queryByText(/AI requests exclude/)).not.toBeInTheDocument();
});
