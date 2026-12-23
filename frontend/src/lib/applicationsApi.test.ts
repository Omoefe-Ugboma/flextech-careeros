import { describe, expect, it } from "vitest";

import { messageFor, outcomeIsUnknown, type ApiError } from "./applicationsApi";

function http(status: number, code: string | null = null, detail: string | null = null): ApiError {
  return { kind: "http", status, code, detail, requestId: "req-1" };
}

describe("outcomeIsUnknown", () => {
  it("treats client errors as definite refusals", () => {
    expect(outcomeIsUnknown(http(409, "content_version_conflict"))).toBe(false);
    expect(outcomeIsUnknown(http(429, "ai_daily_limit_reached"))).toBe(false);
  });

  it("treats the server's refusals before starting as definite", () => {
    expect(outcomeIsUnknown(http(503, "ai_not_configured"))).toBe(false);
    expect(outcomeIsUnknown(http(503, "ai_busy"))).toBe(false);
    expect(outcomeIsUnknown(http(503, "ai_budget_reached"))).toBe(false);
  });

  it("keeps every other server error, timeouts and network failures unknown", () => {
    expect(outcomeIsUnknown(http(503, "service_unavailable"))).toBe(true);
    expect(outcomeIsUnknown(http(503))).toBe(true);
    expect(outcomeIsUnknown(http(502, "ai_busy"))).toBe(true);
    expect(outcomeIsUnknown(http(500, "internal_error"))).toBe(true);
    expect(outcomeIsUnknown(http(408))).toBe(true);
    expect(outcomeIsUnknown({ kind: "timeout" })).toBe(true);
    expect(outcomeIsUnknown({ kind: "network" })).toBe(true);
  });
});

describe("messageFor", () => {
  it("explains that AI is unavailable and nothing was started", () => {
    expect(messageFor(http(503, "ai_not_configured"), "x")).toMatch(/not available.*Nothing was started/);
    expect(messageFor(http(503, "ai_busy"), "x")).toMatch(/busy/);
    expect(messageFor(http(503, "ai_budget_reached"), "x")).toMatch(/limit.*Nothing was started/);
  });

  it("shows the server's message for the daily AI limit", () => {
    const detail = "You have reached the limit of 30 AI application drafts in 24 hours. You can try again in about 3 h 5 min.";
    expect(messageFor(http(429, "ai_daily_limit_reached", detail), "x")).toBe(detail);
  });

  it("never shows server detail for unexpected server errors", () => {
    expect(messageFor(http(500, "internal_error", "Traceback ..."), "x")).toBe(
      "Something went wrong on our side. Please try again.",
    );
  });
});
