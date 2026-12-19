import { Link } from "react-router-dom";

import { BarList, Donut, Funnel } from "../components/ui/Charts";
import Icon from "../components/ui/Icon";
import {
  Alert,
  Badge,
  Card,
  EmptyState,
  PageSkeleton,
  ProgressBar,
  ScoreRing,
  StatCard,
} from "../components/ui/primitives";
import { useAuth } from "../context/useAuth";
import { useWorkspace } from "../context/workspace-context";
import { getActivity, getDashboard } from "../lib/careerApi";
import { formatScore, relativeTime } from "../lib/format";
import { useAsync } from "../lib/useAsync";

const CV_STATUS: Record<string, { label: string; tone: "green" | "amber" | "red" | "blue" | "gray" }> = {
  approved: { label: "Approved", tone: "green" },
  rejected: { label: "Rejected", tone: "red" },
  processed: { label: "Ready for review", tone: "blue" },
  uploaded: { label: "Processing", tone: "amber" },
  text_extracted: { label: "Extracting", tone: "amber" },
  failed: { label: "Failed", tone: "red" },
  extraction_failed: { label: "AI extraction failed", tone: "red" },
};

const ACTIVITY_ICONS = {
  cv: "file",
  application: "send",
  tracking: "calendar",
  match: "target",
  interview: "chat",
} as const;

