import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useWorkspace } from "../../context/workspace-context";
import type { RoleSummary } from "../../lib/roles";
import { Card, EmptyState, PageSkeleton } from "../ui/primitives";

// Shows a page only to the roles it is for. This is a courtesy, not
// security: the server refuses every request from anyone else. If the
// workspace could not be loaded the page is shown and the server decides.
export default function RoleGate({ allow, children }: { allow: (roles: RoleSummary) => boolean; children: ReactNode }) {
  const { roles, workspaceFailed } = useWorkspace();
  if (!roles && !workspaceFailed) return <PageSkeleton />;
  if (roles && !allow(roles)) {
    return (
      <Card>
        <EmptyState icon="lock" title="This page is not available to your account" action={<Link to="/dashboard" className="btn btn-secondary">Go to your dashboard</Link>}>
          It is for a different role. If you think you should have access, ask your organisation's administrator.
        </EmptyState>
      </Card>
    );
  }
  return <>{children}</>;
}
