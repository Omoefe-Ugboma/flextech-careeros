import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton, ProgressBar } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { AI_PRIVACY_NOTE } from "../lib/aiPrivacy";
import { createInterview, errorMessage, listInterviews, searchJobs } from "../lib/careerApi";
import { formatDate } from "../lib/format";
import { useAsync } from "../lib/useAsync";

export default function InterviewsPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const state = useAsync((signal) => listInterviews(signal), [], "Could not load your interview preparations.");
  const [picking, setPicking] = useState(false);
  const jobs = useAsync((signal) => (picking ? searchJobs({ sort: "match" }, signal) : Promise.resolve(null)), [picking], "Could not load jobs.");
  const [jobId, setJobId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  async function create() {
    if (!jobId) return;
    setCreating(true);
    setError("");
    try {
      const prep = await createInterview(jobId);
      toast.show("Interview questions prepared.");
      navigate(`/interviews/${prep.id}`);
    } catch (err) {
      setError(errorMessage(err, "Could not prepare interview questions."));
    } finally {
      setCreating(false);
    }
  }

  if (state.status === "loading") return <PageSkeleton />;

  return (
    <div>
      <PageHeader
        title="Interview preparation"
        description="Job-specific questions with suggested answer structures and the parts of your CV you can draw on. You write the answers: CareerOS never invents experience for you."
        actions={<Button icon="sparkles" onClick={() => setPicking(true)}>Prepare for a job</Button>}
      />
      {state.error && <Alert tone="error">{state.error}</Alert>}

      {state.data && state.data.length === 0 && (
        <Card>
          <EmptyState icon="chat" title="No interview preparation yet" action={<Button onClick={() => setPicking(true)}>Choose a job</Button>}>
            Pick a job to generate technical, behavioural, system-design and role-specific questions grounded in your approved CV.
          </EmptyState>
        </Card>
      )}

      {state.data && state.data.length > 0 && (
        <div className="grid-3">
          {state.data.map((prep) => {
            const pct = prep.question_count ? (prep.ready_count / prep.question_count) * 100 : 0;
            return (
              <Link key={prep.id} to={`/interviews/${prep.id}`} className="card card-interactive card-body stack-sm" style={{ color: "inherit", textDecoration: "none" }}>
                <div className="row" style={{ gap: 12 }}>
                  <span className="stat-icon violet"><Icon name="chat" size={18} /></span>
                  <div style={{ minWidth: 0 }}>
                    <div className="text-strong truncate">{prep.job_title}</div>
                    <div className="text-sm text-muted">{prep.company_name ?? "Company not specified"}</div>
                  </div>
                </div>
                <div className="row-between text-sm" style={{ marginTop: 8 }}>
                  <span className="text-secondary">{prep.ready_count} of {prep.question_count} answers ready</span>
                  <span className="text-muted">{Math.round(pct)}%</span>
                </div>
                <ProgressBar value={pct} tone={pct === 100 ? "green" : undefined} />
                <span className="text-xs text-muted">Updated {formatDate(prep.updated_at)}</span>
              </Link>
            );
          })}
        </div>
      )}

      {picking && (
        <Modal
          title="Prepare for an interview"
          description="Choose the job. Questions are generated from its requirements and your active, approved CV."
          onClose={() => !creating && setPicking(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setPicking(false)} disabled={creating}>Cancel</Button>
              <Button icon="sparkles" loading={creating} disabled={!jobId} onClick={() => void create()}>{creating ? "Preparing (up to a minute)…" : "Generate questions"}</Button>
            </>
          }
        >
          {jobs.status === "loading" && <p className="text-muted">Loading jobs…</p>}
          {jobs.error && <Alert tone="error">{jobs.error}</Alert>}
          {jobs.data && jobs.data.items.length === 0 && <p className="text-muted">No published jobs available.</p>}
          {jobs.data && jobs.data.items.length > 0 && (
            <div className="field">
              <label className="field-label" htmlFor="interview-job">Job</label>
              <select id="interview-job" className="select" value={jobId ?? ""} onChange={(e) => setJobId(Number(e.target.value) || null)}>
                <option value="">Select a job…</option>
                {jobs.data.items.map((job) => (
                  <option key={job.id} value={job.id}>
                    {job.job_title} · {job.company_name ?? "Unknown company"}{job.match_score !== null ? ` (${Math.round(job.match_score)}% match)` : ""}
                  </option>
                ))}
              </select>
            </div>
          )}
          {error && <div style={{ marginTop: 12 }}><Alert tone="error">{error}</Alert></div>}
          <p className="text-xs text-muted" style={{ marginTop: 12 }}>{AI_PRIVACY_NOTE}</p>
        </Modal>
      )}
    </div>
  );
}
