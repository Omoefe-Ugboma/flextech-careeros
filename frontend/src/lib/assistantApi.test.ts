import { AxiosError, AxiosHeaders } from "axios";
import { describe, expect, it } from "vitest";

import { assistantErrorMessage, closeness, MAX_QUESTION_CHARS, orderRequirements, questionProblem, type RequirementEvidence } from "./assistantApi";

function httpError(status: number, detail?: string) {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError("failed", "ERR", config, null, { status, statusText: "", headers: {}, config, data: detail ? { detail } : {} });
}

const req = (requirement: string, kind: RequirementEvidence["kind"]): RequirementEvidence => ({ requirement, kind, supported: false, evidence: [] });

describe("questionProblem", () => {
  it("refuses blank or very short questions", () => {
    expect(questionProblem("  ")).toMatch(/at least 3/);
    expect(questionProblem("ok")).toMatch(/at least 3/);
  });
  it("refuses questions over the limit", () => expect(questionProblem("x".repeat(MAX_QUESTION_CHARS + 1))).toMatch(/under/));
  it("accepts a normal question", () => expect(questionProblem("Have I used Python?")).toBe(""));
});

describe("closeness", () => {
  it("describes similarity in words, never as proof", () => {
    expect(closeness(0.9).label).toBe("Close match");
    expect(closeness(0.6).label).toBe("Related");
    expect(closeness(0.46).label).toBe("Loosely related");
  });
});

describe("orderRequirements", () => {
  it("puts required skills first and preferred last without changing the input", () => {
    const input = [req("React", "preferred_skill"), req("BSc", "qualification"), req("Python", "required_skill")];
    expect(orderRequirements(input).map((r) => r.requirement)).toEqual(["Python", "BSc", "React"]);
    expect(input[0].requirement).toBe("React");
  });
});

describe("assistantErrorMessage", () => {
  it("shows the server's reason when no approved CV exists", () => {
    expect(assistantErrorMessage(httpError(409, "Approve and activate a CV first."), "x")).toContain("Approve and activate");
  });
  it("shows the daily-limit message", () => {
    expect(assistantErrorMessage(httpError(429, "You have reached today's limit."), "x")).toContain("today's limit");
  });
  it("uses the given message when a request fails without a usable reason", () => {
    expect(assistantErrorMessage(new Error("boom"), "Could not answer.")).toBe("Could not answer.");
  });
});
