import { useState, type FormEvent } from "react";

import { Alert, Button, Card, Modal } from "../ui/primitives";
import { useToast } from "../ui/toast-context";
import { useAuth } from "../../context/useAuth";
import { cancelDeletion, DELETION_BLOCKED, DELETION_PHRASE, getDeletionStatus, requestDeletion } from "../../lib/accountApi";
import { errorMessage } from "../../lib/careerApi";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";

export default function DeleteAccountCard() {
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
