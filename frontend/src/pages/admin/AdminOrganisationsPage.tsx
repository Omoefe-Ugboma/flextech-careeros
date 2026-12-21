import { useState } from "react";

import { Alert, Badge, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../../components/ui/primitives";
import { useToast } from "../../components/ui/toast-context";
import {
  ACTION_COPY,
  actOnOrganization,
  adminErrorMessage,
  listOrganizations,
  ORGANIZATION_STATUS,
  organizationActions,
  type AdminOrganization,
  type OrganizationAction,
  type OrganizationStatus,
} from "../../lib/adminApi";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import ConfirmActionModal from "./ConfirmActionModal";
import ProfileChangeReview from "./ProfileChangeReview";

const FILTERS: (OrganizationStatus | "all")[] = ["pending", "approved", "suspended", "rejected", "all"];

const DESCRIPTIONS: Record<OrganizationAction, (name: string) => string> = {
  approve: (name) => `${name} and its administrator become active: they can post jobs and invite recruiters.`,
  reject: (name) => `${name}'s registration is refused. This cannot be undone; they would need to register again.`,
  suspend: (name) => `Everyone at ${name} loses access at their next request. Memberships are kept so you can reactivate it.`,
  reactivate: (name) => `${name}'s members regain access with the memberships they had.`,
};

export default function AdminOrganisationsPage() {
  const toast = useToast();
  const [filter, setFilter] = useState<OrganizationStatus | "all">("pending");
  const [pending, setPending] = useState<{ organization: AdminOrganization; action: OrganizationAction } | null>(null);
  const state = useAsync((signal) => listOrganizations(filter, signal), [filter], "Could not load organisations.");

  async function run(reason: string) {
    if (!pending) return;
    try {
      await actOnOrganization(pending.organization.id, pending.action, reason);
    } catch (err) {
      throw new Error(adminErrorMessage(err, "That did not work. Please try again."), { cause: err });
    }
    toast.show(`${pending.organization.name} ${ACTION_COPY[pending.action].past}.`, "success");
    setPending(null);
    await state.reload();
  }

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Platform administration"
        title="Organisations"
        description="Review new organisations and manage existing ones. Every decision is recorded in the audit log."
      />
      <div className="segmented" role="group" aria-label="Filter by status" style={{ alignSelf: "flex-start", flexWrap: "wrap" }}>
        {FILTERS.map((f) => (
          <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
            {f === "all" ? "All" : ORGANIZATION_STATUS[f].label}
          </button>
        ))}
      </div>

      {state.status === "loading" && !state.data ? (
        <PageSkeleton />
      ) : !state.data ? (
        <Alert tone="error" title="Organisations unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
          {state.error}
        </Alert>
      ) : state.data.length === 0 ? (
        <Card>
          <EmptyState icon="building" title="Nothing here">
            {filter === "pending" ? "No organisation is waiting for review." : "No organisation has this status."}
          </EmptyState>
        </Card>
      ) : (
        state.data.map((o) => {
          const status = ORGANIZATION_STATUS[o.status];
          const unverifiedAdmin = o.status === "pending" && o.administrators.some((a) => !a.email_verified);
          return (
            <Card key={o.id} title={o.name} description={`Registered ${formatDate(o.created_at)}`} actions={<Badge tone={status.tone} dot>{status.label}</Badge>}>
              <div className="stack">
                <dl className="detail-list" style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "6px 16px", margin: 0 }}>
                  <dt className="text-muted text-sm">Organisation email</dt><dd className="text-sm" style={{ margin: 0 }}>{o.company_email}</dd>
                  {o.contact_phone && (<><dt className="text-muted text-sm">Telephone</dt><dd className="text-sm" style={{ margin: 0 }}>{o.contact_phone}</dd></>)}
                  {o.website && (<><dt className="text-muted text-sm">Website</dt><dd className="text-sm" style={{ margin: 0 }}>{o.website}</dd></>)}
                  <dt className="text-muted text-sm">Administrators</dt>
                  <dd className="text-sm" style={{ margin: 0 }}>
                    {o.administrators.length === 0
                      ? "None"
                      : o.administrators.map((a) => (
                          <div key={a.user_id}>
                            {a.full_name ? `${a.full_name} · ` : ""}{a.email}{" "}
                            {!a.email_verified && <Badge tone="amber">Email not verified</Badge>}
                          </div>
                        ))}
                  </dd>
                </dl>
                {o.description && <p className="text-sm text-secondary" style={{ margin: 0, whiteSpace: "pre-wrap" }}>{o.description}</p>}
                {unverifiedAdmin && (
                  <Alert tone="warning">The administrator has not verified their email yet, so this organisation cannot be approved.</Alert>
                )}
                {organizationActions(o.status).length > 0 && (
                  <div className="row" style={{ flexWrap: "wrap" }}>
                    {organizationActions(o.status).map((action) => (
                      <Button
                        key={action}
                        variant={ACTION_COPY[action].danger ? "danger" : action === "approve" ? "primary" : "secondary"}
                        disabled={action === "approve" && unverifiedAdmin}
                        onClick={() => setPending({ organization: o, action })}
                      >
                        {ACTION_COPY[action].label}
                      </Button>
                    ))}
                  </div>
                )}
              </div>
            </Card>
          );
        })
      )}

      <ProfileChangeReview />

      {pending && (
        <ConfirmActionModal
          title={`${ACTION_COPY[pending.action].label} ${pending.organization.name}?`}
          description={DESCRIPTIONS[pending.action](pending.organization.name)}
          confirmLabel={ACTION_COPY[pending.action].label}
          danger={ACTION_COPY[pending.action].danger}
          reason={pending.action === "approve" ? "none" : ACTION_COPY[pending.action].reasonRequired ? "required" : "optional"}
          onConfirm={run}
          onClose={() => setPending(null)}
        />
      )}
    </div>
  );
}
