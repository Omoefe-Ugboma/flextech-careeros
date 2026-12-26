import { useState } from "react";

import { Alert, Badge, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton, Spinner } from "../components/ui/primitives";
import { useWorkspace } from "../context/workspace-context";
import { errorMessage } from "../lib/careerApi";
import { cvSummary } from "../lib/consentApi";
import {
  addNote,
  changeStage,
  PAGE_SIZE,
  receivedApplication,
  receivedApplications,
  STAGE_VIEW,
  STAGES,
  type ReceivedDetail,
  type Stage,
} from "../lib/employerApplications";
import { listOrganizationJobs } from "../lib/employerJobs";
import { formatDate } from "../lib/format";
import { useAsync } from "../lib/useAsync";

// The recruitment pipeline: applications candidates sent to the
// organisation. The server shows only this organisation's, and stops
// showing one as soon as its candidate withdraws it.

export default function EmployerApplicationsPage() {
  const { roles } = useWorkspace();
  const organizations = [...(roles?.adminOrganizations ?? []), ...(roles?.recruiterOrganizations ?? [])];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const organization = organizations.find((o) => o.id === selectedId) ?? organizations[0];

  if (!roles) return <PageSkeleton />;
  if (!organization) {
    return (
      <Card>
        <EmptyState icon="building" title="No organisation">Applications are available once your organisation has been approved.</EmptyState>
      </Card>
    );
  }
  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow={organization.name}
        title="Applications"
        description="Applications candidates sent for your jobs. Move each one along as you decide; the candidate sees the stage, not your notes."
        actions={
          organizations.length > 1 ? (
            <label className="row text-sm">
              Organisation
              <select className="select" value={organization.id} onChange={(e) => setSelectedId(Number(e.target.value))}>
                {organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            </label>
          ) : undefined
        }
      />
      <Pipeline key={organization.id} organizationId={organization.id} />
    </div>
  );
}

