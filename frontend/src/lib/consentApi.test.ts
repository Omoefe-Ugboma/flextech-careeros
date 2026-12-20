import { AxiosError, AxiosHeaders } from "axios";
import { describe, expect, it } from "vitest";

import { availableDecisions, consentErrorMessage, cvSummary } from "./consentApi";

function httpError(status: number, detail?: string) {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError("failed", "ERR", config, null, { status, statusText: "", headers: {}, config, data: detail ? { detail } : {} });
}

describe("availableDecisions", () => {
  it("a pending request can be granted or declined", () => expect(availableDecisions("pending")).toEqual(["granted", "rejected"]));
  it("granted access can only be stopped", () => expect(availableDecisions("granted")).toEqual(["revoked"]));
  it.each(["rejected", "revoked"] as const)("%s requests need nothing more", (s) => expect(availableDecisions(s)).toEqual([]));
});

describe("cvSummary", () => {
  it("keeps only well-formed fields", () => {
    const summary = cvSummary({
      skills: ["SQL", "", 4, "Python"],
      work_experience: [{ job_title: "Analyst", company: "Acme", start_date: "2021", end_date: "2024" }, { responsibilities: [] }, "junk"],
      education: [{ qualification: "BSc", field_of_study: "Statistics", institution: "Example University" }],
      unexpected: "<script>",
    });
    expect(summary.skills).toEqual(["SQL", "Python"]);
    expect(summary.experience).toEqual([{ title: "Analyst", company: "Acme", dates: "2021 – 2024" }]);
    expect(summary.education).toEqual([{ qualification: "BSc", field: "Statistics", institution: "Example University" }]);
  });
  it("survives missing or wrong-typed data", () => {
    expect(cvSummary({ skills: "SQL", work_experience: null })).toEqual({ skills: [], experience: [], education: [] });
  });
});

describe("consentErrorMessage", () => {
  it("shows the daily-limit message", () => {
    expect(consentErrorMessage(httpError(429, "Your organisation has reached today's limit."), "x")).toContain("today's limit");
  });
  it("shows a conflict's reason", () => {
    expect(consentErrorMessage(httpError(409, "Only pending requests can be granted or rejected."), "x")).toContain("Only pending");
  });
  it("uses the shared message for server errors", () =>
    expect(consentErrorMessage(httpError(500), "Try again.")).toBe("Something went wrong on our side. Please try again."));
  it("falls back when there is no detail", () => expect(consentErrorMessage(httpError(409), "Try again.")).toBe("Try again."));
});
