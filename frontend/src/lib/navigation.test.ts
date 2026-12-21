import { describe, expect, it } from "vitest";

import type { Workspace, WorkspaceOrganization } from "./employerJobs";
import { navigationFor } from "./navigation";

const org = (overrides: Partial<WorkspaceOrganization> = {}): WorkspaceOrganization => ({
  id: 1, name: "Acme", role: "company_admin", membership_status: "active",
  is_active: true, is_verified: true, can_manage_jobs: true, ...overrides,
});
const ws = (roles: string[], organizations: WorkspaceOrganization[] = []): Workspace => ({ roles, organizations });

function links(workspace: Workspace | null, failed = false): string[] {
  return navigationFor(workspace, failed).sections.flatMap((s) => s.items.map((i) => i.to));
}
function sections(workspace: Workspace | null, failed = false): string[] {
  return navigationFor(workspace, failed).sections.map((s) => s.label);
}

describe("navigationFor", () => {
  it("candidate: candidate areas only", () => {
    expect(sections(ws(["job_seeker"]))).toEqual(["Workspace", "Opportunities", "Insights"]);
    expect(links(ws(["job_seeker"]))).not.toContain("/employer/jobs");
    expect(links(ws(["job_seeker"]))).not.toContain("/admin");
    expect(links(ws(["job_seeker"]))).toContain("/assistant");
  });

  it("company admin: job postings and team", () => {
    expect(sections(ws([], [org()]))).toEqual(["Workspace", "Employer"]);
    expect(links(ws([], [org()]))).toEqual(["/dashboard", "/employer/jobs", "/employer/candidates", "/organisation/team", "/organisation/profile"]);
  });

  it("recruiter: job postings, no team", () => {
    expect(links(ws([], [org({ role: "recruiter" })]))).toEqual(["/dashboard", "/employer/jobs", "/employer/candidates", "/organisation/profile"]);
    expect(links(ws([], [org({ role: "recruiter" })]))).not.toContain("/assistant");
  });

  it("platform admin: the platform console only", () => {
    expect(sections(ws(["platform_admin"]))).toEqual(["Workspace", "Platform"]);
    expect(links(ws(["platform_admin"]))).toEqual(["/dashboard", "/admin", "/admin/organisations", "/admin/users", "/admin/audit"]);
  });

  it.each([
    ["awaiting review", org({ is_verified: false, membership_status: "pending" })],
    ["organisation suspended", org({ is_active: false })],
    ["access removed", org({ role: "recruiter", membership_status: "revoked" })],
  ])("%s: no employer links", (_, membership) => {
    expect(links(ws([], [membership]))).toEqual(["/dashboard"]);
  });

  it("candidate who is also a recruiter sees both", () => {
    expect(sections(ws(["job_seeker"], [org({ role: "recruiter" })]))).toEqual(["Workspace", "Opportunities", "Insights", "Employer"]);
  });

  it("while loading: the dashboard only", () => {
    expect(links(null)).toEqual(["/dashboard"]);
  });

  it("workspace unavailable: candidate and employer areas, never team or platform", () => {
    const shown = links(null, true);
    expect(shown).toContain("/jobs");
    expect(shown).toContain("/employer/jobs");
    expect(shown).not.toContain("/organisation/team");
    expect(shown.some((to) => to.startsWith("/admin"))).toBe(false);
  });
});
