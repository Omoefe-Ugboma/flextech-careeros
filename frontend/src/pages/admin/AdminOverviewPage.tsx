import { Link } from "react-router-dom";

import { Alert, Card, PageHeader, PageSkeleton, StatCard } from "../../components/ui/primitives";
import { auditActionLabel, auditActor, getMetrics, listAuditEvents } from "../../lib/adminApi";
import { relativeTime } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";

// Every figure is a count read from the database for this request
// (GET /api/v1/admin/metrics). Nothing here is estimated or sampled.
export default function AdminOverviewPage() {
  const state = useAsync(
    async (signal) => {
      const [metrics, recent] = await Promise.all([getMetrics(signal), listAuditEvents({ limit: 8 }, signal)]);
      return { metrics, recent: recent.events };
    },
    [],
    "Could not load the platform overview.",
  );

  if (state.status === "loading" && !state.data) return <PageSkeleton />;
  if (!state.data) {
    return (
      <Alert tone="error" title="Overview unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
        {state.error}
      </Alert>
    );
  }

  const { metrics: m, recent } = state.data;
  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Platform administration"
        title="Overview"
        description={`Live counts from the database, as of ${new Date(m.generated_at).toLocaleTimeString()}.`}
        actions={<button className="btn btn-secondary" onClick={() => void state.reload()}>Refresh</button>}
      />
      {state.error && <Alert tone="warning">{state.error}</Alert>}

      {m.organizations.pending > 0 && (
        <Alert tone="info" title={`${m.organizations.pending} organisation${m.organizations.pending === 1 ? "" : "s"} awaiting review`}
          action={<Link to="/admin/organisations" className="btn btn-sm">Review</Link>}>
          Their administrators cannot post jobs or invite recruiters until you approve them.
        </Alert>
      )}

      <section aria-labelledby="org-metrics" className="stack">
        <h2 id="org-metrics">Organisations</h2>
        <div className="grid-4">
          <StatCard label="Awaiting review" icon="clock" tone="amber" value={m.organizations.pending} href="/admin/organisations" />
          <StatCard label="Approved" icon="checkCircle" tone="green" value={m.organizations.approved} />
          <StatCard label="Suspended" icon="lock" tone="red" value={m.organizations.suspended} />
          <StatCard label="Rejected" icon="x" value={m.organizations.rejected} />
        </div>
      </section>

      <section aria-labelledby="user-metrics" className="stack">
        <h2 id="user-metrics">People</h2>
        <div className="grid-4">
          <StatCard label="Accounts" icon="user" value={m.users.total} meta={`${m.users.active} active`} href="/admin/users" />
          <StatCard label="Email not verified" icon="mail" tone="amber" value={m.users.unverified} />
          <StatCard label="Suspended accounts" icon="lock" tone="red" value={m.users.suspended} />
          <StatCard label="Candidates" icon="briefcase" tone="violet" value={m.users.job_seekers} />
          <StatCard label="Company admins (active)" icon="building" value={m.active_memberships.company_admin} />
          <StatCard label="Recruiters (active)" icon="user" tone="green" value={m.active_memberships.recruiter} />
          <StatCard label="Open invitations" icon="send" tone="amber" value={m.pending_invitations} />
          <StatCard label="Platform admins" icon="shield" tone="violet" value={m.users.platform_admins} />
        </div>
      </section>

      <Card
        title="Recent activity"
        description={`${m.audit_events_last_24_hours} audit event${m.audit_events_last_24_hours === 1 ? "" : "s"} in the last 24 hours.`}
        actions={<Link to="/admin/audit" className="btn btn-secondary btn-sm">Full audit log</Link>}
        bodyClassName=""
      >
        {recent.length === 0 ? (
          <p className="text-muted text-sm" style={{ padding: 16 }}>No audited activity yet.</p>
        ) : (
          <ul className="list">
            {recent.map((e) => (
              <li key={e.id} className="list-item">
                <span style={{ flex: 1, minWidth: 0 }}>
                  <span className="text-strong" style={{ display: "block" }}>{auditActionLabel(e.action)}</span>
                  <span className="text-xs text-muted">
                    {auditActor(e)}
                    {e.organization_name ? ` · ${e.organization_name}` : ""}
                    {e.subject_email ? ` · ${e.subject_email}` : ""}
                  </span>
                </span>
                <span className="text-xs text-muted">{relativeTime(e.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
