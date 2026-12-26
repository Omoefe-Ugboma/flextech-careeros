import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { listApplications } from "../lib/applicationsApi";
import { PROCESSING_LABELS, STATUS_LABELS, labelFor } from "../lib/applicationLabels";
import { getTracking } from "../lib/careerApi";
import { formatDate, type Tone } from "../lib/format";
import { employerApplicationsOn, usePublicConfig } from "../lib/publicConfig";
import { useAsync } from "../lib/useAsync";
import type { ApplicationSummary } from "../types/application";
import type { TrackingSummary } from "../types/career";

type Column = "draft" | "approved" | "submitted" | "interview" | "outcome" | "withdrawn";

const COLUMNS: { key: Column; label: string; tone: Tone; help: string }[] = [
  { key: "draft", label: "Draft / in review", tone: "gray", help: "Being prepared or awaiting your approval" },
  { key: "approved", label: "Approved", tone: "blue", help: "Ready for you to submit" },
  { key: "submitted", label: "Submitted", tone: "violet", help: "You recorded submitting it" },
  { key: "interview", label: "Interview", tone: "amber", help: "Interview recorded" },
  { key: "outcome", label: "Outcome", tone: "green", help: "Offer or rejection recorded" },
  { key: "withdrawn", label: "Withdrawn", tone: "red", help: "Withdrawn by you" },
];

const STAGE_LABEL: Record<string, string> = { submitted: "Submitted", interview: "Interview", offer: "Offer", rejected: "Rejected" };

function columnFor(app: ApplicationSummary, stage: string | null): Column {
  if (app.status === "withdrawn") return "withdrawn";
  if (app.status === "draft") return "draft";
  if (stage === "offer" || stage === "rejected") return "outcome";
  if (stage === "interview") return "interview";
  if (stage === "submitted") return "submitted";
  return "approved";
}

export default function ApplicationsPage() {
  const sendingOn = employerApplicationsOn(usePublicConfig());
  const [view, setView] = useState<"board" | "list">("board");
  const state = useAsync(
    async (signal) => {
      const applications = await listApplications(signal);
      const tracking = await Promise.all(
        applications.map((a) => (a.status === "approved" ? getTracking(a.id, signal).catch(() => null) : Promise.resolve(null as TrackingSummary | null))),
      );
      return applications.map((a, i) => ({ app: a, stage: tracking[i]?.current_stage ?? null }));
    },
    [],
    "Could not load your applications.",
  );

  const grouped = useMemo(() => {
    const groups: Record<Column, { app: ApplicationSummary; stage: string | null }[]> = { draft: [], approved: [], submitted: [], interview: [], outcome: [], withdrawn: [] };
    for (const row of state.data ?? []) groups[columnFor(row.app, row.stage)].push(row);
    return groups;
  }, [state.data]);

  if (state.status === "loading") return <PageSkeleton />;

  return (
    <div>
      <PageHeader
        title="Applications"
        description={sendingOn
          ? "Applications CareerOS prepared with you. Nothing reaches an employer until you approve it and choose to send it."
          : "Applications CareerOS prepared with you. Nothing is ever sent to an employer: you submit approved applications yourself and record the outcome here."}
        actions={
          <>
            <div className="segmented" role="group" aria-label="View">
              <button type="button" aria-pressed={view === "board"} onClick={() => setView("board")}>Board</button>
              <button type="button" aria-pressed={view === "list"} onClick={() => setView("list")}>List</button>
            </div>
            <Link to="/jobs" className="btn"><Icon name="plus" size={16} /> New from a job</Link>
          </>
        }
      />

      {state.status === "error" && (
        <Alert tone="error" action={<Button size="sm" variant="secondary" onClick={() => void state.reload()} style={{ marginTop: 8 }}>Try again</Button>}>{state.error}</Alert>
      )}

      {state.data && state.data.length === 0 && (
        <Card>
          <EmptyState icon="send" title="No applications yet" action={<Link to="/jobs" className="btn">Discover jobs</Link>}>
            Choose <strong>Prepare application</strong> on a job. CareerOS drafts a cover letter and fit points from your approved CV, for you to review, edit and approve.
          </EmptyState>
        </Card>
      )}

      {state.data && state.data.length > 0 && view === "board" && (
        <div style={{ display: "grid", gridAutoFlow: "column", gridAutoColumns: "minmax(250px, 1fr)", gap: 14, overflowX: "auto", paddingBottom: 8 }}>
          {COLUMNS.map((col) => (
            <section key={col.key} aria-label={col.label} style={{ background: "var(--gray-100)", borderRadius: 12, padding: 10, minHeight: 200 }}>
              <div className="row-between" style={{ padding: "4px 4px 10px" }}>
                <span className="row" style={{ gap: 8 }}><Badge tone={col.tone} dot>{col.label}</Badge></span>
                <span className="text-sm text-muted">{grouped[col.key].length}</span>
              </div>
              <div className="stack-sm">
                {grouped[col.key].length === 0 && <p className="text-xs text-muted" style={{ padding: "8px 4px" }}>{col.help}</p>}
                {grouped[col.key].map(({ app, stage }) => (
                  <Link key={app.id} to={`/applications/${app.id}`} className="card card-interactive" style={{ padding: 12, color: "inherit", textDecoration: "none" }}>
                    <div className="text-strong" style={{ fontSize: "var(--text-sm)" }}>{app.job.job_title}</div>
                    <div className="text-xs text-muted">{app.job.company_name ?? "Company not specified"}</div>
                    <div className="row-wrap" style={{ marginTop: 8 }}>
                      {app.status === "draft" && <Badge>{labelFor(PROCESSING_LABELS, app.processing_status)}</Badge>}
                      {stage && <Badge tone={stage === "offer" ? "green" : stage === "rejected" ? "red" : "violet"}>{STAGE_LABEL[stage]}</Badge>}
                    </div>
                    <div className="text-xs text-muted" style={{ marginTop: 8 }}>Updated {formatDate(app.updated_at)}</div>
                  </Link>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}

      {state.data && state.data.length > 0 && view === "list" && (
        <Card bodyClassName="table-wrap">
          <table className="table">
            <thead><tr><th>Job</th><th>Status</th><th>Preparation</th><th>Progress</th><th>Started</th><th>Updated</th></tr></thead>
            <tbody>
              {state.data.map(({ app, stage }) => (
                <tr key={app.id}>
                  <td>
                    <Link to={`/applications/${app.id}`} className="text-strong" style={{ color: "var(--text)" }}>{app.job.job_title}</Link>
                    <div className="text-xs text-muted">{app.job.company_name ?? "Company not specified"} · {app.job.location ?? "Location not specified"}</div>
                  </td>
                  <td><Badge tone={app.status === "approved" ? "blue" : app.status === "withdrawn" ? "red" : "gray"}>{labelFor(STATUS_LABELS, app.status)}</Badge></td>
                  <td className="text-sm text-secondary">{app.status === "withdrawn" ? "–" : labelFor(PROCESSING_LABELS, app.processing_status)}</td>
                  <td>{stage ? <Badge tone="violet">{STAGE_LABEL[stage]}</Badge> : <span className="text-sm text-muted">–</span>}</td>
                  <td className="text-sm text-secondary nowrap">{formatDate(app.created_at)}</td>
                  <td className="text-sm text-secondary nowrap">{formatDate(app.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
