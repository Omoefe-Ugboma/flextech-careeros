import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, EmptyState, PageHeader, ScoreRing, SkeletonCard, SourceBadge } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { searchJobs } from "../lib/careerApi";
import { formatDate, titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useJobActions } from "../lib/useJobActions";
import type { JobListing, JobSearchParams } from "../types/career";

const SORTS: { value: NonNullable<JobSearchParams["sort"]>; label: string }[] = [
  { value: "newest", label: "Newest first" },
  { value: "match", label: "Best match" },
  { value: "title", label: "Title A–Z" },
  { value: "oldest", label: "Oldest first" },
];

export default function JobsPage() {
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState(params.get("q") ?? "");

  const filters: JobSearchParams = useMemo(
    () => ({
      q: params.get("q") ?? undefined,
      location: params.get("location") ?? undefined,
      employment_type: params.get("employment_type") ?? undefined,
      seniority: params.get("seniority") ?? undefined,
      source: params.get("source") ?? undefined,
      skill: params.get("skill") ?? undefined,
      saved_only: params.get("saved") === "1",
      sort: (params.get("sort") as JobSearchParams["sort"]) ?? "newest",
    }),
    [params],
  );

  const onMessage = useCallback((message: string, tone: "success" | "error" = "success") => toast.show(message, tone), [toast]);
  const actions = useJobActions(onMessage);
  const state = useAsync((signal) => searchJobs(filters, signal), [JSON.stringify(filters)], "Could not load jobs.");

  // Debounce the free-text search into the URL.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if ((params.get("q") ?? "") !== query.trim()) update("q", query.trim() || null);
    }, 350);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query]);

  function update(key: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  async function toggleSave(job: JobListing) {
    const saved = await actions.toggleSave(job.id, !job.is_saved);
    state.setData((data) => ({
      ...data,
      items: filters.saved_only && !saved ? data.items.filter((j) => j.id !== job.id) : data.items.map((j) => (j.id === job.id ? { ...j, is_saved: saved } : j)),
      total: filters.saved_only && !saved ? data.total - 1 : data.total,
    }));
  }

  const result = state.data;
  const activeFilters = ["location", "employment_type", "seniority", "source", "skill", "saved"].filter((k) => params.get(k));

  return (
    <div>
      <PageHeader
        title="Job discovery"
        description="Published opportunities on CareerOS. Each listing shows where it came from, so a demo fixture is never mistaken for a real vacancy."
        actions={<Link to="/skills" className="btn btn-secondary"><Icon name="target" size={16} /> Skill gap</Link>}
      />

      {actions.ready && !actions.activeCV && (
        <div style={{ marginBottom: 16 }}>
          <Alert tone="info" title={actions.candidate ? "No active CV" : "Create your profile to match jobs"} action={<Link to={actions.candidate ? "/cv" : "/profile"} className="btn btn-secondary btn-sm" style={{ marginTop: 8 }}>{actions.candidate ? "Go to CV documents" : "Create profile"}</Link>}>
            Matching and application preparation use your approved, active CV. You can still browse and save jobs.
          </Alert>
        </div>
      )}

      <div className="card card-body" style={{ marginBottom: 16 }}>
        <div className="row-wrap" style={{ gap: 10 }}>
          <div className="input-group" style={{ flex: "1 1 260px" }}>
            <Icon name="search" size={16} />
            <input className="input" type="search" placeholder="Search title, company or description" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search jobs" />
          </div>
          <select className="select" style={{ width: "auto" }} aria-label="Location" value={filters.location ?? ""} onChange={(e) => update("location", e.target.value || null)}>
            <option value="">All locations</option>
            {result?.locations.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
          <select className="select" style={{ width: "auto" }} aria-label="Employment type" value={filters.employment_type ?? ""} onChange={(e) => update("employment_type", e.target.value || null)}>
            <option value="">All employment types</option>
            {result?.employment_types.map((t) => <option key={t} value={t}>{titleCase(t)}</option>)}
          </select>
          <select className="select" style={{ width: "auto" }} aria-label="Seniority" value={filters.seniority ?? ""} onChange={(e) => update("seniority", e.target.value || null)}>
            <option value="">All seniority</option>
            {result?.seniorities.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
          </select>
          <select className="select" style={{ width: "auto" }} aria-label="Source" value={filters.source ?? ""} onChange={(e) => update("source", e.target.value || null)}>
            <option value="">All sources</option>
            {result?.sources.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
          </select>
          <label className="checkbox">
            <input type="checkbox" checked={!!filters.saved_only} onChange={(e) => update("saved", e.target.checked ? "1" : null)} />
            Saved only
          </label>
        </div>
        {(activeFilters.length > 0 || filters.q) && (
          <div className="row-wrap" style={{ marginTop: 12 }}>
            {filters.skill && <span className="chip">Skill: {filters.skill}<button type="button" aria-label="Clear skill filter" onClick={() => update("skill", null)}><Icon name="x" size={12} /></button></span>}
            <Button size="sm" variant="ghost" onClick={() => { setQuery(""); setParams(new URLSearchParams(), { replace: true }); }}>Clear all filters</Button>
          </div>
        )}
      </div>

      <div className="row-between" style={{ marginBottom: 12 }}>
        <span className="text-sm text-secondary">
          {result ? <>Showing <strong>{result.total}</strong> matching job{result.total === 1 ? "" : "s"}</> : "Loading jobs…"}
        </span>
        <label className="row text-sm text-secondary" style={{ gap: 8 }}>
          Sort
          <select className="select" style={{ width: "auto", minHeight: 32 }} value={filters.sort} onChange={(e) => update("sort", e.target.value === "newest" ? null : e.target.value)}>
            {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </label>
      </div>

      {state.error && <div style={{ marginBottom: 16 }}><Alert tone="error" action={<Button size="sm" variant="secondary" onClick={() => void state.reload()} style={{ marginTop: 8 }}>Try again</Button>}>{state.error}</Alert></div>}

      {!result && state.status === "loading" && (
        <div className="grid-2">{[0, 1, 2, 3].map((i) => <SkeletonCard key={i} lines={4} />)}</div>
      )}

      {result && result.items.length === 0 && (
        <Card>
          <EmptyState icon="briefcase" title={activeFilters.length || filters.q ? "No jobs match these filters" : "No published jobs yet"}>
            {activeFilters.length || filters.q
              ? "Try removing a filter or searching for a different term."
              : "When employers publish jobs on CareerOS they appear here. External job-board imports need a provider subscription (see Settings › Integrations)."}
          </EmptyState>
        </Card>
      )}

      {result && result.items.length > 0 && (
        <div className="grid-2">
          {result.items.map((job) => {
            const live = actions.matches[job.id];
            const score = live?.match_score ?? job.match_score;
            const busy = actions.busy?.jobId === job.id ? actions.busy.action : null;
            const required = job.extracted_data?.required_skills ?? [];
            return (
              <article key={job.id} className="card card-interactive" style={{ display: "flex", flexDirection: "column" }}>
                <div className="card-body" style={{ flex: 1 }}>
                  <div className="row" style={{ alignItems: "flex-start", gap: 14 }}>
                    <span className="avatar" style={{ borderRadius: 10, width: 42, height: 42, background: "var(--navy-900)", color: "#fff" }}>
                      {(job.company_name ?? job.job_title).slice(0, 2).toUpperCase()}
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <h3><Link to={`/jobs/${job.id}`} style={{ color: "var(--text)" }}>{job.job_title}</Link></h3>
                      <div className="text-sm text-muted">{job.company_name ?? "Company not specified"}</div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-icon btn-sm"
                      aria-pressed={job.is_saved}
                      aria-label={job.is_saved ? `Remove ${job.job_title} from saved jobs` : `Save ${job.job_title}`}
                      onClick={() => void toggleSave(job)}
                      disabled={busy === "save"}
                      style={{ color: job.is_saved ? "var(--accent)" : undefined }}
                    >
                      <svg width="16" height="16" viewBox="0 0 24 24" fill={job.is_saved ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" /></svg>
                    </button>
                  </div>

                  <div className="row-wrap" style={{ marginTop: 12 }}>
                    <SourceBadge source={job.source} />
                    {job.seniority && <Badge>{titleCase(job.seniority)}</Badge>}
                    {job.employment_type && <Badge>{titleCase(job.employment_type)}</Badge>}
                    {job.has_application && <Badge tone="violet">Application started</Badge>}
                  </div>

                  <div className="row text-sm text-secondary" style={{ marginTop: 12, gap: 16, flexWrap: "wrap" }}>
                    <span className="row" style={{ gap: 5 }}><Icon name="mapPin" size={14} />{job.location ?? "Location not specified"}</span>
                    <span className="row" style={{ gap: 5 }}><Icon name="clock" size={14} />Posted {formatDate(job.created_at)}</span>
                  </div>

                  {required.length > 0 && (
                    <div style={{ marginTop: 14 }}>
                      <div className="stat-label" style={{ marginBottom: 6 }}>Required skills</div>
                      <div className="row-wrap">
                        {required.slice(0, 6).map((skill) => (
                          <button key={skill} type="button" className="chip" style={{ cursor: "pointer" }} onClick={() => update("skill", skill)} title={`Show jobs requiring ${skill}`}>{skill}</button>
                        ))}
                        {required.length > 6 && <span className="text-xs text-muted">+{required.length - 6} more</span>}
                      </div>
                    </div>
                  )}
                </div>
                <div className="card-footer row-between" style={{ gap: 12 }}>
                  <div className="row" style={{ gap: 10 }}>
                    <ScoreRing value={score ?? null} size={40} stroke={4} />
                    <span className="text-sm text-secondary">{score !== null && score !== undefined ? "Your match" : "Not matched yet"}</span>
                  </div>
                  <div className="row-wrap" style={{ justifyContent: "flex-end" }}>
                    <Button size="sm" variant="secondary" loading={busy === "match"} disabled={!actions.activeCV || actions.busy !== null} onClick={() => void actions.match(job.id, job.job_title)}>
                      {score !== null && score !== undefined ? "Re-match" : "Match CV"}
                    </Button>
                    <Link to={`/jobs/${job.id}`} className="btn btn-sm">View details</Link>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
