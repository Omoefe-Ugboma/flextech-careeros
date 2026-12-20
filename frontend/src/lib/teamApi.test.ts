import { describe, expect, it } from "vitest";

import { canRemoveMember, emailProblem, invitationSentMessage, type InvitationCreated, type Member } from "./teamApi";

const member = (overrides: Partial<Member>): Member => ({
  user_id: 2, email: "r@example.com", full_name: null, role: "recruiter", status: "active", joined_at: "2026-01-01", ...overrides,
});

describe("canRemoveMember", () => {
  it("allows an active recruiter", () => expect(canRemoveMember(member({}), 1)).toBe(true));
  it("never an administrator", () => expect(canRemoveMember(member({ role: "company_admin" }), 1)).toBe(false));
  it("never yourself", () => expect(canRemoveMember(member({}), 2)).toBe(false));
  it("not someone already removed", () => expect(canRemoveMember(member({ status: "revoked" }), 1)).toBe(false));
});

describe("emailProblem", () => {
  it.each(["", "   ", "no-at-sign", "a@b", "two words@example.com"])("refuses %j", (value) => {
    expect(emailProblem(value)).not.toBeNull();
  });
  it("accepts an address with surrounding spaces", () => expect(emailProblem("  rec@example.com ")).toBeNull());
});

describe("invitationSentMessage", () => {
  const created = (sent: boolean): InvitationCreated => ({
    id: 1, email: "rec@example.com", role: "recruiter", status: "pending", created_at: "", expires_at: "",
    accepted_at: null, revoked_at: null, invitation_email_sent: sent,
  });
  it("confirms the email", () => expect(invitationSentMessage(created(true)).tone).toBe("success"));
  it("says how to resend when the email failed", () => {
    const message = invitationSentMessage(created(false));
    expect(message.tone).toBe("error");
    expect(message.text).toContain("Invite the same address again");
  });
});
