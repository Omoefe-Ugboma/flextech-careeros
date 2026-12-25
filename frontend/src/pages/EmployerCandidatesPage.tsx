import { useState, type FormEvent } from "react";

import ConsentHistory from "../components/consent/ConsentHistory";
import EvidenceList from "../components/rag/EvidenceList";
import { Alert, Badge, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton, Spinner } from "../components/ui/primitives";
import { useWorkspace } from "../context/workspace-context";
import {
  consentErrorMessage,
  cvSummary,
  ORGANIZATION_VIEW,
  organizationAccessRequests,
  requestAccessByEmail,
  sharedCandidate,
} from "../lib/consentApi";
import { assistantErrorMessage, sharedCandidateEvidence, type JobEvidence } from "../lib/assistantApi";
import { listOrganizationJobs } from "../lib/employerJobs";
import { organizationConsentHistory } from "../lib/consentHistory";
import { formatDate } from "../lib/format";
import { emailProblem } from "../lib/teamApi";
import { useAsync } from "../lib/useAsync";

// Recruiters and company admins ask candidates to share their profile,
// and see it only while the candidate agrees. The server enforces the
// candidate's decision on every request.

export default function EmployerCandidatesPage() {
  const { roles } = useWorkspace();
  const organizations = [...(roles?.adminOrganizations ?? []), ...(roles?.recruiterOrganizations ?? [])];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const organization = organizations.find((o) => o.id === selectedId) ?? organizations[0];

  if (!roles) return <PageSkeleton />;
  if (!organization) {
    return (
      <Card>
        <EmptyState icon="building" title="No organisation">
          Candidate access is available once your organisation has been approved.
        </EmptyState>
      </Card>
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow={organization.name}
        title="Candidates"
        description="Ask a candidate to share their CareerOS profile. You see it only after they agree, and only for as long as they keep sharing."
        actions={
          organizations.length > 1 ? (
            <label className="row text-sm">
              Organisation
              <select className="select" value={organization.id} onChange={(e) => setSelectedId(Number(e.target.value))}>
                {organizations.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}</option>
                ))}
              </select>
            </label>
          ) : undefined
        }
      />
      <Candidates key={organization.id} organizationId={organization.id} />
      {/* Company admins only: the server refuses recruiters (403). */}
      {organization.role === "company_admin" && (
        <ConsentHistory
          key={`history-${organization.id}`}
          title="Consent history"
          description="Requests, decisions and views for your organisation. A candidate is named only while they share with you."
          load={(query, signal) => organizationConsentHistory(organization.id, query, signal)}
          deps={[organization.id]}
          describe={(e) => (
            <>
              <span className="text-strong">{e.candidate_label}</span>
              <span className="text-muted"> · by {e.actor_label}</span>
            </>
          )}
          emptyText="Requests you send, candidates' decisions and your team's views of shared profiles appear here."
        />
      )}
    </div>
  );
}

