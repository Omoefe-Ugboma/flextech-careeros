import { describe, expect, it } from "vitest";

import {
  ACTION_COPY,
  AUDIT_ACTIONS,
  auditActionLabel,
  auditActor,
  auditDetails,
  canChangeUserStatus,
  organizationActions,
  reasonProblem,
  userStatus,
  type AdminUser,
  type AuditEvent,
} from "./adminApi";

describe("organizationActions", () => {
  it("matches what the server allows in each status", () => {
    expect(organizationActions("pending")).toEqual(["approve", "reject"]);
    expect(organizationActions("approved")).toEqual(["suspend"]);
    expect(organizationActions("suspended")).toEqual(["reactivate"]);
    expect(organizationActions("rejected")).toEqual([]);
  });

  it("suspension is the only action that needs a reason", () => {
    expect(Object.entries(ACTION_COPY).filter(([, c]) => c.reasonRequired).map(([a]) => a)).toEqual(["suspend"]);
  });
});

describe("reasonProblem", () => {
  it("requires a reason when asked", () => expect(reasonProblem("   ", true)).toMatch(/Give a reason/));
  it("allows an empty optional reason", () => expect(reasonProblem("", false)).toBeNull());
  it("counts characters after collapsing spaces, like the server", () => {
    expect(reasonProblem("a   b ", true)).toMatch(/at least 5/); // "a b"
    expect(reasonProblem("a   b  c", true)).toBeNull(); // "a b c": exactly 5
    expect(reasonProblem("  Fraud  ", true)).toBeNull();
  });
  it("refuses an over-long reason", () => expect(reasonProblem("x".repeat(501), true)).toMatch(/under 500/));
});

const user = (overrides: Partial<AdminUser>): AdminUser => ({
  id: 5, email: "u@example.com", full_name: null, is_active: true, is_verified: true, created_at: "",
  platform_roles: [], memberships: [], legal_hold: false, ...overrides,
});

describe("users", () => {
  it("status label", () => {
    expect(userStatus(user({})).label).toBe("Active");
    expect(userStatus(user({ is_verified: false })).label).toBe("Email not verified");
    expect(userStatus(user({ is_active: false, is_verified: false })).label).toBe("Suspended");
  });

  it("never offers to change your own account or a platform admin's", () => {
    expect(canChangeUserStatus(user({}), 1)).toBe(true);
    expect(canChangeUserStatus(user({}), 5)).toBe(false);
    expect(canChangeUserStatus(user({ platform_roles: ["platform_admin"] }), 1)).toBe(false);
  });
});

const event = (overrides: Partial<AuditEvent>): AuditEvent => ({
  id: 1, created_at: "", action: "user.suspended", actor_user_id: null, actor_email: null, organization_id: null,
  organization_name: null, subject_user_id: null, subject_email: null, invitation_id: null, details: null, ...overrides,
});

describe("audit presentation", () => {
  it("labels every action the backend records", () => {
    const backend = [
      "invitation.created", "invitation.superseded", "invitation.revoked", "invitation.accepted",
      "membership.activated", "membership.revoked", "user.registered_by_invitation",
      "organization.approved", "organization.rejected", "organization.suspended", "organization.reactivated",
      "user.suspended", "user.reactivated", "platform_admin.granted", "platform_admin.revoked",
      "user.data_exported", "organization.profile_updated", "organization.profile_change_requested",
      "organization.profile_change_withdrawn", "organization.profile_change_reviewed",
      "user.deletion_requested", "user.deletion_cancelled", "user.deletion_completed",
      "registration_invitation.created", "registration_invitation.revoked", "registration_invitation.accepted",
      "user.privacy_notice_accepted", "user.second_factor_enabled", "user.second_factor_disabled",
      "user.second_factor_reset", "user.second_factor_recovery_used",
      "user.sessions_revoked", "cv.upload_acknowledged", "user.legal_hold_placed", "user.legal_hold_released", "job.created", "job.updated", "job.published", "job.archived",
      "application.sent", "application.sent_withdrawn", "application.stage_changed",
    ];
    expect(Object.keys(AUDIT_ACTIONS).sort()).toEqual([...backend].sort());
    expect(auditActionLabel("something.new")).toBe("something.new");
  });

  it("names the actor, or the provisioning operator", () => {
    expect(auditActor(event({ actor_email: "ops@example.com", actor_user_id: 1 }))).toBe("ops@example.com");
    expect(auditActor(event({ details: { operator: "Jane Doe" } }))).toBe("Jane Doe (provisioning script)");
    expect(auditActor(event({ actor_user_id: 9 }))).toBe("User 9");
    expect(auditActor(event({}))).toBe("System");
  });

  it("shows details in a stable order without empty values or the operator", () => {
    const details = auditDetails(event({ details: { sessions_ended: 2, reason: "Fraud", operator: "J", note: null } }));
    expect(details).toEqual([["reason", "Fraud"], ["sessions ended", "2"]]);
  });
});
