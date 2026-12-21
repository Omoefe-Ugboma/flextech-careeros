import { useState } from "react";

import ConsentHistory from "../../components/consent/ConsentHistory";
import { Alert, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../../components/ui/primitives";
import { AUDIT_ACTIONS, auditActionLabel, auditActor, auditDetails, listAuditEvents, type AuditEvent } from "../../lib/adminApi";
import { platformConsentEvents } from "../../lib/consentHistory";
import { useAsync } from "../../lib/useAsync";

const PAGE_SIZE = 50;

// The append-only audit trail, newest first. Older entries load on
// request (paged by id, so new events never shift the pages).
export default function AdminAuditPage() {
  const [action, setAction] = useState("");
  const [older, setOlder] = useState<AuditEvent[]>([]);
  const [nextBefore, setNextBefore] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");

  const state = useAsync(
    async (signal) => {
      const page = await listAuditEvents({ action: action || undefined, limit: PAGE_SIZE }, signal);
      if (signal.aborted) return page.events;
      setOlder([]);
      setMoreError("");
      setNextBefore(page.next_before_id);
      return page.events;
    },
    [action],
    "Could not load the audit log.",
  );

  async function loadMore() {
    if (nextBefore === null) return;
    setLoadingMore(true);
    setMoreError("");
    try {
      const page = await listAuditEvents({ action: action || undefined, before_id: nextBefore, limit: PAGE_SIZE });
      setOlder((current) => [...current, ...page.events]);
      setNextBefore(page.next_before_id);
    } catch {
      setMoreError("Could not load older entries. Please try again.");
    } finally {
      setLoadingMore(false);
    }
  }

  const events = state.data ? [...state.data, ...older] : [];

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Platform administration"
        title="Audit log"
        description="Every invitation, membership, organisation and account decision. Entries cannot be changed or deleted."
      />
      <div className="field" style={{ maxWidth: 360, margin: 0 }}>
        <label className="field-label" htmlFor="audit-action">Event type</label>
        <select id="audit-action" className="select" value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">All events</option>
          {Object.entries(AUDIT_ACTIONS).map(([key, label]) => (
            <option key={key} value={key}>{label}</option>
          ))}
        </select>
      </div>

      {state.status === "loading" && !state.data ? (
        <PageSkeleton />
      ) : !state.data ? (
        <Alert tone="error" title="Audit log unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
          {state.error}
        </Alert>
      ) : events.length === 0 ? (
        <Card><EmptyState icon="layers" title="No entries">Nothing has been recorded{action ? " for this event type" : ""} yet.</EmptyState></Card>
      ) : (
        <Card bodyClassName="" footer={
          nextBefore !== null || moreError ? (
            <div className="row-between">
              {moreError ? <span className="text-sm" role="alert">{moreError}</span> : <span />}
              {nextBefore !== null && <Button variant="secondary" size="sm" loading={loadingMore} onClick={() => void loadMore()}>Load older entries</Button>}
            </div>
          ) : undefined
        }>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>When</th><th>Event</th><th>By</th><th>Affected</th><th>Details</th></tr>
              </thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id}>
                    <td className="text-sm" style={{ whiteSpace: "nowrap" }}>{new Date(e.created_at).toLocaleString()}</td>
                    <td className="text-strong text-sm">{auditActionLabel(e.action)}</td>
                    <td className="text-sm">{auditActor(e)}</td>
                    <td className="text-sm">
                      {e.organization_name && <div>{e.organization_name}</div>}
                      {e.subject_email && <div>{e.subject_email}</div>}
                      {!e.organization_name && !e.subject_email && <span className="text-muted">—</span>}
                    </td>
                    <td className="text-xs">
                      {auditDetails(e).map(([key, value]) => (
                        <div key={key}><span className="text-muted">{key}:</span> {value}</div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <ConsentHistory
        title="Candidate consent events"
        description="Requests, decisions and views of shared candidate data across organisations. Identifiers only: no candidate names."
        load={(query, signal) => platformConsentEvents(query, signal)}
        describe={(e) => (
          <>
            <span className="text-strong">{e.organization_name}</span>
            <span className="text-muted"> · candidate #{e.candidate_id} · by user #{e.actor_user_id}</span>
          </>
        )}
        emptyText="No organisation has asked a candidate to share yet."
      />
    </div>
  );
}
