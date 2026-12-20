import { useState, type FormEvent } from "react";

import { Alert, Badge, Button, Card, EmptyState, Modal, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { useToast } from "../components/ui/toast-context";
import { useAuth } from "../context/useAuth";
import { useWorkspace } from "../context/workspace-context";
import { formatDate } from "../lib/format";
import {
  canRemoveMember,
  emailProblem,
  INVITATION_STATUS,
  invitationSentMessage,
  inviteRecruiter,
  listInvitations,
  listMembers,
  MEMBER_STATUS,
  revokeInvitation,
  revokeMember,
  ROLE_LABEL,
  teamErrorMessage,
  type Invitation,
  type Member,
} from "../lib/teamApi";
import { useAsync } from "../lib/useAsync";

type Pending =
  | { kind: "withdraw"; invitation: Invitation }
  | { kind: "remove"; member: Member };

export default function TeamPage() {
  const { roles } = useWorkspace();
  const organizations = roles?.adminOrganizations ?? [];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const organization = organizations.find((o) => o.id === selectedId) ?? organizations[0];

  if (!organization) {
    return (
      <Card>
        <EmptyState icon="building" title="No organisation to manage">
          Team management is available once your organisation has been approved.
        </EmptyState>
      </Card>
    );
  }

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow={organization.name}
        title="Team and invitations"
        description="Invite recruiters by email. They join only after accepting the invitation from that address."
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
      <Team key={organization.id} organizationId={organization.id} />
    </div>
  );
}

function Team({ organizationId }: { organizationId: number }) {
  const { user } = useAuth();
  const toast = useToast();
  const team = useAsync(
    async (signal) => {
      const [members, invitations] = await Promise.all([listMembers(organizationId, signal), listInvitations(organizationId, signal)]);
      return { members, invitations };
    },
    [organizationId],
    "Could not load your team.",
  );
  const [email, setEmail] = useState("");
  const [inviteError, setInviteError] = useState("");
  const [inviteNotice, setInviteNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [acting, setActing] = useState(false);
  const [actionError, setActionError] = useState("");

  async function handleInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = emailProblem(email);
    setInviteNotice(null);
    if (problem) {
      setInviteError(problem);
      return;
    }
    setInviteError("");
    setSending(true);
    try {
      const created = await inviteRecruiter(organizationId, email);
      setInviteNotice(invitationSentMessage(created));
      setEmail("");
      await team.reload();
    } catch (err) {
      setInviteError(teamErrorMessage(err, "We could not send the invitation. Please try again."));
    } finally {
      setSending(false);
    }
  }

  async function confirmPending() {
    if (!pending) return;
    setActing(true);
    setActionError("");
    try {
      if (pending.kind === "withdraw") {
        await revokeInvitation(organizationId, pending.invitation.id);
        toast.show(`Invitation for ${pending.invitation.email} withdrawn.`, "success");
      } else {
        await revokeMember(organizationId, pending.member.user_id);
        toast.show(`${pending.member.email} no longer has access.`, "success");
      }
      setPending(null);
      await team.reload();
    } catch (err) {
      setActionError(teamErrorMessage(err, "That did not work. Please try again."));
    } finally {
      setActing(false);
    }
  }

  if (team.status === "loading" && !team.data) return <PageSkeleton />;

  return (
    <>
      <Card title="Invite a recruiter" description="The link expires after 72 hours and works once. Inviting the same address again replaces the earlier link.">
        <form onSubmit={handleInvite} className="stack" noValidate>
          <div className="field">
            <label className="field-label" htmlFor="invite-email">Recruiter's work email</label>
            <div className="row" style={{ flexWrap: "wrap" }}>
              <input
                id="invite-email"
                className="input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="off"
                maxLength={254}
                placeholder="name@company.com"
                style={{ flex: "1 1 260px" }}
                aria-invalid={inviteError ? true : undefined}
              />
              <Button type="submit" loading={sending} icon="send">Send invitation</Button>
            </div>
          </div>
          {inviteError && <Alert tone="error">{inviteError}</Alert>}
          {inviteNotice && <Alert tone={inviteNotice.tone}>{inviteNotice.text}</Alert>}
        </form>
      </Card>

      {!team.data ? (
        <Alert tone="error" title="Team unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void team.reload()}>Try again</button>}>
          {team.error}
        </Alert>
      ) : (
        <>
          {team.error && <Alert tone="warning">{team.error}</Alert>}
          <Card title="Members" description="Removing a recruiter ends their access straight away. Administrators cannot be removed here." bodyClassName="">
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>Name</th><th>Role</th><th>Status</th><th>Joined</th><th aria-label="Actions" /></tr>
                </thead>
                <tbody>
                  {team.data.members.map((m) => {
                    const status = MEMBER_STATUS[m.status] ?? { label: m.status, tone: "gray" as const };
                    return (
                      <tr key={m.user_id}>
                        <td>
                          <div className="text-strong">{m.full_name ?? m.email}</div>
                          {m.full_name && <div className="text-xs text-muted">{m.email}</div>}
                        </td>
                        <td>{ROLE_LABEL[m.role] ?? m.role}{m.user_id === user?.id ? " (you)" : ""}</td>
                        <td><Badge tone={status.tone}>{status.label}</Badge></td>
                        <td className="text-sm">{formatDate(m.joined_at)}</td>
                        <td style={{ textAlign: "right" }}>
                          {canRemoveMember(m, user?.id) && (
                            <Button variant="ghost" size="sm" onClick={() => { setActionError(""); setPending({ kind: "remove", member: m }); }}>
                              Remove access
                            </Button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="Invitations" bodyClassName="">
            {team.data.invitations.length === 0 ? (
              <EmptyState icon="mail" title="No invitations yet">Invitations you send appear here with their status.</EmptyState>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr><th>Email</th><th>Status</th><th>Sent</th><th>Expires</th><th aria-label="Actions" /></tr>
                  </thead>
                  <tbody>
                    {team.data.invitations.map((i) => (
                      <tr key={i.id}>
                        <td className="text-strong">{i.email}</td>
                        <td><Badge tone={INVITATION_STATUS[i.status].tone}>{INVITATION_STATUS[i.status].label}</Badge></td>
                        <td className="text-sm">{formatDate(i.created_at)}</td>
                        <td className="text-sm">{i.status === "pending" ? formatDate(i.expires_at) : "—"}</td>
                        <td style={{ textAlign: "right" }}>
                          {i.status === "pending" && (
                            <Button variant="ghost" size="sm" onClick={() => { setActionError(""); setPending({ kind: "withdraw", invitation: i }); }}>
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
          </Card>
        </>
      )}

      {pending && (
        <Modal
          title={pending.kind === "withdraw" ? "Withdraw this invitation?" : "Remove this recruiter's access?"}
          description={
            pending.kind === "withdraw"
              ? `The link sent to ${pending.invitation.email} will stop working. You can invite them again later.`
              : `${pending.member.email} will lose access to your organisation's job postings immediately. You can invite them again later.`
          }
          onClose={() => !acting && setPending(null)}
          footer={
            <>
              <Button variant="secondary" onClick={() => setPending(null)} disabled={acting}>Cancel</Button>
              <Button variant="danger-solid" loading={acting} onClick={() => void confirmPending()}>
                {pending.kind === "withdraw" ? "Withdraw invitation" : "Remove access"}
              </Button>
            </>
          }
        >
          {actionError ? <Alert tone="error">{actionError}</Alert> : undefined}
        </Modal>
      )}
    </>
  );
}
