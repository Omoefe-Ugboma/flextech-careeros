import { createContext, useContext } from "react";

import type { Workspace } from "../lib/employerJobs";
import type { RoleSummary } from "../lib/roles";

export interface WorkspaceState {
  workspace: Workspace | null;
  // Null until the workspace has loaded (or if it could not be loaded).
  roles: RoleSummary | null;
  workspaceFailed: boolean;
  // Show both areas when the workspace could not be loaded: every page
  // still checks access on the server.
  showSeeker: boolean;
  showEmployer: boolean;
  unreadCount: number;
  refreshNotifications: () => void;
}

export const WorkspaceContext = createContext<WorkspaceState>({
  workspace: null,
  roles: null,
  workspaceFailed: false,
  showSeeker: true,
  showEmployer: false,
  unreadCount: 0,
  refreshNotifications: () => undefined,
});

export function useWorkspace(): WorkspaceState {
  return useContext(WorkspaceContext);
}