function greeting(): string {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

export default function DashboardPage() {
  const { user } = useAuth();
  const { showSeeker, showEmployer } = useWorkspace();
  const state = useAsync(
    async (signal) => {
      const [dashboard, activity] = await Promise.all([getDashboard(signal), getActivity(signal, 8)]);
      return { dashboard, activity };
    },
    [],
    "Could not load your dashboard.",
  );

  if (state.status === "loading" && !state.data) return <PageSkeleton />;

  if (!state.data) {
    return (
      <Alert tone="error" title="Dashboard unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
        {state.error}
      </Alert>
    );
  }

  const { dashboard: d, activity } = state.data;
  const name = d.full_name?.split(" ")[0] ?? user?.email.split("@")[0];

  if (!showSeeker && showEmployer) {
    return (
      <div className="stack-lg">
        <header className="page-header">
          <div>
            <span className="page-eyebrow">{greeting()}</span>
            <h1>Welcome back, {name}</h1>
            <p>Manage your organisation's job postings and review their AI-extracted requirements.</p>
          </div>
        </header>
        <Card>
          <EmptyState icon="building" title="Your employer workspace" action={<Link to="/employer/jobs" className="btn">Manage job postings</Link>}>
            Post a job, check the requirements CareerOS extracted from it, then publish it to candidates.
          </EmptyState>
        </Card>
      </div>
    );
  }

  const statusCount = (key: string) => d.applications.by_status.find((s) => s.key === key)?.count ?? 0;
  const stageCount = (key: string) => d.applications.by_stage.find((s) => s.key === key)?.count ?? 0;

  return (
    <div className="stack-lg">
      <header className="page-header">
        <div>
          <span className="page-eyebrow">{greeting()}</span>
          <h1>Welcome back, {name}</h1>
          <p>Your career workspace at a glance. Every figure below comes from your own documents, matches and applications.</p>
        </div>
        <div className="page-actions">
          <Link to="/cv" className="btn btn-secondary">
            <Icon name="upload" size={16} /> Upload CV
          </Link>
          <Link to="/jobs" className="btn">
            <Icon name="search" size={16} /> Find jobs
          </Link>
        </div>
      </header>

      {state.error && <Alert tone="warning">{state.error}</Alert>}

      {d.next_actions.length > 0 && (
        <section className="card" aria-labelledby="next-actions">
          <div className="card-header">
            <div>
              <h2 id="next-actions">Recommended next steps</h2>
              <p>Based on what is still missing from your workspace.</p>
            </div>
          </div>
          <div className="grid-3" style={{ padding: 16 }}>
            {d.next_actions.slice(0, 3).map((action, index) => (
              <Link key={action.key} to={action.href} className="card card-interactive card-body" style={{ color: "inherit", textDecoration: "none", boxShadow: "none" }}>
                <div className="row" style={{ alignItems: "flex-start" }}>
                  <span className="stat-icon" style={{ width: 32, height: 32, fontWeight: 700 }}>{index + 1}</span>
                  <div>
                    <h3>{action.title}</h3>
                    <p className="text-sm text-secondary" style={{ marginTop: 4 }}>{action.description}</p>
                    <span className="text-sm" style={{ color: "var(--accent)", fontWeight: 600, display: "inline-flex", gap: 4, alignItems: "center", marginTop: 8 }}>
                      Continue <Icon name="arrowRight" size={14} />
                    </span>
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <div className="grid-4">
        <StatCard
          label="Profile"
          value={`${d.profile_completeness}%`}
          meta={d.has_profile ? "complete" : "No profile yet"}
          icon="user"
          href="/profile"
        />
        <StatCard
          label="CV documents"
          value={d.cvs.total}
          meta={
            d.cvs.awaiting_review
              ? `${d.cvs.awaiting_review} awaiting your review`
              : d.cvs.has_active
                ? "Active CV approved"
                : d.cvs.total
                  ? "No active CV yet"
                  : "Upload your first CV"
          }
          icon="file"
          tone="violet"
          href="/cv"
        />
        <StatCard
          label="Jobs matched"
          value={d.jobs.matched}
          meta={d.jobs.average_match !== null ? `Average match ${formatScore(d.jobs.average_match)}` : `${d.jobs.available} published job${d.jobs.available === 1 ? "" : "s"} available`}
          icon="target"
          tone="green"
          href="/jobs"
        />
        <StatCard
          label="Applications"
          value={d.applications.total}
          meta={d.applications.awaiting_review ? `${d.applications.awaiting_review} awaiting review` : `${statusCount("approved")} approved`}
          icon="send"
          tone="amber"
          href="/applications"
        />
      </div>

      <div className="grid-main-side">
        <div className="stack-lg">
          <Card
            title="Top matches"
            description="Your best-scoring jobs from your most recent match assessments."
            actions={<Link to="/jobs?sort=match" className="btn btn-ghost btn-sm">All jobs</Link>}
            bodyClassName=""
          >
            {d.top_matches.length === 0 ? (
              <EmptyState icon="target" title="No match assessments yet" action={<Link to="/jobs" className="btn btn-secondary btn-sm">Match your CV</Link>}>
                {d.cvs.has_active
                  ? "Run a match on any job to see a transparent breakdown of skills, experience and qualifications."
                  : "Approve and activate a CV first, then match it against published jobs."}
              </EmptyState>
            ) : (
              <ul className="list">
                {d.top_matches.map((m) => (
                  <li key={m.job_description_id}>
                    <Link to={`/jobs/${m.job_description_id}`} className="list-item list-item-link">
                      <ScoreRing value={m.score} size={46} stroke={4} />
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div className="text-strong truncate">{m.job_title}</div>
                        <div className="text-sm text-muted">{m.company_name ?? "Company not specified"}</div>
                      </div>
                      <div className="row-wrap" style={{ justifyContent: "flex-end" }}>
                        <Badge tone="green">{m.matched_skills} matched</Badge>
                        {m.missing_skills > 0 && <Badge tone="red">{m.missing_skills} missing</Badge>}
                      </div>
                      <Icon name="chevronRight" size={16} className="text-muted" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <div className="grid-2">
            <Card title="Application pipeline" description="Preparation status and recorded outcomes.">
              {d.applications.total === 0 ? (
                <EmptyState icon="send" title="No applications yet">
                  Prepare one from a job you match well. Nothing is ever sent to an employer automatically.
                </EmptyState>
              ) : (
                <Funnel
                  caption="Application pipeline"
                  data={[
                    { label: "Draft", value: statusCount("draft"), color: "#98a2b3" },
                    { label: "Approved", value: statusCount("approved"), color: "#2754d9" },
                    { label: "Submitted", value: stageCount("submitted") + stageCount("interview") + stageCount("offer") + stageCount("rejected"), color: "#6941c6" },
                    { label: "Interview", value: stageCount("interview") + stageCount("offer"), color: "#dc6803" },
                    { label: "Offer", value: stageCount("offer"), color: "#079455" },
                  ]}
                />
              )}
            </Card>
            <Card title="Skills employers ask for" description="Missing from your CV in matched jobs." actions={<Link to="/skills" className="btn btn-ghost btn-sm">Skill gap</Link>}>
              {d.top_missing_skills.length === 0 ? (
                <EmptyState icon="lightbulb" title="No gaps found yet">
                  Skill gaps appear here once you have matched your CV against jobs.
                </EmptyState>
              ) : (
                <BarList
                  caption="Most frequently missing skills"
                  data={d.top_missing_skills.map((s) => ({ label: s.key, value: s.count, color: "#d92d20" }))}
                  unit=" jobs"
                />
              )}
            </Card>
          </div>
        </div>

        <div className="stack-lg">
          <Card title="Profile strength">
            <div className="stack-sm">
              <div className="row-between">
                <span className="text-secondary text-sm">Completeness</span>
                <span className="text-strong">{d.profile_completeness}%</span>
              </div>
              <ProgressBar value={d.profile_completeness} tone={d.profile_completeness >= 80 ? "green" : undefined} />
              <p className="text-sm text-muted" style={{ marginTop: 4 }}>
                A complete profile gives CareerOS more of your real experience to work with.
              </p>
              <Link to="/profile" className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start", marginTop: 4 }}>
                Improve profile
              </Link>
            </div>
          </Card>

          <Card title="CV processing" bodyClassName="">
            {d.recent_documents.length === 0 ? (
              <EmptyState icon="file" title="No CVs uploaded" action={<Link to="/cv" className="btn btn-secondary btn-sm">Upload a CV</Link>} />
            ) : (
              <>
                <div style={{ padding: "16px 20px 4px" }}>
                  <Donut
                    size={120}
                    caption="CV documents by status"
                    data={[
                      { label: "Approved", value: d.cvs.approved, color: "#079455" },
                      { label: "Awaiting review", value: d.cvs.awaiting_review, color: "#2754d9" },
                      { label: "Processing", value: d.cvs.processing, color: "#dc6803" },
                      { label: "Failed", value: d.cvs.failed, color: "#d92d20" },
                    ]}
                  />
                </div>
                <ul className="list">
                  {d.recent_documents.map((doc) => {
                    const status = CV_STATUS[doc.review_status] ?? CV_STATUS[doc.processing_status] ?? { label: doc.processing_status, tone: "gray" as const };
                    return (
                      <li key={doc.id} className="list-item">
                        <Icon name="file" size={16} className="text-muted" />
                        <span className="truncate" style={{ flex: 1 }}>{doc.original_filename}</span>
                        <Badge tone={status.tone}>{status.label}</Badge>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </Card>

          <Card title="Recent activity" bodyClassName="">
            {activity.length === 0 ? (
              <EmptyState icon="clock" title="No activity yet">Your uploads, matches and application changes will appear here.</EmptyState>
            ) : (
              <ul className="list">
                {activity.map((item) => (
                  <li key={item.id}>
                    <Link to={item.href ?? "/dashboard"} className="list-item list-item-link" style={{ alignItems: "flex-start" }}>
                      <span className="stat-icon" style={{ width: 28, height: 28, borderRadius: 8 }}>
                        <Icon name={ACTIVITY_ICONS[item.kind as keyof typeof ACTIVITY_ICONS] ?? "info"} size={14} />
                      </span>
                      <span style={{ flex: 1, minWidth: 0 }}>
                        <span className="text-strong text-sm" style={{ display: "block" }}>{item.title}</span>
                        {item.detail && <span className="text-xs text-muted truncate" style={{ display: "block" }}>{item.detail}</span>}
                      </span>
                      <span className="text-xs text-muted nowrap">{relativeTime(item.occurred_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
