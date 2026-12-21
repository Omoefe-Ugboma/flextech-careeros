import { useState } from "react";

import ConsentHistory from "../components/consent/ConsentHistory";
import { Alert, Badge, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import {
  availableDecisions,
  CANDIDATE_VIEW,
  consentErrorMessage,
  DECISION_LABEL,
  decideAccess,
  myAccessRequests,
  type CandidateAccessRequest,
  type Decision,
} from "../lib/consentApi";
import { myConsentHistory } from "../lib/consentHistory";
import { formatDate } from "../lib/format";
import { useAsync } from "../lib/useAsync";

// Candidates decide which organisations may see their profile and
// approved CVs. Nothing is shared until the candidate says yes, and
// sharing can be stopped at any time.

export default function SharingPage() {
  const toast = useToast();
  const requests = useAsync((signal) => myAccessRequests(signal), [], "Could not load your sharing requests.");
  const [confirming, setConfirming] = useState<{ request: CandidateAccessRequest; decision: Decision } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function decide() {
    if (!confirming) return;
    setBusy(true);
    setError("");
    try {
      await decideAccess(confirming.request.id, confirming.decision);
      const name = confirming.request.organization_name;
      toast.show(
        confirming.decision === "granted" ? `${name} can now see your profile and approved CVs.`
          : confirming.decision === "rejected" ? `You declined ${name}'s request.`
          : `${name} can no longer see your profile.`,
        "success",
      );
      setConfirming(null);
      await requests.reload();
    } catch (err) {
      setError(consentErrorMessage(err, "That did not work. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  if (requests.status === "loading" && !requests.data) return <PageSkeleton />;

  const items = requests.data ?? [];
  const waiting = items.filter((r) => r.access_status === "pending").length;

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Privacy"
        title="Profile sharing"
        description="Organisations on CareerOS can ask to see your profile. They see nothing until you agree, and you can stop sharing at any time."
      />

      {!requests.data && requests.error && (
        <Alert tone="error" title="Requests unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void requests.reload()}>Try again</button>}>
          {requests.error}
        </Alert>
      )}

      {requests.data && (
        <Card
          title="Requests from organisations"
          description={waiting > 0 ? `${waiting} waiting for your decision.` : undefined}
          bodyClassName={items.length ? "" : "card-body"}
        >
          {items.length === 0 ? (
            <EmptyState icon="lock" title="No requests yet">
              When an organisation asks to see your profile, the request appears here for you to accept or decline.
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>Organisation</th><th>Status</th><th>Requested</th><th aria-label="Actions" /></tr>
                </thead>
                <tbody>
                  {items.map((r) => {
                    const view = CANDIDATE_VIEW[r.access_status];
                    return (
                      <tr key={r.id}>
                        <td className="text-strong">{r.organization_name}</td>
                        <td>
                          <Badge tone={view.tone}>{view.label}</Badge>
                          {r.access_status === "granted" && r.granted_at && <div className="text-xs text-muted">since {formatDate(r.granted_at)}</div>}
                        </td>
                        <td className="text-sm">{formatDate(r.requested_at)}</td>
                        <td style={{ textAlign: "right" }}>
                          <div className="row" style={{ justifyContent: "flex-end", flexWrap: "wrap" }}>
                            {availableDecisions(r.access_status).map((decision) => (
                              <Button
                                key={decision}
                                size="sm"
                                variant={decision === "granted" ? "primary" : "secondary"}
                                onClick={() => { setError(""); setConfirming({ request: r, decision }); }}
                              >
                                {DECISION_LABEL[decision]}
                              </Button>
                            ))}
                          </div>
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

      <ConsentHistory
        title="History"
        description="Every request, decision and view of your shared profile. Organisations are named; their staff are not."
        load={myConsentHistory}
        deps={[requests.data]}
        describe={(e) => (
          <>
            <span className="text-strong">{e.organization_name}</span>
            <span className="text-muted"> · by {e.actor_label}</span>
          </>
        )}
        emptyText="When an organisation asks for, receives or views your profile, it is recorded here."
      />

      <Card title="What an organisation sees when you share">
        <ul className="list text-sm">
          <li className="list-item">Your name, email, phone, location, headline and summary from your profile.</li>
          <li className="list-item">The details you approved from your CVs: skills, experience and education. Never a CV you have not reviewed.</li>
          <li className="list-item">Nothing about your job applications, saved jobs or interview preparation.</li>
        </ul>
      </Card>

      {confirming && (
        <Modal
          title={`${DECISION_LABEL[confirming.decision]}: ${confirming.request.organization_name}`}
          description={
            confirming.decision === "granted"
              ? "They will be able to see your profile and the CV details you have approved, until you stop sharing."
              : confirming.decision === "rejected"
              ? "They will not see your profile. They can ask again later."
              : "They will lose access straight away. They can ask again later."
          }
          onClose={() => !busy && setConfirming(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirming(null)} disabled={busy}>Cancel</Button>
              <Button variant={confirming.decision === "revoked" ? "danger-solid" : "primary"} loading={busy} onClick={() => void decide()}>
                {DECISION_LABEL[confirming.decision]}
              </Button>
            </>
          }
        >
          {error && <Alert tone="error">{error}</Alert>}
        </Modal>
      )}
    </div>
  );
}
