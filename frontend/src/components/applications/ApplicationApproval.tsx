import { useId, type MouseEvent, type Ref } from "react";
import { Link } from "react-router-dom";

import { JOB_CHANGE_LABELS, formatDateTime, labelFor } from "../../lib/applicationLabels";
import {
  isApprovedVersion,
  needsJobAcknowledgement,
  snapshotMatches,
  type ApprovalSnapshot,
} from "../../lib/applicationReview";
import type { ApplicationRead } from "../../types/application";
import "./ApplicationReview.css";

type Props = {
  application: ApplicationRead;
  // The live_job_hash the candidate confirmed, if any. It counts only
  // while it equals the application's current live_job_hash, so a
  // confirmation never carries over to a different version of the job.
  acknowledgedJobHash: string | null;
  onAcknowledge: (jobHash: string | null) => void;
  // Why Approve is unavailable, or null when it may be opened.
  blockedReason: string | null;
  // The open confirmation's snapshot, or null when closed.
  confirmation: ApprovalSnapshot | null;
  approving: boolean;
  onOpen: () => void;
  onCancel: () => void;
  onConfirm: () => void;
  cancelButtonRef: Ref<HTMLButtonElement>;
  approvedNoticeRef: Ref<HTMLParagraphElement>;
  // Called before following the Discover jobs link (unsaved-changes check).
  onNavigate?: (event: MouseEvent) => void;
};

export default function ApplicationApproval({
  application,
  acknowledgedJobHash,
  onAcknowledge,
  blockedReason,
  confirmation,
  approving,
  onOpen,
  onCancel,
  onConfirm,
  cancelButtonRef,
  approvedNoticeRef,
  onNavigate,
}: Props) {
  const id = useId();
  const approved = isApprovedVersion(application);
  const needsAck = needsJobAcknowledgement(application);
  const acknowledged = needsAck && acknowledgedJobHash === application.live_job_hash;
  const confirmationCurrent =
    confirmation !== null && snapshotMatches(confirmation, application);

  return (
    <section className="application-approval" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>Approval</h2>

      {approved && application.current_approval ? (
        <p ref={approvedNoticeRef} tabIndex={-1} className="application-approved-text">
          Version {application.content_version} is approved (
          {formatDateTime(application.current_approval.approved_at)}). Nothing
          has been sent to the employer.
        </p>
      ) : (
        <p className="application-muted">
          Version {application.content_version} is not approved. Approving
          records that you have reviewed this exact content; nothing is sent
          to the employer.
        </p>
      )}

      {!approved && needsAck && (
        <fieldset className="application-job-ack">
          <legend>The employer changed this job</legend>
          <p>
            Since your application was prepared, the employer changed:{" "}
            {application.job_changes
              .map((group) => labelFor(JOB_CHANGE_LABELS, group))
              .join(", ")}
            . You can see the current posting in{" "}
            <Link to="/jobs" onClick={onNavigate}>
              Discover jobs
            </Link>{" "}
            while it is published.
          </p>
          <div className="application-checkbox-row">
            <input
              type="checkbox"
              id={`${id}-ack`}
              checked={acknowledged}
              onChange={(event) =>
                onAcknowledge(event.target.checked ? application.live_job_hash : null)
              }
              disabled={approving || confirmation !== null}
            />
            <label htmlFor={`${id}-ack`}>
              I have reviewed these changes and still want to approve this
              application.
            </label>
          </div>
        </fieldset>
      )}

      {!approved && confirmation === null && (
        <>
          <div className="application-action-buttons">
            <button
              type="button"
              className="application-primary"
              onClick={onOpen}
              disabled={blockedReason !== null}
            >
              {approving ? "Approving..." : `Approve version ${application.content_version}`}
            </button>
          </div>
          {blockedReason && <p className="application-hint">{blockedReason}</p>}
        </>
      )}

      {confirmation !== null && !confirmationCurrent && (
        <div className="application-notice application-notice-warning" role="alert">
          <p>
            This application changed while you were confirming. Review the
            current version before approving.
          </p>
          <button type="button" ref={cancelButtonRef} onClick={onCancel}>
            Review again
          </button>
        </div>
      )}

      {confirmation !== null && confirmationCurrent && (
        <div
          className="application-confirm"
          role="alertdialog"
          aria-labelledby={`${id}-confirm-title`}
          aria-describedby={`${id}-confirm-text`}
          onKeyDown={(event) => {
            if (event.key === "Escape") onCancel();
          }}
        >
          <h2 id={`${id}-confirm-title`}>
            Approve version {confirmation.contentVersion}?
          </h2>
          <div id={`${id}-confirm-text`}>
            <p>
              You are approving the cover letter and fit points shown on this
              page. Nothing is sent to the employer.
            </p>
            <p>
              If you later edit or regenerate the content, this approval is
              cleared and you will need to approve again.
            </p>
            {needsAck && <p>You have confirmed the changes to the job.</p>}
          </div>
          <div className="application-action-buttons">
            <button
              type="button"
              className="application-primary"
              onClick={onConfirm}
              disabled={blockedReason !== null}
            >
              Approve
            </button>
            <button type="button" ref={cancelButtonRef} onClick={onCancel}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
