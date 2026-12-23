import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { describe, expect, it } from "vitest";

import { SignInUnavailableError } from "./session";
import { SIGN_IN_BUSY, SIGN_IN_FAILED, SIGN_IN_THROTTLED, signInError } from "./signInError";

function httpError(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  const response = { status, data, statusText: "", headers: {}, config } as AxiosResponse;
  return new AxiosError("failed", "ERR_BAD_RESPONSE", config, null, response);
}

describe("signInError", () => {
  it("never says which of email or password was wrong", () => {
    expect(signInError(httpError(401, { detail: "Invalid email or password." }))).toEqual({
      message: SIGN_IN_FAILED,
      needsVerification: false,
    });
  });

  it("shows the reason for a 403 and offers to resend verification", () => {
    const detail = "Please verify your email address before logging in.";
    expect(signInError(httpError(403, { detail }))).toEqual({ message: detail, needsVerification: true });
    expect(signInError(httpError(403, { detail: "This account is inactive." }))).toEqual({
      message: "This account is inactive.",
      needsVerification: false,
    });
  });

  it("shows the wait message for too many attempts", () => {
    const detail = "Too many sign-in attempts. Please wait a few minutes and try again.";
    expect(signInError(httpError(429, { detail }))).toEqual({ message: detail, needsVerification: false });
    expect(signInError(httpError(429, {})).message).toBe(SIGN_IN_THROTTLED);
  });

  it("does not blame the password when the connection could not be verified", () => {
    const detail = "Your connection could not be verified. Please try again.";
    expect(signInError(httpError(400, { detail }))).toEqual({ message: detail, needsVerification: false });
  });

  it("does not blame the password when the server was too busy to check it", () => {
    const detail = "CareerOS is busy right now. Please try again in a moment.";
    expect(signInError(httpError(503, { detail }))).toEqual({ message: detail, needsVerification: false });
    expect(signInError(httpError(503, {})).message).toBe(SIGN_IN_BUSY);
  });

  it("shows the browser message when sign-in is unavailable", () => {
    const err = new SignInUnavailableError();
    expect(signInError(err).message).toBe(err.message);
  });

  it("falls back to the generic message for anything else", () => {
    expect(signInError(httpError(500, { detail: "boom" })).message).toBe(SIGN_IN_FAILED);
    expect(signInError(new Error("network")).message).toBe(SIGN_IN_FAILED);
  });
});
