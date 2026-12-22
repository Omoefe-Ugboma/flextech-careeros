// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import SettingsPage from "../SettingsPage";
import { mockApi, renderPage } from "../../test/render";

const URL = "GET /api/v1/account/ai-usage";

describe("Settings: AI usage", () => {
  it("shows use, limits, the next time and operations that are off", async () => {
    mockApi({
      [URL]: {
        status: 200,
        data: {
          window_hours: 24,
          items: [
            { operation: "cv_extraction", label: "CV uploads", used: 3, limit: 20, next_available_at: null },
            { operation: "interview_preparation", label: "interview preparations", used: 10, limit: 10, next_available_at: "2026-12-23T09:30:00Z" },
            { operation: "document_question", label: "questions about your documents", used: 0, limit: 0, next_available_at: null },
          ],
        },
      },
    });
    renderPage(<SettingsPage />);
    const items = within(await screen.findByRole("list", { name: "AI usage" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("CV uploads3 of 20 used");
    expect(items[0]).not.toHaveTextContent("next available");
    expect(items[1]).toHaveTextContent(/Interview preparations10 of 10 used, next available 23 Dec 2026/);
    expect(items[2]).toHaveTextContent("Turned off");
  });

  it("says so when usage cannot be loaded", async () => {
    mockApi({ [URL]: { status: 500, data: { detail: "Something went wrong." } } });
    renderPage(<SettingsPage />);
    expect(await screen.findByText(/could not load your ai usage|went wrong|server/i)).toBeInTheDocument();
  });
});
