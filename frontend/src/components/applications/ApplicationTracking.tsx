import { useState, type FormEvent } from "react";

import { completeFollowUp, addTrackingEvent, errorMessage, getTracking } from "../../lib/careerApi";
import { formatDate, todayISO } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import type { TrackingStage } from "../../types/career";
import Icon from "../ui/Icon";
import { Alert, Badge, Button } from "../ui/primitives";
import { useToast } from "../ui/toast-context";

const STAGE_INFO: Record<TrackingStage, { label: string; dot: string }> = {
  submitted: { label: "Submitted", dot: "" },
  interview: { label: "Interview", dot: "amber" },
  offer: { label: "Offer received", dot: "green" },
  rejected: { label: "Rejected", dot: "red" },
  note: { label: "Note", dot: "gray" },
};

// Which stages can be recorded next (the server enforces the same rules).
function nextStages(current: string | null, status: string): TrackingStage[] {
  if (status !== "approved") return ["note"];
  if (current === "offer" || current === "rejected") return ["note"];
  if (current === null) return ["submitted", "note"];
  if (current === "submitted") return ["interview", "offer", "rejected", "note"];
  return ["interview", "offer", "rejected", "note"];
}

export default function ApplicationTracking({ applicationId, status, sendingOn = false }: { applicationId: number; status: string; sendingOn?: boolean }) {
  const toast = useToast();
  const tracking = useAsync((signal) => getTracking(applicationId, signal), [applicationId, status], "Could not load the tracking timeline.");
  const [stage, setStage] = useState<TrackingStage>("note");
  const [occurredOn, setOccurredOn] = useState(todayISO());
  const [note, setNote] = useState("");
  const [followUp, setFollowUp] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  const current = tracking.data?.current_stage ?? null;
  const options = nextStages(current, status);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const summary = await addTrackingEvent(applicationId, {
        stage,
        occurred_on: occurredOn,
        note: note.trim() || null,
        follow_up_on: followUp || null,
      });
      tracking.setData(() => summary);
      setOpen(false);
      setNote("");
      setFollowUp("");
      toast.show(stage === "note" ? "Note added." : `${STAGE_INFO[stage].label} recorded.`);
    } catch (err) {
      setError(errorMessage(err, "Could not record this update."));
    } finally {
      setSaving(false);
    }
  }

  async function done(eventId: number) {
    try {
      const summary = await completeFollowUp(applicationId, eventId);
      tracking.setData(() => summary);
    } catch (err) {
      toast.show(errorMessage(err, "Could not update the follow-up."), "error");
      void tracking.reload();
    }
  }

  return (
    <section className="card" aria-labelledby="tracking-title" style={{ marginTop: 24 }}>
      <div className="card-header">
        <div>
          <h2 id="tracking-title">Progress tracking</h2>
          <p>{sendingOn ? "Your own record of this application, wherever you submitted it. Only you see it." : "Record what happens after you submit this application yourself. CareerOS never submits it for you."}</p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          {current && <Badge tone={current === "offer" ? "green" : current === "rejected" ? "red" : "violet"} dot>{STAGE_INFO[current].label}</Badge>}
          {!open && status !== "withdrawn" && (
            <Button size="sm" icon="plus" onClick={() => { setStage(options[0]); setOpen(true); }}>Record update</Button>
          )}
        </div>
      </div>
      <div className="card-body stack">
        {status === "draft" && <Alert tone="info">Approve the application before recording that you submitted it. You can add notes at any time.</Alert>}
        {tracking.error && <Alert tone="error">{tracking.error}</Alert>}

        {open && (
          <form onSubmit={submit} className="card card-body stack" style={{ background: "var(--surface-muted)", boxShadow: "none" }}>
            <div className="form-grid">
              <div className="field">
                <label className="field-label" htmlFor="tracking-stage">Update</label>
                <select id="tracking-stage" className="select" value={stage} onChange={(e) => setStage(e.target.value as TrackingStage)}>
                  {options.map((o) => <option key={o} value={o}>{o === "note" ? "Note or follow-up" : `Record: ${STAGE_INFO[o].label}`}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="field-label" htmlFor="tracking-date">Date</label>
                <input id="tracking-date" className="input" type="date" required max={todayISO()} value={occurredOn} onChange={(e) => setOccurredOn(e.target.value)} />
              </div>
              <div className="field span-2">
                <label className="field-label" htmlFor="tracking-note">Notes {stage === "note" && "*"}</label>
                <textarea id="tracking-note" className="textarea" rows={3} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} placeholder={stage === "submitted" ? "Where and how you submitted it, reference numbers…" : "Interviewer names, questions asked, next steps…"} />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="tracking-follow-up">Follow-up reminder</label>
                <input id="tracking-follow-up" className="input" type="date" min={todayISO()} value={followUp} onChange={(e) => setFollowUp(e.target.value)} />
                <span className="field-hint">Shows in your notifications when due.</span>
              </div>
            </div>
            {stage === "submitted" && <Alert tone="warning">Only record this once you have actually submitted the application to the employer yourself.</Alert>}
            {error && <Alert tone="error">{error}</Alert>}
            <div className="form-actions">
              <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" loading={saving}>Save update</Button>
            </div>
          </form>
        )}

        {tracking.data && tracking.data.events.length === 0 && !open && (
          <p className="text-sm text-muted">Nothing recorded yet.</p>
        )}
        {tracking.data && tracking.data.events.length > 0 && (
          <ol className="timeline">
            {tracking.data.events.map((event) => (
              <li key={event.id}>
                <span className={`timeline-dot ${STAGE_INFO[event.stage].dot}`} aria-hidden="true" />
                <div className="row-between">
                  <span className="text-strong">{STAGE_INFO[event.stage].label}</span>
                  <span className="text-xs text-muted">{formatDate(event.occurred_on)}</span>
                </div>
                {event.note && <p className="text-sm text-secondary pre-wrap" style={{ marginTop: 4 }}>{event.note}</p>}
                {event.follow_up_on && (
                  <div className="row" style={{ marginTop: 6, gap: 8 }}>
                    <Badge tone={event.follow_up_done ? "green" : "amber"}>
                      <Icon name="calendar" size={12} /> Follow up {formatDate(event.follow_up_on)}{event.follow_up_done ? " · done" : ""}
                    </Badge>
                    {!event.follow_up_done && <Button size="sm" variant="ghost" icon="check" onClick={() => void done(event.id)}>Mark done</Button>}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  );
}
