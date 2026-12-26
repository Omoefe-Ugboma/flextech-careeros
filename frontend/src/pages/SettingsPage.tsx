import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import Icon from "../components/ui/Icon";
import { Alert, Badge, Button, Card, Modal } from "../components/ui/primitives";
import { PageHeader } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { useAuth } from "../context/useAuth";
import { useWorkspace } from "../context/workspace-context";
import {
  cancelDeletion,
  DELETION_BLOCKED,
  DELETION_PHRASE,
  downloadMyData,
  EXPORT_LIMIT_MESSAGE,
  getAiUsage,
  getDeletionStatus,
  requestDeletion,
} from "../lib/accountApi";
import { useAsync } from "../lib/useAsync";
import { lastActive, listSessions, revokeOtherSessions, revokeSession, type SignedInSession } from "../lib/sessions";
import { changePassword, errorMessage, getNotificationPreferences, saveNotificationPreferences } from "../lib/careerApi";
import { formatDate } from "../lib/format";
import type { NotificationPreferences } from "../types/career";

const PREFERENCE_LABELS: { key: keyof NotificationPreferences; title: string; help: string }[] = [
  { key: "processing_updates", title: "CV processing updates", help: "When a CV is ready for review or processing fails." },
  { key: "application_updates", title: "Application updates", help: "Generated drafts, approvals and progress you record." },
  { key: "follow_up_reminders", title: "Follow-up reminders", help: "Reminders you set on an application, when they are due." },
];

function PasswordCard() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (next.length < 12) return setError("Your new password must be at least 12 characters.");
    if (next !== confirm) return setError("The new passwords do not match.");
    if (next === current) return setError("Choose a password different from your current one.");
    setSaving(true);
    try {
      await changePassword(current, next);
      // Every session, this one included, was revoked by the server.
      await logout();
      navigate("/login", { replace: true, state: { notice: "Password changed. Sign in with your new password." } });
    } catch (err) {
      setError(errorMessage(err, "Could not change your password."));
      setSaving(false);
    }
  }

  return (
    <form className="card" onSubmit={submit} id="security">
      <div className="card-header"><div><h2>Change password</h2><p>You will be signed out on every device and need to sign in again.</p></div></div>
      <div className="card-body form-grid">
        <div className="field span-2">
          <label className="field-label" htmlFor="current-password">Current password</label>
          <input id="current-password" className="input" type="password" autoComplete="current-password" required maxLength={128} value={current} onChange={(e) => setCurrent(e.target.value)} />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="new-password">New password</label>
          <input id="new-password" className="input" type="password" autoComplete="new-password" required minLength={12} maxLength={128} value={next} onChange={(e) => setNext(e.target.value)} />
          <span className="field-hint">At least 12 characters.</span>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="confirm-password">Confirm new password</label>
          <input id="confirm-password" className="input" type="password" autoComplete="new-password" required maxLength={128} value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
        {error && <div className="span-2"><Alert tone="error">{error}</Alert></div>}
      </div>
      <div className="card-footer form-actions"><Button type="submit" loading={saving}>Change password</Button></div>
    </form>
  );
}