function Pipeline({ organizationId }: { organizationId: number }) {
  const [stage, setStage] = useState<Stage | "">("");
  const [jobId, setJobId] = useState<number | "">("");
  const [offset, setOffset] = useState(0);
  const [openId, setOpenId] = useState<number | null>(null);
  const jobs = useAsync((signal) => listOrganizationJobs(organizationId, signal), [organizationId], "Your jobs could not be loaded.");
  const list = useAsync(
    (signal) => receivedApplications(organizationId, { stage: stage || undefined, job_id: jobId || undefined, offset }, signal),
    [organizationId, stage, jobId, offset],
    "Could not load the applications.",
  );
  if (list.status === "loading" && !list.data) return <PageSkeleton />;
  const data = list.data;

  return (
    <>
      <div className="row-wrap" role="group" aria-label="Stage" style={{ gap: 8 }}>
        <Button size="sm" variant={stage === "" ? "primary" : "secondary"} aria-pressed={stage === ""} onClick={() => { setStage(""); setOffset(0); }}>All</Button>
        {STAGES.map((s) => (
          <Button key={s} size="sm" variant={stage === s ? "primary" : "secondary"} aria-pressed={stage === s} onClick={() => { setStage(s); setOffset(0); }}>
            {STAGE_VIEW[s].label} ({data?.counts[s] ?? 0})
          </Button>
        ))}
      </div>
      <div className="field" style={{ maxWidth: 360 }}>
        <label className="field-label" htmlFor="pipeline-job">Job</label>
        <select id="pipeline-job" className="select" value={jobId} onChange={(e) => { setJobId(e.target.value ? Number(e.target.value) : ""); setOffset(0); }}>
          <option value="">All jobs</option>
          {(jobs.data ?? []).map((j) => <option key={j.id} value={j.id}>{j.job_title}</option>)}
        </select>
      </div>
      {list.error && (
        <Alert tone="error" action={<Button size="sm" variant="secondary" onClick={() => void list.reload()}>Try again</Button>}>{list.error}</Alert>
      )}
      {data && (
        <Card bodyClassName={data.items.length ? "" : "card-body"}>
          {data.items.length === 0 ? (
            <EmptyState icon="inbox" title={stage || jobId ? "None match" : "No applications yet"}>
              {stage || jobId ? "Choose another stage or job." : "Applications appear here when candidates send them for your published jobs."}
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Candidate</th><th>Job</th><th>Stage</th><th>Received</th><th aria-label="Actions" /></tr></thead>
                <tbody>
                  {data.items.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <div className="text-strong">{a.candidate_name}</div>
                        {a.candidate_headline && <div className="text-xs text-muted">{a.candidate_headline}</div>}
                      </td>
                      <td className="text-sm">{a.job_title}</td>
                      <td><Badge tone={STAGE_VIEW[a.stage].tone}>{STAGE_VIEW[a.stage].label}</Badge></td>
                      <td className="text-sm">{formatDate(a.submitted_at)}</td>
                      <td style={{ textAlign: "right" }}>
                        <Button size="sm" variant="secondary" aria-label={`Open ${a.candidate_name}'s application for ${a.job_title}`} onClick={() => setOpenId(a.id)}>Open</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      {data && data.total > PAGE_SIZE && (
        <div className="row-between">
          <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Newer</Button>
          <span className="text-sm text-muted">{offset + 1}–{Math.min(offset + PAGE_SIZE, data.total)} of {data.total}</span>
          <Button size="sm" variant="secondary" disabled={offset + PAGE_SIZE >= data.total} onClick={() => setOffset(offset + PAGE_SIZE)}>Older</Button>
        </div>
      )}
      {openId !== null && (
        <Received organizationId={organizationId} id={openId} onClose={() => setOpenId(null)} onChanged={() => void list.reload()} />
      )}
    </>
  );
}

function Received({ organizationId, id, onClose, onChanged }: { organizationId: number; id: number; onClose: () => void; onChanged: () => void }) {
  const detail = useAsync((signal) => receivedApplication(organizationId, id, signal), [organizationId, id],
    "This application is not available. The candidate may have withdrawn it.");
  const data = detail.data;
  return (
    <Modal title={data?.candidate_name ?? "Application"} description={data?.job_title} onClose={onClose} wide footer={<Button variant="secondary" onClick={onClose}>Close</Button>}>
      {detail.status === "loading" && !data && <Spinner label="Loading application" />}
      {detail.error && <Alert tone="error">{detail.error}</Alert>}
      {data && (
        <div className="stack">
          <Decision organizationId={organizationId} data={data} onSaved={(next) => { detail.setData(() => next); onChanged(); }} />
          <dl className="text-sm" style={{ display: "grid", gridTemplateColumns: "max-content minmax(0, 1fr)", gap: "4px 16px", margin: 0, overflowWrap: "anywhere" }}>
            <dt className="text-muted">Email</dt><dd style={{ margin: 0 }}>{data.email}</dd>
            {data.phone && (<><dt className="text-muted">Phone</dt><dd style={{ margin: 0 }}>{data.phone}</dd></>)}
            {data.location && (<><dt className="text-muted">Location</dt><dd style={{ margin: 0 }}>{data.location}</dd></>)}
          </dl>
          <Card title="Cover letter"><p className="text-sm pre-wrap" style={{ margin: 0 }}>{data.cover_letter}</p></Card>
          {data.fit_points.length > 0 && (
            <Card title="Fit points" description="Approved by the candidate, each based on their CV.">
              <ul className="text-sm" style={{ margin: 0, paddingLeft: 18 }}>{data.fit_points.map((p) => <li key={p}>{p}</li>)}</ul>
            </Card>
          )}
          <CvEntries cv={data.cv} />
          <Card title="Activity" description="Notes are not shown to the candidate in CareerOS, but are included if they ask for their data.">
            <ol className="timeline">
              {data.events.map((e) => (
                <li key={`${e.kind}-${e.occurred_at}`}>
                  <span className="timeline-dot" aria-hidden="true" />
                  <div className="row-between">
                    <span className="text-strong">{e.kind === "submitted" ? "Received" : e.kind === "note" ? "Note" : e.stage ? `Moved to ${STAGE_VIEW[e.stage].label}` : "Updated"}</span>
                    <span className="text-xs text-muted">{e.actor && `${e.actor} · `}{formatDate(e.occurred_at)}</span>
                  </div>
                  {e.note && <p className="text-sm text-secondary pre-wrap" style={{ marginTop: 4 }}>{e.note}</p>}
                </li>
              ))}
            </ol>
          </Card>
        </div>
      )}
    </Modal>
  );
}

function Decision({ organizationId, data, onSaved }: { organizationId: number; data: ReceivedDetail; onSaved: (next: ReceivedDetail) => void }) {
  const [stage, setStage] = useState<Stage>(data.stage);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const moving = stage !== data.stage;

  async function save() {
    setSaving(true);
    setError("");
    try {
      const next = moving
        ? await changeStage(organizationId, data.id, data.stage, stage, note)
        : await addNote(organizationId, data.id, note);
      setNote("");
      onSaved(next);
    } catch (err) {
      setError(errorMessage(err, "Your change was not saved. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card title="Decision">
      <form className="stack" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="field">
          <label className="field-label" htmlFor="received-stage">Stage</label>
          <select id="received-stage" className="select" value={stage} onChange={(e) => setStage(e.target.value as Stage)}>
            {STAGES.map((s) => <option key={s} value={s}>{STAGE_VIEW[s].label}</option>)}
          </select>
          <span className="field-hint">The candidate sees the stage as soon as you save. No email is sent.</span>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="received-note">Note for your team {moving ? "(optional)" : ""}</label>
          <textarea id="received-note" className="textarea" rows={2} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        {error && <Alert tone="error">{error}</Alert>}
        <div><Button type="submit" loading={saving} disabled={!moving && note.trim() === ""}>{moving ? `Move to ${STAGE_VIEW[stage].label}` : "Add note"}</Button></div>
      </form>
    </Card>
  );
}

function CvEntries({ cv }: { cv: Record<string, unknown> }) {
  const summary = cvSummary(cv);
  return (
    <Card title="From the approved CV">
      <div className="stack text-sm">
        {summary.skills.length > 0 && <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{summary.skills.map((s) => <Badge key={s}>{s}</Badge>)}</div>}
        <ul className="list">
          {summary.experience.map((e) => (
            <li key={`${e.title}-${e.company}-${e.dates}`} className="list-item">{[e.title, e.company].filter(Boolean).join(" · ")}{e.dates && <span className="text-muted"> ({e.dates})</span>}</li>
          ))}
          {summary.education.map((e) => (
            <li key={`${e.qualification}-${e.institution}`} className="list-item">{[e.qualification, e.field, e.institution].filter(Boolean).join(", ")}</li>
          ))}
        </ul>
      </div>
    </Card>
  );
}
