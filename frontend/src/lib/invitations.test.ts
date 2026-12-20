import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { describe, expect, it } from "vitest";

import { invitationErrorMessage, invitationView, signInToAcceptPath, type InvitationSummary } from "./invitations";
import { safeNext } from "./redirect";

function httpError(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  const response = { status, data, statusText: "", headers: {}, config } as AxiosResponse;
  return new AxiosError("failed", "ERR_BAD_RESPONSE", config, null, response);
}

const summary = (accountExists: boolean): InvitationSummary => ({
  organization_name: "Acme",
  email: "recruit@example.com",
  role: "recruiter",
  expires_at: "2027-01-01T12:00:00Z",
  account_exists: accountExists,
});

describe("invitationView", () => {
  it("offers a new account when the address has none", () => {
    expect(invitationView(summary(false), null)).toBe("create-account");
  });

  it("asks an existing account to sign in", () => {
    expect(invitationView(summary(true), undefined)).toBe("sign-in");
  });

  it("lets the invited address accept, whatever its case", () => {
    expect(invitationView(summary(true), "Recruit@Example.com")).toBe("accept");
  });

  it("refuses another signed-in account", () => {
    expect(invitationView(summary(true), "someone@example.com")).toBe("wrong-account");
    expect(invitationView(summary(false), "someone@example.com")).toBe("wrong-account");
  });
});

describe("signInToAcceptPath", () => {
  it("returns to the invitation after signing in, and passes the redirect check", () => {
    // Tokens use the URL-safe alphabet (secrets.token_urlsafe): A-Z a-z 0-9 - _
    const token = "aB3-dE6_gH9-jK2_mN5-pQ8_sT1-vW4_yZ7-0123456789";
    const path = signInToAcceptPath(token);
    const next = new URLSearchParams(path.split("?")[1]).get("next");
    const back = safeNext(next, "http://localhost");
    expect(back).toBe(`/invitations/accept?token=${token}`);
    expect(new URLSearchParams(back.split("?")[1]).get("token")).toBe(token);
  });
});

describe("invitationErrorMessage", () => {
  it.each([403, 404, 409, 410])("shows the API's reason for %i", (status) => {
    expect(invitationErrorMessage(httpError(status, { detail: "Reason." }), "fallback")).toBe("Reason.");
  });

  it("names the refused field for a 422", () => {
    const detail = [{ loc: ["body", "full_name"], msg: "Value error, Enter your name.", type: "value_error" }];
    expect(invitationErrorMessage(httpError(422, { detail }), "fallback")).toBe("Name: Enter your name.");
  });

  it("shows the password policy reason for a 400", () => {
    expect(invitationErrorMessage(httpError(400, { detail: "Too common." }), "fallback")).toBe("Too common.");
  });
});
