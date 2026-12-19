import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { describe, expect, it } from "vitest";

import { errorMessage, isNotFound } from "./careerApi";

function httpError(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  const response = { status, data, statusText: "", headers: {}, config } as AxiosResponse;
  return new AxiosError("failed", "ERR_BAD_RESPONSE", config, null, response);
}

describe("errorMessage", () => {
  it("shows the server's detail for a 404", () => {
    expect(errorMessage(httpError(404, { detail: "Candidate profile not found." }), "fallback")).toBe("Candidate profile not found.");
  });

  it("shows the safe AI messages for 502 and 503", () => {
    expect(errorMessage(httpError(503, { detail: "AI is not configured on this server." }), "fallback")).toBe("AI is not configured on this server.");
    expect(errorMessage(httpError(502, { detail: "The AI response was rejected." }), "fallback")).toBe("The AI response was rejected.");
  });

  it("hides other server errors", () => {
    expect(errorMessage(httpError(500, { detail: "Traceback …" }), "fallback")).toBe("Something went wrong on our side. Please try again.");
  });

  it("shows conflict and validation details, but not validation lists", () => {
    expect(errorMessage(httpError(409, { detail: "This CV is active." }), "fallback")).toBe("This CV is active.");
    expect(errorMessage(httpError(422, { detail: [{ msg: "bad" }] }), "fallback")).toBe("fallback");
  });

  it("explains a network failure", () => {
    expect(errorMessage(new AxiosError("Network Error", "ERR_NETWORK"), "fallback")).toMatch(/could not reach the server/);
  });

  it("detects 404s", () => {
    expect(isNotFound(httpError(404, {}))).toBe(true);
    expect(isNotFound(httpError(403, {}))).toBe(false);
    expect(isNotFound(new Error("x"))).toBe(false);
  });
});
