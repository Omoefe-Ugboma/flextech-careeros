import { Link } from "react-router-dom";

import { BarList } from "../components/ui/Charts";
import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton, ProgressBar, ScoreRing } from "../components/ui/primitives";
import { getSkillGap, isNotFound } from "../lib/careerApi";
import { useAsync } from "../lib/useAsync";

export default function SkillGapPage() {
  const state = useAsync(
    async (signal) => {
      try {
        return await getSkillGap(signal);
      } catch (err) {
        if (isNotFound(err)) return null;
        throw err;
      }
    },
    [],
    "Could not load your skill gap analysis.",
  );

  if (state.status === "loading") return <PageSkeleton />;
  if (state.status === "error" && state.data === null) {
    return <Alert tone="error" title="Skill gap unavailable" action={<Button size="sm" variant="secondary" onClick={() => void state.reload()} style={{ marginTop: 8 }}>Try again</Button>}>{state.error}</Alert>;
  }

  const gap = state.data;
  if (!gap) {
    return (
      <div>
        <PageHeader title="Skill gap analysis" />
        <Card><EmptyState icon="user" title="Create your profile first" action={<Link to="/profile" className="btn">Create profile</Link>}>Skill-gap analysis compares your approved CV and profile skills with the jobs you match against.</EmptyState></Card>
      </div>
    );
  }

  const required = gap.missing_skills.filter((s) => s.jobs_requiring > 0);
  const preferred = gap.missing_skills.filter((s) => s.jobs_requiring === 0);

  return (
    <div className="stack-lg">
      <PageHeader
        title="Skill gap analysis"
        description="Compares the skills in your active CV and profile with the requirements of every job you have matched. Nothing here is estimated or invented."
        actions={<Link to="/jobs" className="btn btn-secondary"><Icon name="briefcase" size={16} /> Match more jobs</Link>}
      />

      <div className="grid-3">
        <div className="card stat"><span className="stat-icon green"><Icon name="sparkles" size={20} /></span><div><div className="stat-label">Your skills</div><div className="stat-value">{gap.candidate_skills.length}</div><div className="stat-meta">From your active CV and profile</div></div></div>
        <div className="card stat"><span className="stat-icon"><Icon name="target" size={20} /></span><div><div className="stat-label">Jobs analysed</div><div className="stat-value">{gap.jobs_analysed}</div><div className="stat-meta">Your latest match per job</div></div></div>
        <div className="card stat"><span className="stat-icon red"><Icon name="alert" size={20} /></span><div><div className="stat-label">Missing required skills</div><div className="stat-value">{required.length}</div><div className="stat-meta">{preferred.length} preferred skills also missing</div></div></div>
      </div>

      {gap.recommendations.length > 0 && (
        <Card title="Recommendations" description="Derived from your matches: which skills employers ask for and how often.">
          <ul className="list">
            {gap.recommendations.map((text) => (
              <li key={text} className="row" style={{ alignItems: "flex-start", padding: "8px 0" }}>
                <span style={{ color: "var(--amber-600)", marginTop: 2 }}><Icon name="lightbulb" size={16} /></span>
                <span className="text-secondary">{text}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid-2">
        <Card title="Skills to develop" description="Ranked by how many matched jobs require them.">
          {gap.missing_skills.length === 0 ? (
            <EmptyState icon="checkCircle" title={gap.jobs_analysed ? "No gaps in your matched jobs" : "No matches yet"}>
              {gap.jobs_analysed ? "Your CV covers every required and preferred skill of the jobs you matched." : "Match your CV against jobs to see which skills they require."}
            </EmptyState>
          ) : (
            <div className="stack">
              {gap.missing_skills.slice(0, 12).map((item) => (
                <div key={item.skill} className="stack-sm" style={{ gap: 4 }}>
                  <div className="row-between">
                    <span className="row" style={{ gap: 8 }}>
                      <span className="text-strong">{item.skill}</span>
                      <Badge tone={item.jobs_requiring ? "red" : "amber"}>{item.jobs_requiring ? "Required" : "Preferred"}</Badge>
                    </span>
                    <Link to={`/jobs?skill=${encodeURIComponent(item.skill)}`} className="text-sm">{item.jobs_requiring + item.jobs_preferring} job{item.jobs_requiring + item.jobs_preferring === 1 ? "" : "s"}</Link>
                  </div>
                  <ProgressBar value={((item.jobs_requiring + item.jobs_preferring) / Math.max(1, gap.jobs_analysed)) * 100} tone={item.jobs_requiring ? undefined : "amber"} />
                  <span className="text-xs text-muted truncate">{item.job_titles.join(" · ")}</span>
                </div>
              ))}
            </div>
          )}
        </Card>

        <div className="stack-lg">
          <Card title="Your strengths" description="Skills you already have that matched jobs ask for.">
            {gap.strengths.length === 0 ? (
              <EmptyState icon="award" title="No matched skills yet" />
            ) : (
              <BarList caption="Matched skills by number of jobs" data={gap.strengths.map((s) => ({ label: s.key, value: s.count, color: "#079455" }))} unit=" jobs" />
            )}
          </Card>
          <Card title="Your skill inventory">
            {gap.candidate_skills.length === 0 ? (
              <EmptyState icon="sparkles" title="No skills on record" action={<Link to="/profile" className="btn btn-secondary btn-sm">Add skills</Link>}>Approve a CV or add skills to your profile.</EmptyState>
            ) : (
              <div className="row-wrap">{gap.candidate_skills.map((s) => <span key={s} className="chip chip-match">{s}</span>)}</div>
            )}
            {gap.target_roles.length > 0 && (
              <p className="text-sm text-muted" style={{ marginTop: 12 }}>Target roles: {gap.target_roles.join(", ")}</p>
            )}
          </Card>
        </div>
      </div>

      <Card title="Role comparison" description="Each matched job: required-skill coverage and what is missing." bodyClassName="table-wrap">
        {gap.jobs.length === 0 ? (
          <EmptyState icon="target" title="No matched jobs" action={<Link to="/jobs" className="btn btn-secondary btn-sm">Find jobs</Link>} />
        ) : (
          <table className="table">
            <thead>
              <tr><th>Job</th><th>Match</th><th>Required coverage</th><th>Missing required</th><th>Missing preferred</th></tr>
            </thead>
            <tbody>
              {gap.jobs.map((job) => (
                <tr key={job.job_description_id}>
                  <td>
                    <Link to={`/jobs/${job.job_description_id}`} className="text-strong" style={{ color: "var(--text)" }}>{job.job_title}</Link>
                    <div className="text-xs text-muted">{job.company_name ?? "Company not specified"}{job.saved ? " · Saved" : ""}</div>
                  </td>
                  <td><ScoreRing value={job.score} size={40} stroke={4} /></td>
                  <td style={{ minWidth: 140 }}>
                    {job.required_coverage === null ? <span className="text-muted">No required skills</span> : (
                      <div className="stack-sm" style={{ gap: 4 }}>
                        <span className="text-sm">{Math.round(job.required_coverage)}%</span>
                        <ProgressBar value={job.required_coverage} tone={job.required_coverage >= 75 ? "green" : undefined} />
                      </div>
                    )}
                  </td>
                  <td><div className="row-wrap">{job.missing_required.length ? job.missing_required.map((s) => <span key={s} className="chip chip-missing">{s}</span>) : <span className="text-sm text-muted">None</span>}</div></td>
                  <td><div className="row-wrap">{job.missing_preferred.length ? job.missing_preferred.map((s) => <span key={s} className="chip chip-soft">{s}</span>) : <span className="text-sm text-muted">None</span>}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
