// What a signed-in person can do, read from /api/v1/me/workspace.
//
// This only decides what the interface shows. Every page and action is
// still checked by the server, which is the only access control.

import type { Workspace, WorkspaceOrganization } from "./employerJobs";

export interface RoleSummary {
  isJobSeeker: boolean;
  isPlatformAdmin: boolean;
  // Active company-admin membership in an approved, active organisation.
  adminOrganizations: WorkspaceOrganization[];
  // Active recruiter membership in an approved, active organisation.
  recruiterOrganizations: WorkspaceOrganization[];
  // Organisations this person registered that are awaiting review.
  awaitingApproval: WorkspaceOrganization[];
  // Memberships that no longer give access: organisation suspended or
  // rejected, membership revoked or suspended.
  inactiveMemberships: WorkspaceOrganization[];
}

function usable(o: WorkspaceOrganization): boolean {
  return o.membership_status === "active" && o.is_active && o.is_verified;
}

export function summariseRoles(workspace: Workspace): RoleSummary {
  const orgs = workspace.organizations;
  const awaiting = orgs.filter((o) => o.role === "company_admin" && o.is_active && !o.is_verified && o.membership_status === "pending");
  return {
    isJobSeeker: workspace.roles.includes("job_seeker"),
    isPlatformAdmin: workspace.roles.includes("platform_admin"),
    adminOrganizations: orgs.filter((o) => o.role === "company_admin" && usable(o)),
    recruiterOrganizations: orgs.filter((o) => o.role === "recruiter" && usable(o)),
    awaitingApproval: awaiting,
    inactiveMemberships: orgs.filter((o) => !usable(o) && !awaiting.includes(o)),
  };
}

export function isEmployerUser(summary: RoleSummary): boolean {
  return summary.adminOrganizations.length > 0 || summary.recruiterOrganizations.length > 0;
}

export function canManageTeam(summary: RoleSummary): boolean {
  return summary.adminOrganizations.length > 0;
}

/** Plain labels for the sidebar, most privileged first. */
export function roleLabels(summary: RoleSummary): string[] {
  const labels: string[] = [];
  if (summary.isPlatformAdmin) labels.push("Platform admin");
  if (summary.adminOrganizations.length > 0) labels.push("Company admin");
  if (summary.recruiterOrganizations.length > 0) labels.push("Recruiter");
  if (summary.isJobSeeker) labels.push("Candidate");
  if (labels.length === 0 && summary.awaitingApproval.length > 0) labels.push("Awaiting approval");
  return labels;
}

export type HomeView = "platform-admin" | "candidate" | "employer" | "awaiting-approval" | "no-access";

/** Which dashboard the person lands on. Someone with a candidate
 * account keeps the candidate dashboard; their other roles stay one click
 * away in the sidebar. */
export function homeView(summary: RoleSummary): HomeView {
  if (summary.isJobSeeker) return "candidate";
  if (summary.isPlatformAdmin) return "platform-admin";
  if (isEmployerUser(summary)) return "employer";
  if (summary.awaitingApproval.length > 0) return "awaiting-approval";
  return "no-access";
}

/** Why a membership no longer gives access, in plain words. */
export function inactiveReason(o: WorkspaceOrganization): string {
  if (!o.is_active && o.is_verified) return "This organisation has been suspended by the platform team.";
  if (!o.is_active) return "This organisation's registration was not approved.";
  if (o.membership_status === "revoked") return "Your access to this organisation was removed by its administrator.";
  if (o.membership_status === "suspended") return "Your access to this organisation is suspended.";
  if (o.membership_status === "rejected") return "This organisation's registration was not approved.";
  return "This organisation is not available at the moment.";
}
