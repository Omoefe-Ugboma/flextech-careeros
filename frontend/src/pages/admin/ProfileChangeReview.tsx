import { useState } from "react";

import { Badge, Button, Card, EmptyState } from "../../components/ui/primitives";
import { useToast } from "../../components/ui/toast-context";
import { adminErrorMessage } from "../../lib/adminApi";
import { formatDate } from "../../lib/format";
import { FIELD_LABELS, listProfileChanges, reviewProfileChange, type AdminProfileChange } from "../../lib/organizationProfile";
import { useAsync } from "../../lib/useAsync";
import ConfirmActionModal from "./ConfirmActionModal";

// Requested organisation name and website changes, for review. The
// organisation keeps its current details until a change is approved.
export default function ProfileChangeReview() {
  const toast = useToast();
  const state = useAsync((signal) => listProfileChanges("pending", signal), [], "Could not load the requested changes.");
  const [pending, setPending] = useState<{ change: AdminProfileChange; decision: "approve" | "reject" } | null>(null);

  async function run(reason: string) {
    if (!pending) return;
    try {
      await reviewProfileChange(pending.change.id, pending.decision, reason);
    } catch (err) {
      throw new Error(adminErrorMessage(err, "That did not work. Please try again."), { cause: err });
    }
    toast.show(`The change for ${pending.change.organization_name} was ${pending.decision === "approve" ? "approved" : "rejected"}.`, "success");
    setPending(null);
    await state.reload();
  }

  const items = state.data ?? [];

  return (
    <Card
      title="Name and website changes"
      description="Organisations keep their current details until you approve a change."
      bodyClassName={items.length ? "" : "card-body"}
    >
      {state.error && !state.data && <p className="text-sm" role="alert">{state.error}</p>}
      {state.data && items.length === 0 && <EmptyState icon="check" title="Nothing to review">No organisation has asked to change its name or website.</EmptyState>}
      {items.length > 0 && (
        <ul className="list" aria-label="Requested profile changes">
          {items.map((c) => (
            <li key={c.id} className="list-item">
              <div className="row-between" style={{ alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
                <div className="stack-xs">
                  <div className="text-strong">{c.organization_name} <Badge tone="amber">Awaiting review</Badge></div>
                  {Object.entries(c.proposed).map(([field, value]) => (
                    <div key={field} className="text-sm">
                      <span className="text-muted">{FIELD_LABELS[field] ?? field}:</span>{" "}
                      <del>{c.previous[field as "name" | "website"] ?? "(none)"}</del> → <strong>{value ?? "(none)"}</strong>
                    </div>
                  ))}
                  <div className="text-xs text-muted">Requested {formatDate(c.created_at)}</div>
                </div>
                <div className="row">
                  <Button size="sm" onClick={() => setPending({ change: c, decision: "approve" })}>Approve change</Button>
                  <Button size="sm" variant="danger" onClick={() => setPending({ change: c, decision: "reject" })}>Reject change</Button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {pending && (
        <ConfirmActionModal
          title={`${pending.decision === "approve" ? "Approve" : "Reject"} the change for ${pending.change.organization_name}?`}
          description={
            pending.decision === "approve"
              ? "The new details replace the current ones everywhere, including in requests candidates receive."
              : "The organisation keeps its current details and sees your reason."
          }
          confirmLabel={pending.decision === "approve" ? "Approve change" : "Reject change"}
          danger={pending.decision === "reject"}
          reason={pending.decision === "approve" ? "optional" : "required"}
          onConfirm={run}
          onClose={() => setPending(null)}
        />
      )}
    </Card>
  );
}