function NotificationCard() {
  const toast = useToast();
  const { refreshNotifications } = useWorkspace();
  const [prefs, setPrefs] = useState<NotificationPreferences | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getNotificationPreferences(controller.signal)
      .then(setPrefs)
      .catch((err) => !controller.signal.aborted && setError(errorMessage(err, "Could not load notification preferences.")));
    return () => controller.abort();
  }, []);

  async function toggle(key: keyof NotificationPreferences, value: boolean) {
    if (!prefs) return;
    const previous = prefs;
    const next = { ...prefs, [key]: value };
    setPrefs(next);
    try {
      setPrefs(await saveNotificationPreferences(next));
      refreshNotifications();
      toast.show("Notification preferences saved.");
    } catch (err) {
      setPrefs(previous);
      toast.show(errorMessage(err, "Could not save preferences."), "error");
    }
  }

  return (
    <Card title="Notifications" description="In-app notifications only. CareerOS does not send notification emails." >
      <div id="notifications" />
      {error && <Alert tone="error">{error}</Alert>}
      {prefs && (
        <ul className="list">
          {PREFERENCE_LABELS.map((p) => (
            <li key={p.key} className="list-item" style={{ paddingLeft: 0, paddingRight: 0 }}>
              <div style={{ flex: 1 }}>
                <div className="text-strong">{p.title}</div>
                <div className="text-sm text-muted">{p.help}</div>
              </div>
              <label className="switch">
                <input type="checkbox" role="switch" checked={prefs[p.key]} onChange={(e) => void toggle(p.key, e.target.checked)} aria-label={p.title} />
                <span aria-hidden="true" />
              </label>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SessionsCard() {
  const toast = useToast();
  const state = useAsync((signal) => listSessions(signal), [], "Could not load your signed-in devices.");
  const [busy, setBusy] = useState<number | "others" | null>(null);

  async function signOut(session: SignedInSession) {
    setBusy(session.id);
    try {
      await revokeSession(session.id);
      toast.show(`${session.device_label} was signed out.`, "success");
      await state.reload();
    } catch (err) {
      toast.show(errorMessage(err, "That device could not be signed out. Please try again."), "error");
    } finally {
      setBusy(null);
    }
  }

  async function signOutOthers() {
    setBusy("others");
    try {
      const count = await revokeOtherSessions();
      toast.show(count === 1 ? "1 other device was signed out." : `${count} other devices were signed out.`, "success");
      await state.reload();
    } catch (err) {
      toast.show(errorMessage(err, "Other devices could not be signed out. Please try again."), "error");
    } finally {
      setBusy(null);
    }
  }

  const sessions = state.data ?? [];
  const others = sessions.filter((session) => !session.current);
  return (
    <Card title="Signed-in devices" description="Where your account is signed in. Sign out any device you do not recognise, then change your password.">
      {state.error && !state.data && <p className="text-sm" role="alert">{state.error}</p>}
      {state.data && (
        <div className="stack-sm">
          <ul className="stack-sm" style={{ listStyle: "none", margin: 0, padding: 0 }} aria-label="Signed-in devices">
            {sessions.map((session) => (
              <li key={session.id} className="card-header" style={{ margin: 0 }}>
                <div>
                  <div style={{ fontWeight: 600 }}>
                    {session.device_label} {session.current && <Badge tone="green">This device</Badge>}
                  </div>
                  <div className="text-sm text-muted">
                    Signed in {formatDate(session.created_at)} · last active {formatDate(lastActive(session))}
                  </div>
                </div>
                {!session.current && (
                  <Button size="sm" variant="secondary" loading={busy === session.id} disabled={busy !== null} onClick={() => void signOut(session)} aria-label={`Sign out ${session.device_label}`}>
                    Sign out
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {others.length > 0 && (
            <div><Button variant="secondary" loading={busy === "others"} disabled={busy !== null} onClick={() => void signOutOthers()}>Sign out all other devices</Button></div>
          )}
        </div>
      )}
    </Card>
  );
}

function AiUsageCard() {
  const state = useAsync((signal) => getAiUsage(signal), [], "Could not load your AI usage.");
  return (
    <Card title="AI usage" description="Your AI requests in the last 24 hours. Each one becomes available again 24 hours after it was used.">
      {state.error && !state.data && <p className="text-sm" role="alert">{state.error}</p>}
      {state.data && (
        <ul className="stack-sm" style={{ listStyle: "none", margin: 0, padding: 0 }} aria-label="AI usage">
          {state.data.items.map((item) => (
            <li key={item.operation} className="text-sm" style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
              <span>{item.label.charAt(0).toUpperCase() + item.label.slice(1)}</span>
              <span className="text-muted">
                {item.limit === 0 ? "Turned off" : `${item.used} of ${item.limit} used`}
                {item.next_available_at && `, next available ${new Date(item.next_available_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function DataExportCard() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function download() {
    setBusy(true);
    setError("");
    try {
      const filename = await downloadMyData();
      toast.show(`Your data was downloaded as ${filename}.`, "success");
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      setError(status === 429 ? EXPORT_LIMIT_MESSAGE : errorMessage(err, "We could not prepare your data. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Your data" description="Download a copy of everything CareerOS holds about you: your profile, CVs and their files, applications, sharing decisions and history.">
      <div className="stack-sm">
        <p className="text-sm text-muted" style={{ margin: 0 }}>
          The download is a ZIP file. It never includes passwords or security tokens, or the names of other people.
        </p>
        <div><Button icon="download" variant="secondary" loading={busy} onClick={() => void download()}>Download my data</Button></div>
        {error && <Alert tone="error">{error}</Alert>}
      </div>
    </Card>
  );
}

function DeleteAccountCard() {
  const toast = useToast();
  const { logout } = useAuth();
  const state = useAsync((signal) => getDeletionStatus(signal), [], "Could not load your account status.");
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [phrase, setPhrase] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (phrase.trim() !== DELETION_PHRASE) {
      setError(`Type ${DELETION_PHRASE} to confirm.`);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await requestDeletion(password, phrase.trim());
      setOpen(false);
      toast.show(`Your account will be deleted on ${formatDate(result.scheduled_for)}. Sign in before then to cancel.`, "success");
      await logout();
    } catch (err) {
      setError(errorMessage(err, "Your request could not be completed. Please try again."));
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true);
    try {
      await cancelDeletion();
      toast.show("Your account will not be deleted.", "success");
      await state.reload();
    } catch (err) {
      toast.show(errorMessage(err, "The deletion could not be cancelled. Please try again."), "error");
    } finally {
      setBusy(false);
    }
  }

  const data = state.data;
  return (
    <Card title="Delete account" description="Ask CareerOS to delete your account and your data.">
      {state.error && !data && <p className="text-sm" role="alert">{state.error}</p>}
      {data?.status === "scheduled" && (
        <Alert tone="error" title="Deletion scheduled" action={<Button size="sm" variant="secondary" loading={busy} onClick={() => void cancel()}>Keep my account</Button>}>
          Your account will be deleted on {formatDate(data.scheduled_for)}. Until then organisations cannot see your profile, and you can cancel.
        </Alert>
      )}
      {data?.status === "none" && (
        <div className="stack-sm">
          <p className="text-sm text-muted" style={{ margin: 0 }}>
            You will be signed out everywhere and organisations will stop seeing your profile at once. Your data is deleted after {data.grace_days} days; until then you can sign in and cancel. Download your data first if you want a copy.
          </p>
          {data.can_request ? (
            <div><Button variant="danger" onClick={() => { setError(""); setPassword(""); setPhrase(""); setOpen(true); }}>Delete my account</Button></div>
          ) : (
            <Alert tone="info">{DELETION_BLOCKED[data.blocked_reason ?? ""] ?? "This account cannot be deleted here."}</Alert>
          )}
        </div>
      )}
      {open && (
        <Modal
          title="Delete your account?"
          description={`Your data will be deleted after ${data?.grace_days ?? 30} days. This cannot be undone after that.`}
          onClose={() => !busy && setOpen(false)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
              <Button variant="danger-solid" type="submit" form="delete-account-form" loading={busy}>Delete my account</Button>
            </>
          }
        >
          <form id="delete-account-form" className="stack" onSubmit={submit} noValidate>
            <div className="field">
              <label className="field-label" htmlFor="delete-password">Current password</label>
              <input id="delete-password" className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <div className="field">
              <label className="field-label" htmlFor="delete-phrase">Type {DELETION_PHRASE} to confirm</label>
              <input id="delete-phrase" className="input" autoComplete="off" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
            </div>
            {error && <Alert tone="error">{error}</Alert>}
          </form>
        </Modal>
      )}
    </Card>
  );
}

export default function SettingsPage() {
  const { user } = useAuth();

  return (
    <div className="stack-lg">
      <PageHeader title="Settings" description="Your account, security and notification preferences." />
      <div className="grid-main-side">
        <div className="stack-lg">
          <Card title="Account">
            <dl className="kv">
              <dt>Email</dt>
              <dd>{user?.email}</dd>
              <dt>Email verification</dt>
              <dd>{user?.is_verified ? <Badge tone="green" dot>Verified</Badge> : <Badge tone="amber" dot>Not verified</Badge>}</dd>
              <dt>Member since</dt>
              <dd>{formatDate(user?.created_at)}</dd>
            </dl>
          </Card>
          <PasswordCard />
          <SessionsCard />
          <NotificationCard />
          <AiUsageCard />
          <DataExportCard />
          <DeleteAccountCard />
        </div>
        <div className="stack-lg">
          <Card title="Integrations" description="These depend on how the server is configured by your administrator. The browser cannot confirm them.">
            <ul className="list">
              {[
                { icon: "sparkles" as const, title: "AI provider (OpenAI)", text: "Powers CV extraction, job extraction, applications and interview preparation. If it is not configured, those actions report that AI is unavailable." },
                { icon: "mail" as const, title: "Email delivery (Resend)", text: "Sends verification and password-reset emails. Without it, no email is sent; registration says so honestly." },
                { icon: "briefcase" as const, title: "External job boards", text: "Not connected. Jobs come from employers on CareerOS and clearly labelled demo fixtures." },
              ].map((i) => (
                <li key={i.title} className="row" style={{ alignItems: "flex-start", padding: "10px 0" }}>
                  <span className="stat-icon" style={{ width: 32, height: 32 }}><Icon name={i.icon} size={16} /></span>
                  <div><div className="text-strong">{i.title}</div><div className="text-sm text-muted">{i.text}</div></div>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Privacy & safety">
            <ul className="stack-sm text-sm text-secondary" style={{ margin: 0, paddingLeft: 18 }}>
              <li>CareerOS never submits an application to an employer. You submit it yourself and record it.</li>
              <li>Reading a CV sends its full text, contact details included, to our AI provider (OpenAI). Other AI features mask email addresses and recognised phone numbers, but names, locations and other identifying information may still be processed by OpenAI.</li>
              <li>Only CV information you review and approve is used for matching and applications.</li>
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}
