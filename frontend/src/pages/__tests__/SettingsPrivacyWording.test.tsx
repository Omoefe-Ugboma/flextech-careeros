// @vitest-environment jsdom
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AI_PRIVACY_NOTE } from "../../lib/aiPrivacy";
import AssistantPage from "../AssistantPage";
import CVPage from "../CVPage";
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
  expect(screen.getByText(/names, locations and other identifying information may still be processed by OpenAI/)).toBeInTheDocument();
});

it("says at the upload that the whole CV goes to the AI provider", async () => {
  mockApi({
    "GET /api/v1/candidates/me": { status: 200, data: { id: 1, full_name: "Synthetic Person", email: "s@example.com" } },
    "GET /api/v1/candidates/me/cvs": { status: 200, data: [] },
  });
  renderPage(<CVPage />);
  expect(await screen.findByText(/full text, including names and contact details, is sent to our AI provider \(OpenAI\)/)).toBeInTheDocument();
});

it("says on Ask my CV what is masked and what is not", async () => {
  mockApi({});
  renderPage(<AssistantPage />);
  expect(await screen.findByText(AI_PRIVACY_NOTE)).toBeInTheDocument();
});

describe("every page", () => {
  const sources = import.meta.glob("../../**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
  const pages = Object.entries(sources).filter(([path]) => !/test/.test(path));

  it("never promises that personal details are not sent, or anonymity", () => {
    expect(pages.length).toBeGreaterThan(50);
    const promise = /anonym|(name|email|phone|location|contact details|personal (data|information|details))[^.<>]*\b(is|are) (never|not) (sent|shared|processed)|AI requests exclude/i;
    expect(pages.filter(([, text]) => promise.test(text)).map(([path]) => path)).toEqual([]);
  });

  it("uses the shared statement wherever a CV feature calls the AI", () => {
    const using = pages.filter(([, text]) => text.includes("{AI_PRIVACY_NOTE}")).map(([path]) => path.split("/").pop());
    expect(using.sort()).toEqual(["AssistantPage.tsx", "InterviewsPage.tsx", "JobDetailPage.tsx"]);
  });
});
