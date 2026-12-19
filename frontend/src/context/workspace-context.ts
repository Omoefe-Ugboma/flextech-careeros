import { createContext, useContext } from "react";

import type { Workspace } from "../lib/employerJobs";

export interface WorkspaceState {
  workspace: Workspace | null;
  // Show both areas when the workspace could not be loaded: every page
  // still checks access on the server.
  showSeeker: boolean;
  showEmployer: boolean;
  unreadCount: number;
  refreshNotifications: () => void;
}

export const WorkspaceContext = createContext<WorkspaceState>({
  workspace: null,
  showSeeker: true,
  showEmployer: false,
  unreadCount: 0,
  refreshNotifications: () => undefined,
});

export function useWorkspace(): WorkspaceState {
  return useContext(WorkspaceContext);
}
