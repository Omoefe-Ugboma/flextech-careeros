import { useState } from "react";

import { Alert, Button, Modal } from "../../components/ui/primitives";
import { REASON_MAX, reasonProblem } from "../../lib/adminApi";

// High-impact administration actions are confirmed here, with a reason
// where the server requires one. The reason is stored in the audit log.
export default function ConfirmActionModal({
  title,
  description,
  confirmLabel,
  danger,
  reason: reasonMode,
  onConfirm,
  onClose,
}: {
  title: string;
  description: string;
  confirmLabel: string;
  danger: boolean;
  // "none": the action takes no reason (nothing would be stored).
  reason: "required" | "optional" | "none";
  onConfirm: (reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function confirm() {
    const problem = reasonMode === "none" ? null : reasonProblem(reason, reasonMode === "required");
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      await onConfirm(reasonMode === "none" ? "" : reason);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work. Please try again.");
      setBusy(false);
    }
  }

  return (
    <Modal
      title={title}
      description={description}
      onClose={() => !busy && onClose()}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant={danger ? "danger-solid" : "primary"} loading={busy} onClick={() => void confirm()}>{confirmLabel}</Button>
        </>
      }
    >
      <div className="stack">
        {reasonMode !== "none" && (
        <div className="field">
          <label className="field-label" htmlFor="action-reason">
            Reason {reasonMode === "required" ? "(required)" : "(optional)"}
          </label>
          <textarea
            id="action-reason"
            className="textarea"
            rows={3}
            maxLength={REASON_MAX}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            aria-describedby="action-reason-hint"
          />
          <span className="field-hint" id="action-reason-hint">
            Recorded permanently in the audit log. Describe the business reason; do not include personal details.
          </span>
        </div>
        )}
        {error && <Alert tone="error">{error}</Alert>}
      </div>
    </Modal>
  );
}
