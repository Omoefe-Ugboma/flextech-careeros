import { describe, expect, it } from "vitest";

import type { Workspace, WorkspaceOrganization } from "./employerJobs";
import { canManageTeam, homeView, inactiveReason, roleLabels, summariseRoles } from "./roles";

function org(overrides: Partial<WorkspaceOrganization>): WorkspaceOrganization {
  return {
    id: 1, name: "Acme", role: "company_admin", membership_status: "active",
    is_active: true, is_verified: true, can_manage_jobs: true, ...overrides,
  };
}

const ws = (roles: string[], organizations: WorkspaceOrganization[] = []): Workspace => ({ roles, organizations });

describe("summariseRoles and homeView", () => {
  it("candidate", () => {
    const s = summariseRoles(ws(["job_seeker"]));
    expect(homeView(s)).toBe("candidate");
    expect(roleLabels(s)).toEqual(["Candidate"]);
    expect(canManageTeam(s)).toBe(false);
  });

  it("platform admin lands on the admin console", () => {
    const s = summariseRoles(ws(["platform_admin"]));
    expect(homeView(s)).toBe("platform-admin");
    expect(roleLabels(s)).toEqual(["Platform admin"]);
  });

  it("a candidate who is also a platform admin keeps the candidate dashboard", () => {
    const s = summariseRoles(ws(["job_seeker", "platform_admin"]));
    expect(homeView(s)).toBe("candidate");
    expect(roleLabels(s)).toEqual(["Platform admin", "Candidate"]);
  });

  it("company admin of an approved organisation manages the team", () => {
    const s = summariseRoles(ws([], [org({})]));
    expect(homeView(s)).toBe("employer");
    expect(canManageTeam(s)).toBe(true);
    expect(roleLabels(s)).toEqual(["Company admin"]);
  });

  it("recruiter cannot manage the team", () => {
    const s = summariseRoles(ws([], [org({ role: "recruiter" })]));
    expect(homeView(s)).toBe("employer");
    expect(canManageTeam(s)).toBe(false);
    expect(roleLabels(s)).toEqual(["Recruiter"]);
  });

  it("organisation awaiting review", () => {
    const s = summariseRoles(ws([], [org({ is_verified: false, membership_status: "pending", can_manage_jobs: false })]));
    expect(homeView(s)).toBe("awaiting-approval");
    expect(s.awaitingApproval).toHaveLength(1);
    expect(s.inactiveMemberships).toHaveLength(0);
    expect(canManageTeam(s)).toBe(false);
    expect(roleLabels(s)).toEqual(["Awaiting approval"]);
  });

  it.each([
    [{ is_active: false }, "suspended by the platform team"],
    [{ is_active: false, is_verified: false, membership_status: "rejected" }, "was not approved"],
    [{ membership_status: "revoked", role: "recruiter" }, "removed by its administrator"],
    [{ membership_status: "suspended" }, "is suspended"],
  ])("memberships that give no access: %o", (overrides, reason) => {
    const s = summariseRoles(ws([], [org(overrides)]));
    expect(homeView(s)).toBe("no-access");
    expect(canManageTeam(s)).toBe(false);
    expect(s.inactiveMemberships).toHaveLength(1);
    expect(inactiveReason(s.inactiveMemberships[0])).toContain(reason);
  });

  it("an unverified organisation never counts as usable, whatever the membership says", () => {
    const s = summariseRoles(ws([], [org({ is_verified: false })]));
    expect(canManageTeam(s)).toBe(false);
  });
});
