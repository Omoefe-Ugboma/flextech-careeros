// The sidebar for each role, as data, so it can be tested
// (navigation.test.ts). It only decides what is shown: the server checks
// every page and action.

import type { IconName } from "../components/ui/Icon";
import { isJobSeeker, type Workspace } from "./employerJobs";
import { canManageTeam, isEmployerUser, summariseRoles } from "./roles";

export interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  end?: boolean;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

const SEEKER_SECTIONS: NavSection[] = [
  {
    label: "Workspace",
    items: [
      { to: "/dashboard", label: "Dashboard", icon: "dashboard" },
      { to: "/profile", label: "Profile", icon: "user" },
      { to: "/cv", label: "CV documents", icon: "file" },
      { to: "/sharing", label: "Profile sharing", icon: "lock" },
    ],
  },
  {
    label: "Opportunities",
    items: [
      { to: "/jobs", label: "Job discovery", icon: "briefcase" },
      { to: "/skills", label: "Skill gap", icon: "target" },
      { to: "/assistant", label: "Ask my CV", icon: "sparkles" },
      { to: "/applications", label: "Applications", icon: "send" },
      { to: "/interviews", label: "Interview prep", icon: "chat" },
    ],
  },
  {
    label: "Insights",
    items: [{ to: "/analytics", label: "Analytics", icon: "chart" }],
  },
];

const DASHBOARD_ONLY: NavSection = {
  label: "Workspace",
  items: [{ to: "/dashboard", label: "Dashboard", icon: "dashboard" }],
};

const JOB_POSTINGS: NavItem = { to: "/employer/jobs", label: "Job postings", icon: "building" };
const CANDIDATES: NavItem = { to: "/employer/candidates", label: "Candidates", icon: "user" };
const RECEIVED: NavItem = { to: "/employer/applications", label: "Received applications", icon: "inbox" };
const TEAM: NavItem = { to: "/organisation/team", label: "Team & invitations", icon: "shield" };
const ORG_PROFILE: NavItem = { to: "/organisation/profile", label: "Organisation profile", icon: "building" };

const PLATFORM: NavSection = {
  label: "Platform",
  items: [
    { to: "/admin", label: "Overview", icon: "shield", end: true },
    { to: "/admin/organisations", label: "Organisations", icon: "building" },
    { to: "/admin/users", label: "Users", icon: "user" },
    { to: "/admin/audit", label: "Audit log", icon: "layers" },
  ],
};

export interface Navigation {
  sections: NavSection[];
  showSeeker: boolean;
  showEmployer: boolean;
}

/** The sidebar sections for a workspace. While it is loading only the
 * dashboard shows. If it could not be loaded, the candidate and employer
 * areas both show (their pages still check access on the server); the
 * team and platform areas never show without a confirmed role. */
export function navigationFor(workspace: Workspace | null, workspaceFailed: boolean, applicationsOn = false): Navigation {
  const roles = workspace ? summariseRoles(workspace) : null;
  const showSeeker = workspaceFailed || (workspace !== null && isJobSeeker(workspace));
  const showEmployer = workspaceFailed || (roles !== null && isEmployerUser(roles));
  const sections: NavSection[] = showSeeker ? [...SEEKER_SECTIONS] : [DASHBOARD_ONLY];
  if (showEmployer) {
    const items = [JOB_POSTINGS, ...(applicationsOn ? [RECEIVED] : []), CANDIDATES, ...(roles && canManageTeam(roles) ? [TEAM] : []), ORG_PROFILE];
    sections.push({ label: "Employer", items });
  }
  if (roles?.isPlatformAdmin) sections.push(PLATFORM);
  return { sections, showSeeker, showEmployer };
}
