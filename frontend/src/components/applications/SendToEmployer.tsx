import { useState } from "react";

import { errorMessage } from "../../lib/careerApi";
import { sendingStatus, sendToEmployer, STAGE_VIEW } from "../../lib/employerApplications";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import type { ApplicationRead } from "../../types/application";
import { Alert, Badge, Button, Card, Modal } from "../ui/primitives";

// Sends an approved application to the employer that posted the job. The
// candidate sees what will be shared, and with whom, before it happens.

export default function SendToEmployer({ application, onSent }: { application: ApplicationRead; onSent: () => void }) {
  const status = useAsync((signal) => sendingStatus(application.id, signal), [application.id, application.updated_at],
    "Could not check whether this application can be sent.");
  const [confirming, setConfirming] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const employer = application.job.company_name || "the employer";
  const sent = status.data?.sent;

  async function send() {
    setSending(true);
    setError("");
    try {
      const next = await sendToEmployer(application.id, application.content_version);
      status.setData(() => next);
      setConfirming(false);
      onSent();
    } catch (err) {
      setError(errorMessage(err, "We could not send it. Please try again."));
      void status.reload();
    } finally {
      setSending(false);
    }
  }

  return (
    <div style={{ marginTop: 24 }}>
      <Card
        title="Send to the employer"
        description={sent ? undefined : `Share this approved application with ${employer} through CareerOS.`}
        actions={sent && !sent.withdrawn_at ? <Badge tone={STAGE_VIEW[sent.stage].tone} dot>{STAGE_VIEW[sent.stage].label}</Badge> : undefined}
      >
        <div className="stack">
          {status.status === "loading" && !status.data && <p className="text-sm text-muted" style={{ margin: 0 }}>Checking…</p>}
          {status.error && <Alert tone="error">{status.error}</Alert>}
          {status.data && !sent && status.data.can_send && (
            <div><Button icon="send" onClick={() => { setError(""); setConfirming(true); }}>Send application</Button></div>
          )}
          {status.data && !sent && !status.data.can_send && <Alert tone="info">{status.data.reason}</Alert>}
          {sent && (
            <>
              <p className="text-sm" style={{ margin: 0 }}>
                {sent.withdrawn_at
                  ? `You withdrew it on ${formatDate(sent.withdrawn_at)}. ${employer} can no longer see it.`
                  : `Version ${sent.content_version} was sent to ${employer} on ${formatDate(sent.submitted_at)}. Later edits are not sent. To stop sharing it, withdraw this application.`}
              </p>
              <ol className="timeline" aria-label="Employer progress">
                {sent.history.map((item) => (
                  <li key={`${item.kind}-${item.occurred_at}`}>
                    <span className="timeline-dot" aria-hidden="true" />
                    <div className="row-between">
                      <span className="text-strong">
                        {item.kind === "submitted" ? "Sent by you" : item.kind === "withdrawn" ? "Withdrawn by you" : item.stage ? STAGE_VIEW[item.stage].candidate : "Updated"}
                      </span>
                      <span className="text-xs text-muted">{formatDate(item.occurred_at)}</span>
                    </div>
                  </li>
                ))}
              </ol>
            </>
          )}
        </div>
      </Card>
      {confirming && (
        <Modal
          title={`Send this application to ${employer}?`}
          onClose={() => setConfirming(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setConfirming(false)}>Cancel</Button>
              <Button loading={sending} onClick={() => void send()}>Send application</Button>
            </>
          }
        >
          <div className="stack text-sm">
            <p style={{ margin: 0 }}>Administrators and recruiters of {employer} will see:</p>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              <li>your name, email address, phone number, location and headline from your profile;</li>
              <li>the cover letter and fit points you approved (version {application.content_version});</li>
              <li>the skills, experience, education and other entries of the approved CV it was prepared from, not the CV file.</li>
            </ul>
            <p style={{ margin: 0 }}>You can withdraw it at any time, and they stop seeing it at once. They may already have copied what they read.</p>
            {error && <Alert tone="error">{error}</Alert>}
          </div>
        </Modal>
      )}
    </div>
  );
}
