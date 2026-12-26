import { Link } from "react-router-dom";

import { Alert, Badge, Card, EmptyState, PageHeader, PageSkeleton, StatCard } from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { useWorkspace } from "../context/workspace-context";
import type { WorkspaceOrganization } from "../lib/employerJobs";
import { inactiveReason } from "../lib/roles";
import { organizationInsights } from "../lib/consentApi";
import { STAGE_VIEW, STAGES } from "../lib/employerApplications";
import { relativeTime } from "../lib/format";
import { useAsync } from "../lib/useAsync";

// Home for company administrators and recruiters, and for people whose
// organisation is still awaiting review. Figures come from the team
// organisation's insights endpoint, counted from the database; nothing is
// estimated.

function OrganisationOverview({ organization, isAdmin }: { organization: WorkspaceOrganization; isAdmin: boolean }) {
  const insights = useAsync((signal) => organizationInsights(organization.id, signal), [organization.id],
    "Could not load your organisation's figures.");
  const data = insights.data;
  const value = (n: number | undefined) => (data ? n : "…");

  return (
    <Card
      title={organization.name}
      description={isAdmin ? "You are a company administrator of this organisation." : "You are a recruiter for this organisation."}
      actions={isAdmin ? <Badge tone="green" dot>Approved</Badge> : <Badge tone="blue" dot>Recruiter</Badge>}
    >
      <div className="stack">
        {insights.error && <Alert tone="warning">{insights.error}</Alert>}
        <div className="grid-3">
          <StatCard label="Published jobs" icon="briefcase" value={value(data?.jobs.published)}
            meta={data ? `${data.jobs.draft} draft · ${data.jobs.archived} archived` : undefined} href="/employer/jobs" />
          <StatCard label="Candidates sharing" icon="user" tone="green" value={value(data?.candidate_access.granted)}
            meta={data ? `${data.candidate_access.pending} awaiting a decision` : undefined} href="/employer/candidates" />
          <StatCard label="Active recruiters" icon="shield" tone="violet" value={value(data?.team.recruiters)}
            meta={data ? `${data.team.pending_invitations} invitations waiting` : undefined} href={isAdmin ? "/organisation/team" : undefined} />
        </div>
        {data?.applications && (
          <div>
            <div className="text-strong" style={{ marginBottom: 6 }}>Applications by stage</div>
            <div className="row-wrap" style={{ gap: 8 }}>
              {STAGES.map((s) => <Badge key={s} tone={STAGE_VIEW[s].tone}>{STAGE_VIEW[s].label}: {data.applications?.[s] ?? 0}</Badge>)}
              <Link to="/employer/applications" className="text-sm">Open the pipeline</Link>
            </div>
          </div>
        )}
        <div className="row" style={{ flexWrap: "wrap" }}>
          <Link to="/employer/jobs" className="btn">Manage job postings</Link>
          <Link to="/employer/candidates" className="btn btn-secondary">Candidates</Link>
          {isAdmin && <Link to="/organisation/team" className="btn btn-secondary">Invite a recruiter</Link>}
        </div>
        {data && (
          <div>
            <div className="text-strong" style={{ marginBottom: 6 }}>Recent activity</div>
            {data.activity.length === 0 ? (
              <p className="text-sm text-muted" style={{ margin: 0 }}>Nothing yet.</p>
            ) : (
              <ul className="list">
                {data.activity.slice(0, 8).map((item, i) => (
                  <li key={i} className="list-item text-sm">
                    <span>
                      {item.label}
                      {item.candidate_name && <> · <span className="text-strong">{item.candidate_name}</span></>}
                      {item.actor && <span className="text-muted"> by {item.actor}</span>}
                    </span>
                    <span className="text-xs text-muted">{relativeTime(item.occurred_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

export default function EmployerHome() {
  const { user } = useAuth();
  const { roles } = useWorkspace();
  if (!roles) return <PageSkeleton />;

  const name = user?.full_name?.split(" ")[0] ?? user?.email.split("@")[0];
  const hasAccess = roles.adminOrganizations.length > 0 || roles.recruiterOrganizations.length > 0;

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Employer workspace"
        title={`Welcome, ${name}`}
        description={hasAccess ? "Manage your organisation's job postings and hiring team." : undefined}
      />

      {roles.awaitingApproval.map((o) => (
        <Alert key={o.id} tone="info" title={`${o.name} is awaiting review`}>
          The CareerOS team is reviewing this organisation. Once it is approved you can post jobs and invite
          recruiters; you will receive an email. Nothing else is needed from you for now.
        </Alert>
      ))}

      {roles.adminOrganizations.map((o) => (
        <OrganisationOverview key={o.id} organization={o} isAdmin />
      ))}

      {roles.recruiterOrganizations.map((o) => (
        <OrganisationOverview key={o.id} organization={o} isAdmin={false} />
      ))}

      {roles.inactiveMemberships.length > 0 && (
        <Card title="No longer available" description="These memberships do not give access at the moment.">
          <ul className="list">
            {roles.inactiveMemberships.map((o) => (
              <li key={o.id} className="list-item">
                <span className="text-strong">{o.name}</span>
                <span className="text-sm text-muted">{inactiveReason(o)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {!hasAccess && roles.awaitingApproval.length === 0 && (
        <Card>
          <EmptyState icon="lock" title="No workspace yet">
            Your account is not linked to an active organisation. If a company invited you, open the link in the
            invitation email. To look for work, register a candidate account.
          </EmptyState>
        </Card>
      )}
    </div>
  );
}
