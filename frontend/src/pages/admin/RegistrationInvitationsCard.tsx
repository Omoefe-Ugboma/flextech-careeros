import { useState, type FormEvent } from "react";

import { Alert, Badge, Button, Card } from "../../components/ui/primitives";
import { useToast } from "../../components/ui/toast-context";
import { adminErrorMessage } from "../../lib/adminApi";
import { formatDate } from "../../lib/format";
import { usePublicConfig } from "../../lib/publicConfig";
import {
  INVITATION_STATUS,
  inviteToRegister,
  listRegistrationInvitations,
  withdrawRegistrationInvitation,
  type InvitationKind,
} from "../../lib/registrationInvitations";
import { useAsync } from "../../lib/useAsync";

/** Invite people to register, while registration is by invitation. */
export default function RegistrationInvitationsCard() {
  const config = usePublicConfig();
  return config.status === "loaded" && config.config.registration === "invited" ? <Invitations /> : null;
}

function Invitations() {
  const toast = useToast();
  const state = useAsync((signal) => listRegistrationInvitations(signal), [], "Could not load the invitations.");
  const [email, setEmail] = useState("");
  const [kind, setKind] = useState<InvitationKind>("candidate");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>, fallback: string) {
    setBusy(true);
    setError("");
    try {
      await action();
      await state.reload();
    } catch (err) {
      setError(adminErrorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void run(async () => {
      const created = await inviteToRegister(email, kind);
      if (!created.email_sent) {
        setError(`The email to ${created.email} could not be sent. Check email delivery, then invite them again.`);
        return;
      }
      setEmail("");
      toast.show(`Invitation sent to ${created.email}.`, "success");
    }, "The invitation could not be sent. Please try again.");
  }

  const invitations = state.data ?? [];
  return (
    <Card title="Registration invitations" description="Registration is by invitation. Each link works once, for one address.">
      <div className="stack">
        <form className="row-wrap" style={{ alignItems: "flex-end" }} onSubmit={invite}>
          <div className="field" style={{ flex: "1 1 240px", margin: 0 }}>
            <label className="field-label" htmlFor="registration-invite-email">Email address</label>
            <input id="registration-invite-email" className="input" type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="field" style={{ margin: 0 }}>
            <label className="field-label" htmlFor="registration-invite-kind">Account</label>
            <select id="registration-invite-kind" className="select" value={kind} onChange={(e) => setKind(e.target.value as InvitationKind)}>
              <option value="candidate">Candidate</option>
              <option value="organisation">Organisation</option>
            </select>
          </div>
          <Button type="submit" loading={busy}>Send invitation</Button>
        </form>
        {(error || state.error) && <Alert tone="error">{error || state.error}</Alert>}
        {invitations.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Email</th><th>Account</th><th>Status</th><th>Expires</th><th aria-label="Actions" /></tr></thead>
              <tbody>
                {invitations.map((each) => (
                  <tr key={each.id}>
                    <td>{each.email}</td>
                    <td className="text-sm">{each.kind === "candidate" ? "Candidate" : "Organisation"}</td>
                    <td><Badge tone={INVITATION_STATUS[each.status].tone}>{INVITATION_STATUS[each.status].label}</Badge></td>
                    <td className="text-sm">{formatDate(each.expires_at)}</td>
                    <td style={{ textAlign: "right" }}>
                      {each.status === "pending" && (
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busy}
                          aria-label={`Withdraw the invitation to ${each.email}`}
                          onClick={() => void run(() => withdrawRegistrationInvitation(each.id), "The invitation could not be withdrawn. Please try again.")}
                        >
                          Withdraw
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Card>
  );
}
