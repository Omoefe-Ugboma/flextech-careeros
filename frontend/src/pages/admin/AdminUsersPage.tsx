import { useEffect, useState } from "react";

import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../../components/ui/primitives";
import { useToast } from "../../components/ui/toast-context";
import { useAuth } from "../../context/useAuth";
import {
  actOnUser,
  adminErrorMessage,
  canChangeUserStatus,
  listUsers,
  setLegalHold,
  userStatus,
  type AdminUser,
  type UserAction,
  type UserFilters,
} from "../../lib/adminApi";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import ConfirmActionModal from "./ConfirmActionModal";
import RegistrationInvitationsCard from "./RegistrationInvitationsCard";

const PAGE_SIZE = 25;

const ROLE_NAMES: Record<string, string> = {
  job_seeker: "Candidate",
  platform_admin: "Platform admin",
  company_admin: "Company admin",
  recruiter: "Recruiter",
};

export default function AdminUsersPage() {
  const { user: me } = useAuth();
  const toast = useToast();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<UserFilters["status"]>();
  const [role, setRole] = useState<UserFilters["role"]>();
  const [offset, setOffset] = useState(0);
  const [pending, setPending] = useState<{ user: AdminUser; action: UserAction } | null>(null);
  const [holdFor, setHoldFor] = useState<AdminUser | null>(null);

  // Search as the person types, after a short pause.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search.trim());
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const state = useAsync(
    (signal) => listUsers({ q: query, status, role, limit: PAGE_SIZE, offset }, signal),
    [query, status, role, offset],
    "Could not load users.",
  );

  async function run(reason: string) {
    if (!pending) return;
    try {
      await actOnUser(pending.user.id, pending.action, reason);
    } catch (err) {
      throw new Error(adminErrorMessage(err, "That did not work. Please try again."), { cause: err });
    }
    toast.show(pending.action === "suspend" ? `${pending.user.email} is suspended and signed out everywhere.` : `${pending.user.email} is active again.`, "success");
    setPending(null);
    await state.reload();
  }

  async function changeHold(reason: string) {
    if (!holdFor) return;
    const placing = !holdFor.legal_hold;
    try {
      await setLegalHold(holdFor.id, placing, reason);
    } catch (err) {
      throw new Error(adminErrorMessage(err, "That did not work. Please try again."), { cause: err });
    }
    toast.show(placing ? `Legal hold placed on ${holdFor.email}.` : `Legal hold released for ${holdFor.email}.`, "success");
    setHoldFor(null);
    await state.reload();
  }

  const page = state.data;
  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Platform administration"
        title="Users"
        description="Find accounts and suspend or reactivate them. Platform administrators are managed only through the audited provisioning process."
      />

      <RegistrationInvitationsCard />

      <div className="row" style={{ flexWrap: "wrap", alignItems: "flex-end" }}>
        <div className="field" style={{ flex: "1 1 260px", margin: 0 }}>
          <label className="field-label" htmlFor="user-search">Search by name or email</label>
          <input id="user-search" className="input" type="search" value={search} maxLength={200} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="field" style={{ margin: 0 }}>
          <label className="field-label" htmlFor="user-status">Status</label>
          <select id="user-status" className="select" value={status ?? ""} onChange={(e) => { setStatus((e.target.value || undefined) as UserFilters["status"]); setOffset(0); }}>
            <option value="">Any</option>
            <option value="active">Active</option>
            <option value="unverified">Email not verified</option>
            <option value="suspended">Suspended</option>
          </select>
        </div>
        <div className="field" style={{ margin: 0 }}>
          <label className="field-label" htmlFor="user-role">Role</label>
          <select id="user-role" className="select" value={role ?? ""} onChange={(e) => { setRole((e.target.value || undefined) as UserFilters["role"]); setOffset(0); }}>
            <option value="">Any</option>
            {Object.entries(ROLE_NAMES).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>
        </div>
      </div>

      {state.status === "loading" && !page ? (
        <PageSkeleton />
      ) : !page ? (
        <Alert tone="error" title="Users unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
          {state.error}
        </Alert>
      ) : page.users.length === 0 ? (
        <Card><EmptyState icon="search" title="No matching accounts">Try a different search or filter.</EmptyState></Card>
      ) : (
        <Card bodyClassName="" footer={
          <div className="row-between">
            <span className="text-sm text-muted">
              {page.offset + 1}–{page.offset + page.users.length} of {page.total}
            </span>
            <div className="row">
              <Button variant="secondary" size="sm" disabled={page.offset === 0} onClick={() => setOffset(Math.max(0, page.offset - PAGE_SIZE))}>Previous</Button>
              <Button variant="secondary" size="sm" disabled={page.offset + page.users.length >= page.total} onClick={() => setOffset(page.offset + PAGE_SIZE)}>Next</Button>
            </div>
          </div>
        }>
          {state.error && <Alert tone="warning">{state.error}</Alert>}
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Account</th><th>Roles</th><th>Status</th><th>Created</th><th aria-label="Actions" /></tr>
              </thead>
              <tbody>
                {page.users.map((u) => {
                  const s = userStatus(u);
                  const roles = [
                    ...u.platform_roles.map((r) => ROLE_NAMES[r] ?? r),
                    ...u.memberships.map((m) => `${ROLE_NAMES[m.role] ?? m.role}, ${m.organization_name}${m.status === "active" ? "" : ` (${m.status})`}`),
                  ];
                  return (
                    <tr key={u.id}>
                      <td>
                        <div className="text-strong">{u.full_name ?? u.email}</div>
                        {u.full_name && <div className="text-xs text-muted">{u.email}</div>}
                      </td>
                      <td className="text-sm">{roles.length ? roles.map((r) => <div key={r}>{r}</div>) : <span className="text-muted">None</span>}</td>
                      <td>
                        <Badge tone={s.tone}>{s.label}</Badge>
                        {u.legal_hold && <div style={{ marginTop: 4 }}><Badge tone="violet">Legal hold</Badge></div>}
                      </td>
                      <td className="text-sm">{formatDate(u.created_at)}</td>
                      <td style={{ textAlign: "right" }}>
                        {canChangeUserStatus(u, me?.id) && (
                          u.is_active ? (
                            <Button variant="ghost" size="sm" onClick={() => setPending({ user: u, action: "suspend" })}>Suspend</Button>
                          ) : (
                            <Button variant="ghost" size="sm" onClick={() => setPending({ user: u, action: "reactivate" })}>Reactivate</Button>
                          )
                        )}
                        {u.id !== me?.id && (
                          <Button variant="ghost" size="sm" onClick={() => setHoldFor(u)}>
                            {u.legal_hold ? "Release hold" : "Legal hold"}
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
      )}

      {pending && (
        <ConfirmActionModal
          title={pending.action === "suspend" ? `Suspend ${pending.user.email}?` : `Reactivate ${pending.user.email}?`}
          description={
            pending.action === "suspend"
              ? "They are signed out on every device straight away and cannot sign in until reactivated. Their data is kept."
              : "They can sign in again with their existing password."
          }
          confirmLabel={pending.action === "suspend" ? "Suspend account" : "Reactivate account"}
          danger={pending.action === "suspend"}
          reason={pending.action === "suspend" ? "required" : "optional"}
          onConfirm={run}
          onClose={() => setPending(null)}
        />
      )}

      {holdFor && (
        <ConfirmActionModal
          title={holdFor.legal_hold ? `Release the legal hold on ${holdFor.email}?` : `Place a legal hold on ${holdFor.email}?`}
          description={
            holdFor.legal_hold
              ? "If this account's deletion is due, the next purge will erase it. The reason is kept in the audit log."
              : "While held, this account is never erased by the deletion purge, even if its deletion is due. Nothing else changes and the user is not told. The reason is kept in the audit log."
          }
          confirmLabel={holdFor.legal_hold ? "Release hold" : "Place hold"}
          danger={holdFor.legal_hold}
          reason="required"
          onConfirm={changeHold}
          onClose={() => setHoldFor(null)}
        />
      )}
    </div>
  );
}
