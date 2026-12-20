import { useCallback, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import JobMatchResults from "../components/jobs/JobMatchResults";
import EvidenceList from "../components/rag/EvidenceList";
import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, PageSkeleton, ScoreRing, SourceBadge } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { listApplications } from "../lib/applicationsApi";
import { assistantErrorMessage, myJobEvidence, type JobEvidence } from "../lib/assistantApi";
import { createInterview, errorMessage, getJob, listInterviews } from "../lib/careerApi";
import { formatDate, titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import { useJobActions } from "../lib/useJobActions";
import "../components/jobs/JobMatchResults.css";

function Section({ title, items, empty }: { title: string; items: string[]; empty: string }) {
  return (
    <div>
      <h3 style={{ marginBottom: 8 }}>{title}</h3>
      {items.length === 0 ? (
        <p className="text-sm text-muted">{empty}</p>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
          {items.map((item) => <li key={item} className="text-secondary">{item}</li>)}
        </ul>
      )}
    </div>
  );
}

export default function JobDetailPage() {
  const { jobId } = useParams();
  const id = Number(jobId);
  const navigate = useNavigate();
  const toast = useToast();
  const onMessage = useCallback((message: string, tone: "success" | "error" = "success") => toast.show(message, tone), [toast]);
  const actions = useJobActions(onMessage);
  const [preparingInterview, setPreparingInterview] = useState(false);
  const [evidence, setEvidence] = useState<JobEvidence | null>(null);
  const [evidenceBusy, setEvidenceBusy] = useState(false);
  const [evidenceError, setEvidenceError] = useState("");

  const state = useAsync(
    async (signal) => {
      const [job, applications, interviews] = await Promise.all([
        getJob(id, signal),
        listApplications(signal).catch(() => []),
        listInterviews(signal).catch(() => []),
      ]);
      return {
        job,
        application: applications.find((a) => a.job_description_id === id && a.status !== "withdrawn") ?? null,
        interview: interviews.find((p) => p.job_description_id === id) ?? null,
      };
    },
    [id],
    "This job could not be loaded.",
  );

  if (state.status === "loading" && !state.data) return <PageSkeleton />;
  if (!state.data) {
    return (
      <div className="stack">
        <Link to="/jobs" className="row text-sm" style={{ gap: 6 }}><Icon name="arrowLeft" size={14} /> Back to jobs</Link>
        <Alert tone="error" title="Job unavailable">{state.error} It may have been archived or unpublished.</Alert>
      </div>
    );
  }

  const { job, application, interview } = state.data;
  const data = job.extracted_data;
  const match = actions.matches[job.id] ?? null;
  const score = match?.match_score ?? job.match_score;
  const busy = actions.busy?.jobId === job.id ? actions.busy.action : null;
  const keywords = Array.from(new Set([...(data?.required_skills ?? []), ...(data?.preferred_skills ?? [])]));

  async function toggleSave() {
    const saved = await actions.toggleSave(job.id, !job.is_saved);
    state.setData((d) => ({ ...d, job: { ...d.job, is_saved: saved } }));
  }

  async function prepareInterview() {
    setPreparingInterview(true);
    try {
      const prep = await createInterview(job.id);
      toast.show("Interview questions prepared from your CV and this job.");
      navigate(`/interviews/${prep.id}`);
    } catch (err) {
      toast.show(errorMessage(err, "Could not prepare interview questions."), "error");
    } finally {
      setPreparingInterview(false);
    }
  }

  async function findEvidence() {
    setEvidenceBusy(true);
    setEvidenceError("");
    try {
      setEvidence(await myJobEvidence(job.id));
    } catch (err) {
      setEvidenceError(assistantErrorMessage(err, "Evidence could not be found right now. Please try again."));
    } finally {
      setEvidenceBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <Link to="/jobs" className="row text-sm" style={{ gap: 6 }}><Icon name="arrowLeft" size={14} /> Back to jobs</Link>

      <div className="card card-body">
        <div className="row" style={{ alignItems: "flex-start", gap: 16, flexWrap: "wrap" }}>
          <span className="avatar" style={{ borderRadius: 12, width: 56, height: 56, background: "var(--navy-900)", color: "#fff", fontSize: 18 }}>
            {(job.company_name ?? job.job_title).slice(0, 2).toUpperCase()}
          </span>
          <div style={{ flex: 1, minWidth: 240 }}>
            <h1>{job.job_title}</h1>
            <p className="text-secondary" style={{ marginTop: 4 }}>{job.company_name ?? "Company not specified"}</p>
            <div className="row-wrap" style={{ marginTop: 12 }}>
              <SourceBadge source={job.source} />
              {job.seniority && <Badge>{titleCase(job.seniority)}</Badge>}
              {(job.employment_type ?? data?.employment_type) && <Badge>{titleCase(job.employment_type ?? data?.employment_type ?? "")}</Badge>}
              <span className="row text-sm text-secondary" style={{ gap: 5 }}><Icon name="mapPin" size={14} />{job.location ?? "Location not specified"}</span>
              <span className="row text-sm text-secondary" style={{ gap: 5 }}><Icon name="clock" size={14} />Posted {formatDate(job.created_at)}</span>
            </div>
          </div>
          <div className="row-wrap">
            <Button variant="secondary" icon="bookmark" loading={busy === "save"} onClick={() => void toggleSave()}>
              {job.is_saved ? "Saved" : "Save job"}
            </Button>
            {application ? (
              <Link to={`/applications/${application.id}`} className="btn"><Icon name="send" size={16} /> Open application</Link>
            ) : (
              <Button icon="sparkles" loading={busy === "prepare"} disabled={!actions.activeCV || actions.busy !== null} onClick={() => void actions.prepare(job.id)}>
                Prepare application
              </Button>
            )}
          </div>
        </div>
        {job.source === "synthetic" && (
          <div style={{ marginTop: 16 }}>
            <Alert tone="warning">This is a synthetic development fixture, not a real vacancy. It exists to demonstrate CareerOS.</Alert>
          </div>
        )}
      </div>

      <div className="grid-main-side">
        <div className="stack-lg">
          <Card title="Job intelligence" description="Structured by AI from the original description. Missing information is shown as not stated, never guessed.">
            {!data ? (
              <p className="text-muted">No structured extraction is available for this job.</p>
            ) : (
              <div className="stack-lg">
                <div className="grid-2">
                  <div>
                    <div className="stat-label" style={{ marginBottom: 8 }}>Required skills</div>
                    <div className="row-wrap">
                      {data.required_skills.length ? data.required_skills.map((s) => <span key={s} className="chip">{s}</span>) : <span className="text-sm text-muted">Not stated</span>}
                    </div>
                  </div>
                  <div>
                    <div className="stat-label" style={{ marginBottom: 8 }}>Preferred skills</div>
                    <div className="row-wrap">
                      {data.preferred_skills.length ? data.preferred_skills.map((s) => <span key={s} className="chip chip-soft">{s}</span>) : <span className="text-sm text-muted">Not stated</span>}
                    </div>
                  </div>
                </div>
                <dl className="kv">
                  <dt>Experience</dt>
                  <dd>{data.experience_requirement ?? <span className="text-muted">Not stated</span>}</dd>
                  <dt>Employment type</dt>
                  <dd>{data.employment_type ? titleCase(data.employment_type) : <span className="text-muted">Not stated</span>}</dd>
                  <dt>Seniority</dt>
                  <dd>{job.seniority ? `${titleCase(job.seniority)} (from the job title)` : <span className="text-muted">Not stated in the title</span>}</dd>
                  <dt>Location</dt>
                  <dd>{job.location ?? <span className="text-muted">Not stated</span>}</dd>
                </dl>
                <Section title="Responsibilities" items={data.responsibilities} empty="Not stated in the description." />
                <Section title="Qualifications" items={data.qualifications} empty="No qualification requirements stated." />
                {keywords.length > 0 && (
                  <div>
                    <h3 style={{ marginBottom: 8 }}>Keywords to evidence in your CV</h3>
                    <div className="row-wrap">{keywords.map((k) => <Badge key={k} tone="blue">{k}</Badge>)}</div>
                  </div>
                )}
              </div>
            )}
          </Card>

          <Card title="Original job description" description="Preserved exactly as published.">
            <p className="pre-wrap text-secondary" style={{ lineHeight: 1.65 }}>{job.original_description}</p>
          </Card>
        </div>

        <div className="stack-lg">
          <Card title="Your match">
            <div className="stack">
              <div className="row" style={{ gap: 16 }}>
                <ScoreRing value={score ?? null} size={72} stroke={6} />
                <div>
                  <div className="text-strong">{score !== null && score !== undefined ? "Explainable match score" : "Not matched yet"}</div>
                  <p className="text-sm text-muted">Skills, experience and qualifications compared with evidence from your active CV.</p>
                </div>
              </div>
              {!actions.activeCV && actions.ready && (
                <Alert tone="info">Approve and activate a CV to run a match. <Link to="/cv">Go to CV documents</Link></Alert>
              )}
              <Button variant="secondary" loading={busy === "match"} disabled={!actions.activeCV || actions.busy !== null} onClick={() => void actions.match(job.id, job.job_title)}>
                {score !== null && score !== undefined ? "Run match again" : "Match my CV"}
              </Button>
            </div>
          </Card>

          <Card title="Evidence in your CV">
            <div className="stack-sm">
              <p className="text-sm text-secondary">Each requirement of this job, with the parts of your approved CV that relate to it, or none.</p>
              <Button variant="secondary" icon="search" loading={evidenceBusy} disabled={!actions.activeCV} onClick={() => void findEvidence()}>
                {evidence ? "Check again" : "Find evidence"}
              </Button>
              <Link to={`/assistant?job=${job.id}`} className="btn btn-ghost"><Icon name="chat" size={16} /> Ask about this job</Link>
              <p className="text-xs text-muted">Uses AI to compare meaning. Your contact details are never sent.</p>
            </div>
          </Card>

          <Card title="Interview preparation">
            <div className="stack-sm">
              <p className="text-sm text-secondary">Likely questions for this role, with answer structures and the parts of your CV you can draw on.</p>
              {interview ? (
                <Link to={`/interviews/${interview.id}`} className="btn btn-secondary">Open preparation ({interview.ready_count}/{interview.question_count} ready)</Link>
              ) : (
                <Button variant="secondary" icon="chat" loading={preparingInterview} disabled={!actions.activeCV} onClick={() => void prepareInterview()}>
                  {preparingInterview ? "Preparing questions…" : "Prepare for interview"}
                </Button>
              )}
              <p className="text-xs text-muted">Uses AI. Your contact details are never sent.</p>
            </div>
          </Card>
        </div>
      </div>

      {(evidence || evidenceError) && (
        <Card title="Evidence in your CV" description="Quoted from your approved CV. Nothing here is generated.">
          {evidenceError ? <Alert tone="error">{evidenceError}</Alert> : evidence && <EvidenceList evidence={evidence} />}
        </Card>
      )}

      {match && (
        <Card title="Match breakdown" description="Why you match, or don't: each criterion with the evidence found in your CV.">
          <JobMatchResults match={match} usesActiveCV={actions.activeCV?.id === match.cv_document_id} />
        </Card>
      )}
    </div>
  );
}