function Candidates({ organizationId }: { organizationId: number }) {
  const requests = useAsync((signal) => organizationAccessRequests(organizationId, signal), [organizationId], "Could not load your requests.");
  const [email, setEmail] = useState("");
  const [formError, setFormError] = useState("");
  const [notice, setNotice] = useState("");
  const [sending, setSending] = useState(false);
  const [viewing, setViewing] = useState<number | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    const problem = emailProblem(email);
    if (problem) {
      setFormError(problem.replace("recruiter's", "candidate's"));
      return;
    }
    setFormError("");
    setSending(true);
    try {
      const sent = await requestAccessByEmail(organizationId, email);
      setNotice(sent.message);
      setEmail("");
      // The request is recorded just after the answer, so its speed says nothing.
      await new Promise((done) => setTimeout(done, 700));
      await requests.reload();
    } catch (err) {
      setFormError(consentErrorMessage(err, "We could not send the request. Please try again."));
    } finally {
      setSending(false);
    }
  }

  if (requests.status === "loading" && !requests.data) return <PageSkeleton />;
  const items = requests.data ?? [];

  return (
    <>
      <Card title="Ask a candidate to share" description="For privacy, we never say whether an address belongs to a CareerOS candidate.">
        <form onSubmit={submit} className="stack" noValidate>
          <div className="field">
            <label className="field-label" htmlFor="candidate-email">Candidate's email</label>
            <div className="row" style={{ flexWrap: "wrap" }}>
              <input
                id="candidate-email"
                className="input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="off"
                maxLength={254}
                placeholder="name@example.com"
                style={{ flex: "1 1 260px" }}
                aria-invalid={formError ? true : undefined}
                aria-describedby={formError ? "candidate-email-error" : undefined}
              />
              <Button type="submit" loading={sending} icon="send">Send request</Button>
            </div>
          </div>
          {formError && <Alert tone="error"><span id="candidate-email-error">{formError}</span></Alert>}
          {notice && <Alert tone="success">{notice}</Alert>}
        </form>
      </Card>

      {!requests.data ? (
        <Alert tone="error" title="Requests unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void requests.reload()}>Try again</button>}>
          {requests.error}
        </Alert>
      ) : (
        <Card title="Your organisation's requests" description="A candidate is named here only while they are sharing with you." bodyClassName={items.length ? "" : "card-body"}>
          {items.length === 0 ? (
            <EmptyState icon="user" title="No candidates yet">Requests that reach a candidate appear here.</EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>Candidate</th><th>Status</th><th>Requested</th><th>Requested by</th><th aria-label="Actions" /></tr>
                </thead>
                <tbody>
                  {items.map((r) => {
                    const view = ORGANIZATION_VIEW[r.access_status];
                    return (
                      <tr key={r.id}>
                        <td>
                          {r.candidate_name ? (
                            <>
                              <div className="text-strong">{r.candidate_name}</div>
                              {r.candidate_headline && <div className="text-xs text-muted">{r.candidate_headline}</div>}
                            </>
                          ) : (
                            <span className="text-muted">Not shared with you</span>
                          )}
                        </td>
                        <td><Badge tone={view.tone}>{view.label}</Badge></td>
                        <td className="text-sm">{formatDate(r.requested_at)}</td>
                        <td className="text-sm">{r.requested_by ?? "—"}</td>
                        <td style={{ textAlign: "right" }}>
                          {r.candidate_id !== null && (
                            <Button size="sm" variant="secondary" onClick={() => setViewing(r.candidate_id)}>View profile</Button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {viewing !== null && <SharedProfile organizationId={organizationId} candidateId={viewing} onClose={() => setViewing(null)} />}
    </>
  );
}

function SharedProfile({ organizationId, candidateId, onClose }: { organizationId: number; candidateId: number; onClose: () => void }) {
  const shared = useAsync((signal) => sharedCandidate(organizationId, candidateId, signal), [organizationId, candidateId],
    "This profile is not available. The candidate may have stopped sharing.");
  const profile = shared.data?.profile;

  return (
    <Modal title={profile?.full_name ?? "Candidate profile"} description={profile?.professional_headline ?? undefined} onClose={onClose} wide
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}>
      {shared.status === "loading" && <Spinner label="Loading profile" />}
      {shared.status === "error" && <Alert tone="error">{shared.error}</Alert>}
      {profile && shared.data && (
        <div className="stack">
          <dl className="text-sm" style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 16px", margin: 0 }}>
            <dt className="text-muted">Email</dt><dd style={{ margin: 0 }}>{profile.email}</dd>
            {profile.phone && (<><dt className="text-muted">Phone</dt><dd style={{ margin: 0 }}>{profile.phone}</dd></>)}
            {profile.location && (<><dt className="text-muted">Location</dt><dd style={{ margin: 0 }}>{profile.location}</dd></>)}
          </dl>
          {profile.professional_summary && <p className="text-sm" style={{ margin: 0 }}>{profile.professional_summary}</p>}
          {shared.data.cvs.length > 0 && <CompareWithJob organizationId={organizationId} candidateId={candidateId} />}
          {shared.data.cvs.length === 0 ? (
            <Alert tone="info">The candidate has no approved CV yet.</Alert>
          ) : (
            shared.data.cvs.map((cv) => {
              const summary = cvSummary(cv.approved_data);
              return (
                <Card key={cv.id} title={cv.original_filename} description={`Approved by the candidate on ${formatDate(cv.reviewed_at)}`}>
                  <div className="stack text-sm">
                    {summary.skills.length > 0 && (
                      <div>
                        <div className="text-strong">Skills</div>
                        <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{summary.skills.map((s) => <Badge key={s}>{s}</Badge>)}</div>
                      </div>
                    )}
                    {summary.experience.length > 0 && (
                      <div>
                        <div className="text-strong">Experience</div>
                        <ul className="list">
                          {summary.experience.map((e, i) => (
                            <li key={i} className="list-item">{[e.title, e.company].filter(Boolean).join(" · ")}{e.dates && <span className="text-muted"> ({e.dates})</span>}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {summary.education.length > 0 && (
                      <div>
                        <div className="text-strong">Education</div>
                        <ul className="list">
                          {summary.education.map((e, i) => (
                            <li key={i} className="list-item">{[e.qualification, e.field, e.institution].filter(Boolean).join(", ")}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </Card>
              );
            })
          )}
        </div>
      )}
    </Modal>
  );
}


function CompareWithJob({ organizationId, candidateId }: { organizationId: number; candidateId: number }) {
  const jobs = useAsync((signal) => listOrganizationJobs(organizationId, signal), [organizationId], "Your jobs could not be loaded.");
  const comparable = (jobs.data ?? []).filter((j) => j.processing_status === "processed" && j.visibility_status !== "archived");
  const [jobId, setJobId] = useState<number | null>(null);
  const [evidence, setEvidence] = useState<JobEvidence | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selected = jobId ?? comparable[0]?.id ?? null;

  async function compare() {
    if (selected === null) return;
    setBusy(true);
    setError("");
    setEvidence(null);
    try {
      setEvidence(await sharedCandidateEvidence(organizationId, candidateId, selected));
    } catch (err) {
      setError(assistantErrorMessage(err, "The comparison could not be made. The candidate may have stopped sharing."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Compare with one of your jobs" description="Evidence quoted from the candidate's approved CV for each requirement, matched by meaning.">
      <div className="stack">
        {jobs.status === "error" && <Alert tone="error">{jobs.error}</Alert>}
        {jobs.status !== "loading" && jobs.status !== "error" && comparable.length === 0 && (
          <p className="text-sm text-muted" style={{ margin: 0 }}>Your organisation has no processed jobs to compare with yet.</p>
        )}
        {comparable.length > 0 && (
          <div className="row-wrap" style={{ alignItems: "flex-end" }}>
            <div className="field" style={{ flex: 1, minWidth: 220 }}>
              <label className="field-label" htmlFor="compare-job">Job</label>
              <select id="compare-job" className="select" value={selected ?? ""} onChange={(e) => { setJobId(Number(e.target.value)); setEvidence(null); }}>
                {comparable.map((j) => <option key={j.id} value={j.id}>{j.job_title}</option>)}
              </select>
            </div>
            <Button variant="secondary" icon="search" loading={busy} onClick={() => void compare()}>Compare</Button>
          </div>
        )}
        {error && <Alert tone="error">{error}</Alert>}
        {evidence && <EvidenceList evidence={evidence} subject="their" />}
      </div>
    </Card>
  );
}
