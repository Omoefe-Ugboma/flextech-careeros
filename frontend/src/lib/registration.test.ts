import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { describe, expect, it } from "vitest";

import { cleanName, nameProblem, passwordProblem, phoneProblem, registrationErrorMessage } from "./registration";

function httpError(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  const response = { status, data, statusText: "", headers: {}, config } as AxiosResponse;
  return new AxiosError("failed", "ERR_BAD_RESPONSE", config, null, response);
}

describe("names", () => {
  it("collapses spaces as the API stores them", () => {
    expect(cleanName("  Ada   King \t Lovelace ")).toBe("Ada King Lovelace");
  });

  it.each(["Ada Lovelace", "Zoë Ó Briain", "José-María", "李小龍", "O'Neil"])("accepts %s", (name) => {
    expect(nameProblem(name)).toBeNull();
  });

  it.each(["", "   ", "12345", "--", "Ada\u200bLovelace", "Ada\u0000Lovelace", "A".repeat(121)])("refuses %j", (name) => {
    expect(nameProblem(name)).not.toBeNull();
  });

  it("says whose name is missing", () => {
    expect(nameProblem("", "the administrator's")).toBe("Enter the administrator's name.");
  });
});

describe("telephone numbers", () => {
  it.each(["+44 20 7946 0000", "+44 (0)20 7946-0000", "020 7946 0000", "123456"])("accepts %s", (phone) => {
    expect(phoneProblem(phone)).toBeNull();
  });

  it.each(["", "12345", "call me", "+44 20 7946 0000 ext 5", "+" + "1".repeat(21)])("refuses %j", (phone) => {
    expect(phoneProblem(phone)).not.toBeNull();
  });
});

describe("passwords", () => {
  it("must match and be 12 to 128 characters", () => {
    expect(passwordProblem("Blue-kettle-orbit-71", "Blue-kettle-orbit-71")).toBeNull();
    expect(passwordProblem("Blue-kettle-orbit-71", "Blue-kettle-orbit-72")).toBe("Your passwords do not match.");
    expect(passwordProblem("short", "short")).toMatch(/between 12 and 128/);
    expect(passwordProblem("x".repeat(129), "x".repeat(129))).toMatch(/between 12 and 128/);
  });
});

describe("registrationErrorMessage", () => {
  it("shows the rate-limit answer (429) from the API", () => {
    const detail = "Too many registration attempts. Please try again later.";
    expect(registrationErrorMessage(httpError(429, { detail }), "fallback")).toBe(detail);
  });

  it("shows the API's reason for a refused password", () => {
    const detail = "This password is too common or too easy to guess. Choose a longer phrase of several unrelated words.";
    expect(registrationErrorMessage(httpError(400, { detail }), "fallback")).toBe(detail);
  });

  it("names the first field the API refused, without the Value error prefix", () => {
    const detail = [{ loc: ["body", "contact_phone"], msg: "Value error, Enter a telephone number.", type: "value_error" }];
    expect(registrationErrorMessage(httpError(422, { detail }), "fallback")).toBe("Telephone: Enter a telephone number.");
  });

  it("falls back for unknown fields and other failures", () => {
    const unknown = [{ loc: ["body", "role"], msg: "Extra inputs are not permitted", type: "extra_forbidden" }];
    expect(registrationErrorMessage(httpError(422, { detail: unknown }), "fallback")).toBe("fallback");
    expect(registrationErrorMessage(httpError(500, {}), "fallback")).not.toBe("");
  });
});
