import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import { Link, useParams } from "react-router-dom";

import ApplicationApproval from "../components/applications/ApplicationApproval";
import ApplicationContentView from "../components/applications/ApplicationContentView";
import ApplicationEditor, {
  OutdatedDraftNotice,
} from "../components/applications/ApplicationEditor";
import ApplicationHistory from "../components/applications/ApplicationHistory";
import ApplicationTracking from "../components/applications/ApplicationTracking";
import SendToEmployer from "../components/applications/SendToEmployer";
import {
  draftIsDirty,
  draftMatchesContent,
  isApprovedVersion,
  keptInOrder,
  needsJobAcknowledgement,
  snapshotMatches,
  snapshotOf,
  startDraft,
  type ApprovalSnapshot,
  type Draft,
  type OutdatedDraft,
} from "../lib/applicationReview";
import {
  approveApplication,
  generateApplication,
  getApplication,
  messageFor,
  outcomeIsUnknown,
  parseContent,
  requestIdOf,
  toApiError,
  updateApplicationContent,
  withdrawApplication,
  type ApiError,
} from "../lib/applicationsApi";
import {
  JOB_CHANGE_LABELS,
  PROCESSING_LABELS,
  STATUS_LABELS,
  formatDateTime,
  labelFor,
} from "../lib/applicationLabels";
import { employerApplicationsOn, usePublicConfig } from "../lib/publicConfig";
import type { ApplicationRead } from "../types/application";
import "./ApplicationShared.css";
import "./ApplicationDetailPage.css";

// Safety state, per browser tab and in memory only (never browser
// storage, so nothing about an application outlives the tab).
//
// generationsInFlight: applications with a generate request from this
// tab still waiting for its response. No second request is sent while
// one is waiting.
//
// unknownOutcomes: applications whose last generate, save, approve or
// withdraw request ended without a usable response (timeout, lost
// connection, server error, or the page was left during generation).
// The server may or may not have acted, so Generate, Edit, Approve and
// Withdraw stay disabled until the candidate refreshes successfully.
// Without this, a failed generation (which leaves content_version
// unchanged) could be repeated by accident and use another attempt.
type UnknownOutcome = "generation" | "save" | "approval" | "withdrawal";

const generationsInFlight = new Set<number>();
const unknownOutcomes = new Map<number, UnknownOutcome>();

const UNKNOWN_OUTCOME_NAMES: Record<UnknownOutcome, string> = {
  generation: "your generation request",
  save: "your save",
  approval: "your approval",
  withdrawal: "your withdrawal",
};

type Notice = {
  tone: "error" | "info" | "success";
  text: string;
  requestId?: string | null;
};

type Busy = "generating" | "refreshing" | "withdrawing" | "saving" | "approving" | null;
type Confirming = "generate" | "withdraw" | null;

type LoadFailure = {
  notFound: boolean;
  message: string;
  requestId: string | null;
};

const LEAVE_WITH_CHANGES =
  "You have unsaved changes to this application. Leave this page and lose them?";

// The server never retries an interrupted generation by itself: a new
// (possibly paid) generation only starts when the candidate asks.
const INTERRUPTED_MESSAGE =
  "Generation was interrupted. No new content was saved, your previous " +
  "content and any approval are unchanged, and this attempt was not " +
  "counted. You can generate again.";

export default function ApplicationDetailPage() {
  const { applicationId } = useParams();
  const id = Number(applicationId);

  if (!Number.isInteger(id) || id <= 0) {
    return <NotFound />;
  }

  // A new component (and state) for each application.
  return <ApplicationDetail key={id} applicationId={id} />;
}

function NotFound() {
  return (
    <div className="application-detail">
      <h1 className="application-detail-title">Application not found</h1>
      <p className="application-detail-intro">
        This application could not be found.{" "}
        <Link to="/applications">Back to my applications</Link>
      </p>
    </div>
  );
}


function isHttp(error: ApiError, status: number, code?: string): boolean {
  return (
    error.kind === "http" &&
    error.status === status &&
    (code === undefined || error.code === code)
  );
}

function ApplicationDetail({ applicationId }: { applicationId: number }) {
  const sendingOn = employerApplicationsOn(usePublicConfig());
  // Sending adds an entry to the timeline: show it.
  const [sentCount, setSentCount] = useState(0);
  const [application, setApplication] = useState<ApplicationRead | null>(null);
  const [loadFailure, setLoadFailure] = useState<LoadFailure | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [confirming, setConfirming] = useState<Confirming>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [unknownOutcome, setUnknownOutcome] = useState<UnknownOutcome | null>(
    () => unknownOutcomes.get(applicationId) ?? null,
  );

  // Editing. draftRef mirrors draft for code that runs after a request
  // has ended (the candidate may have typed meanwhile).
  const [draft, setDraftState] = useState<Draft | null>(null);
  const draftRef = useRef<Draft | null>(null);
  const [outdatedDrafts, setOutdatedDrafts] = useState<OutdatedDraft[]>([]);
  const outdatedKey = useRef(0);

  // Approval.
  const [acknowledgedJobHash, setAcknowledgedJobHash] = useState<string | null>(null);
  const [approvalConfirmation, setApprovalConfirmation] =
    useState<ApprovalSnapshot | null>(null);
  const [jobNotEligible, setJobNotEligible] = useState(false);

  // Set synchronously, so a double click cannot start two actions
  // before React re-renders with the buttons disabled.
  const busyRef = useRef(false);
  const generateController = useRef<AbortController | null>(null);
  const cancelButton = useRef<HTMLButtonElement | null>(null);
  const editButton = useRef<HTMLButtonElement | null>(null);
  const approvedNotice = useRef<HTMLParagraphElement | null>(null);
  const focusAfterRender = useRef<{ current: HTMLElement | null } | null>(null);

  const dirty = draft !== null && draftIsDirty(draft);
  // Unsaved work that leaving the page would lose: an edited draft, or
  // an outdated draft the candidate has not discarded.
  const unsavedWork = dirty || outdatedDrafts.length > 0;

  function setDraft(next: Draft | null) {
    draftRef.current = next;
    setDraftState(next);
  }

  // Keeps an unsaved draft, labelled as outdated; never merged into
  // newer content and never discarded without the candidate's choice.
  function keepAsOutdated(current: Draft) {
    outdatedKey.current += 1;
    const kept: OutdatedDraft = { ...current, key: outdatedKey.current };
    setOutdatedDrafts((previous) => [kept, ...previous]);
    setDraft(null);
  }

  // Every server response that is shown goes through here. An open
  // draft of a different version can no longer be saved. If the new
  // version is exactly the draft (its save went through although the
  // response was lost), the draft is done; otherwise it is kept as an
  // outdated draft.
  function applyServerState(fresh: ApplicationRead): "saved" | "outdated" | null {
    setApplication(fresh);
    const current = draftRef.current;
    if (!current || current.baseVersion === fresh.content_version) {
      return null;
    }
    if (draftMatchesContent(current, fresh)) {
      setDraft(null);
      return "saved";
    }
    keepAsOutdated(current);
    return "outdated";
  }

  // Focus an element once the next render has been committed (it may
  // only appear in that render).
  function focusSoon(target: { current: HTMLElement | null }) {
    focusAfterRender.current = target;
  }

  // Sets state only once the request has ended.
  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const fresh = await getApplication(applicationId, signal);
        setApplication(fresh);
        setLoadFailure(null);
      } catch (err) {
        const error = toApiError(err);
        if (error.kind === "cancelled") {
          return;
        }
        setLoadFailure({
          notFound: error.kind === "http" && error.status === 404,
          message: messageFor(error, "Could not load this application."),
          requestId: requestIdOf(error),
        });
      }
    },
    [applicationId],
  );

  useEffect(() => {
    const controller = new AbortController();

    // As in JobsPage: state is set only after the request has ended.
    async function initialize() {
      await load(controller.signal);
    }

    void initialize();

    return () => {
      controller.abort();
      // Leaving the page cancels a waiting generate request in the
      // browser only; the server carries on. Its outcome is unknown.
      generateController.current?.abort();
    };
  }, [load]);

  // After every render: apply a focus request from focusSoon.
  useEffect(() => {
    const target = focusAfterRender.current;
    if (target) {
      focusAfterRender.current = null;
      target.current?.focus();
    }
  });

  useEffect(() => {
    if (confirming || approvalConfirmation) {
      cancelButton.current?.focus();
    }
  }, [confirming, approvalConfirmation]);

  // Warn before a reload or closing the tab loses unsaved work.
  useEffect(() => {
    if (!unsavedWork) {
      return;
    }
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsavedWork]);

  function beginAction(kind: Exclude<Busy, null>): boolean {
    if (busyRef.current) {
      return false;
    }
    busyRef.current = true;
    setBusy(kind);
    setNotice(null);
    return true;
  }

  function endAction() {
    busyRef.current = false;
    setBusy(null);
  }

  function markUnknown(kind: UnknownOutcome) {
    unknownOutcomes.set(applicationId, kind);
    setUnknownOutcome(kind);
  }

  // Refresh: GET only. It never starts, repeats or saves anything, and
  // it is the only way to clear an unknown outcome.
  async function refresh() {
    if (!beginAction("refreshing")) {
      return;
    }
    try {
      const fresh = await getApplication(applicationId);
      const draftOutcome = applyServerState(fresh);
      unknownOutcomes.delete(applicationId);
      setUnknownOutcome(null);
      setJobNotEligible(false);
      setNotice({
        tone: "info",
        text:
          draftOutcome === "saved"
            ? `Your changes are saved: this application is now at version ${fresh.content_version}.`
            : draftOutcome === "outdated"
              ? "This application has changed. Your unsaved draft is kept below."
              : fresh.processing_status === "pending"
                ? "Still generating. Refresh again in a moment."
                : "Updated with the latest state.",
      });
      if (draftOutcome === "saved") {
        focusSoon(editButton);
      }
    } catch (err) {
      const error = toApiError(err);
      setNotice({
        tone: "error",
        text: messageFor(error, "Could not refresh this application."),
        requestId: requestIdOf(error),
      });
    } finally {
      endAction();
    }
  }

  // After the server refused an action (409), show its current state.
  async function reloadQuietly() {
    try {
      applyServerState(await getApplication(applicationId));
    } catch {
      // The refusal message is already shown; Refresh remains available.
    }
  }

  async function generate() {
    if (
      !application ||
      !canGenerate(application) ||
      generationsInFlight.has(applicationId) ||
      !beginAction("generating")
    ) {
      return;
    }

    setConfirming(null);
    generationsInFlight.add(applicationId);
    const controller = new AbortController();
    generateController.current = controller;

    try {
      const result = await generateApplication(
        applicationId,
        application.content_version,
        controller.signal,
      );
      applyServerState(result);
      setNotice(
        result.processing_status === "generated"
          ? { tone: "success", text: "Your application content is ready. Review it below." }
          : result.processing_status === "generation_failed"
            ? {
                tone: "error",
                text: "Generation did not complete. Any previous content is unchanged.",
              }
            : result.processing_status === "generation_interrupted"
              ? { tone: "error", text: INTERRUPTED_MESSAGE }
              : { tone: "info", text: "Generation is still running. Refresh to check." },
      );
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
        // Never retried automatically.
        markUnknown("generation");
        setNotice({
          tone: "error",
          text:
            "We could not confirm the result of your generation request. It may still be running, " +
            "or it may have finished. Refresh to see its current state before trying again.",
          requestId: requestIdOf(error),
        });
      } else {
        setNotice({
          tone: "error",
          text: messageFor(error, "Could not start generation."),
          requestId: requestIdOf(error),
        });
        if (error.kind === "http" && error.status === 409) {
          await reloadQuietly();
        }
      }
    } finally {
      generationsInFlight.delete(applicationId);
      generateController.current = null;
      endAction();
    }
  }

  async function withdraw() {
    if (
      !application ||
      draftRef.current ||
      unknownOutcome !== null ||
      !beginAction("withdrawing")
    ) {
      return;
    }
    setConfirming(null);

    try {
      applyServerState(await withdrawApplication(applicationId));
      setNotice({ tone: "success", text: "Your application has been withdrawn." });
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
        // Never retried automatically.
        markUnknown("withdrawal");
        setNotice({
          tone: "error",
          text: "We could not confirm the withdrawal. Refresh to see the current state.",
          requestId: requestIdOf(error),
        });
      } else {
        setNotice({
          tone: "error",
          text: messageFor(error, "Could not withdraw this application."),
          requestId: requestIdOf(error),
        });
        if (error.kind === "http" && error.status === 409) {
          await reloadQuietly();
        }
      }
    } finally {
      endAction();
    }
  }

  function startEdit() {
    if (!application || !canEdit(application)) {
      return;
    }
    const content = parseContent(application.content);
    if (!content) {
      return;
    }
    setNotice(null);
    setDraft(startDraft(application.content_version, content));
  }

  function cancelEdit() {
    setDraft(null);
    focusSoon(editButton);
  }

  async function save() {
    const current = draftRef.current;
    if (!current || unknownOutcome !== null || !beginAction("saving")) {
      return;
    }

    try {
      const result = await updateApplicationContent(applicationId, {
        // The version the edit started from, never the latest one shown.
        content_version: current.baseVersion,
        cover_letter: current.coverLetter,
        fit_point_ids: keptInOrder(current),
      });
      setDraft(null);
      applyServerState(result);
      setNotice({
        tone: "success",
        text:
          result.content_version === current.baseVersion
            ? "There was nothing to change; the content is as it was."
            : `Your changes have been saved as version ${result.content_version}.`,
      });
      focusSoon(editButton);
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
        // The draft stays open; saving waits for a Refresh.
        markUnknown("save");
        setNotice({
          tone: "error",
          text:
            "We could not confirm whether your changes were saved. Your draft is kept. " +
            "Refresh to see the current state before saving again.",
          requestId: requestIdOf(error),
        });
      } else if (error.kind === "http" && error.status === 409) {
        // The server refused this draft (for example a newer version
        // exists). Keep it, labelled as outdated, and show the current
        // state.
        if (draftRef.current) {
          keepAsOutdated(draftRef.current);
        }
        setNotice({
          tone: "error",
          text: messageFor(error, "Could not save your changes."),
          requestId: requestIdOf(error),
        });
        await reloadQuietly();
      } else {
        // For example the cover letter was refused (422): the draft
        // stays open so it can be corrected.
        setNotice({
          tone: "error",
          text: messageFor(error, "Could not save your changes."),
          requestId: requestIdOf(error),
        });
      }
    } finally {
      endAction();
    }
  }

  function openApproval() {
    if (!application || approvalBlockedReason(application) !== null) {
      return;
    }
    const snapshot = snapshotOf(application);
    if (snapshot) {
      setNotice(null);
      setApprovalConfirmation(snapshot);
    }
  }

  function closeApproval() {
    setApprovalConfirmation(null);
  }

  async function approve() {
    const snapshot = approvalConfirmation;
    if (
      !application ||
      !snapshot ||
      // Only exactly what was reviewed.
      !snapshotMatches(snapshot, application) ||
      approvalBlockedReason(application) !== null ||
      !beginAction("approving")
    ) {
      return;
    }
    setApprovalConfirmation(null);

    try {
      const result = await approveApplication(applicationId, {
        content_version: snapshot.contentVersion,
        content_hash: snapshot.contentHash,
        acknowledged_job_hash: needsJobAcknowledgement(application)
          ? snapshot.liveJobHash
          : null,
      });
      applyServerState(result);
      setNotice({
        tone: "success",
        text: `You approved version ${result.content_version}. Nothing has been sent to the employer.`,
      });
      focusSoon(approvedNotice);
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
        markUnknown("approval");
        setNotice({
          tone: "error",
          text:
            "We could not confirm whether your approval was recorded. " +
            "Refresh to see the current state before approving again.",
          requestId: requestIdOf(error),
        });
      } else {
        if (isHttp(error, 409, "job_change_not_acknowledged")) {
          setAcknowledgedJobHash(null);
        }
        if (isHttp(error, 409, "job_not_eligible")) {
          setJobNotEligible(true);
        }
        setNotice({
          tone: "error",
          text: messageFor(error, "Could not approve this application."),
          requestId: requestIdOf(error),
        });
        if (error.kind === "http" && error.status === 409) {
          await reloadQuietly();
        }
      }
    } finally {
      endAction();
    }
  }

  // Conditions shared by Generate, Edit and Approve.
  function canChangeContent(current: ApplicationRead): boolean {
    return (
      current.status !== "withdrawn" &&
      current.processing_status !== "pending" &&
      unknownOutcome === null &&
      busy === null &&
      draft === null
    );
  }

  function canGenerate(current: ApplicationRead): boolean {
    return canChangeContent(current) && current.generations_remaining > 0;
  }

  function canEdit(current: ApplicationRead): boolean {
    return (
      canChangeContent(current) &&
      confirming === null &&
      approvalConfirmation === null &&
      parseContent(current.content) !== null
    );
  }

  // Why Approve is unavailable, or null. "" disables it without a hint
  // (while another action is running).
  function approvalBlockedReason(current: ApplicationRead): string | null {
    if (busy !== null) return "";
    if (draft !== null) return "Save or cancel your edit before approving.";
    if (unknownOutcome !== null) return "Refresh to confirm the current state before approving.";
    if (current.processing_status === "pending") {
      return "Approval is available once generation has finished.";
    }
    if (parseContent(current.content) === null || current.content_hash === null) {
      return "This content cannot be approved because it cannot be displayed.";
    }
    if (jobNotEligible) {
      return "This job is no longer open for applications. Refresh to check again.";
    }
    if (confirming !== null) return "";
    if (
      needsJobAcknowledgement(current) &&
      acknowledgedJobHash !== current.live_job_hash
    ) {
      return "Confirm that you have reviewed the job changes to approve.";
    }
    return null;
  }

  // In-page links: confirm before leaving with unsaved changes. (The
  // router in App.tsx does not support blocking other navigation; the
  // browser's own warning covers reloads and closing the tab.)
  function guardLeave(event: MouseEvent) {
    if (unsavedWork && !window.confirm(LEAVE_WITH_CHANGES)) {
      event.preventDefault();
    }
  }

  if (loadFailure && !application) {
    if (loadFailure.notFound) {
      return <NotFound />;
    }
    return (
      <div className="application-detail">
        <BackLinks />
        <div className="application-notice application-notice-error" role="alert">
          <p>{loadFailure.message}</p>
          {loadFailure.requestId && (
            <p className="application-reference">Reference: {loadFailure.requestId}</p>
          )}
          <button
            type="button"
            onClick={() => {
              setLoadFailure(null);
              void load();
            }}
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  if (!application) {
    return (
      <div className="application-detail">
        <p className="application-detail-intro">Loading application...</p>
      </div>
    );
  }

  const isWithdrawn = application.status === "withdrawn";
  const isPending = application.processing_status === "pending";
  const hasContent = application.content !== null && application.content !== undefined;
  const content = parseContent(application.content);
  const generateAllowed = canGenerate(application);
  const editAllowed = canEdit(application);
  const approvalBlocked = approvalBlockedReason(application);

  return (
    <div className="application-detail" aria-busy={busy !== null}>
      <BackLinks onNavigate={guardLeave} />

      <header className="application-detail-header">
        <h1 className="application-detail-title">{application.job.job_title}</h1>
        <p className="application-detail-intro">
          {application.job.company_name || "Company not specified"}
          {" · "}
          {application.job.location || "Location not specified"}
        </p>
        <div className="application-detail-badges">
          <span className={`application-badge application-status-${application.status}`}>
            {labelFor(STATUS_LABELS, application.status)}
          </span>
          {!isWithdrawn && (
            <span className="application-badge application-processing">
              {labelFor(PROCESSING_LABELS, application.processing_status)}
            </span>
          )}
        </div>
      </header>

      <div aria-live="polite">
        {notice && (
          <div
            className={`application-notice application-notice-${notice.tone}`}
            role={notice.tone === "error" ? "alert" : "status"}
          >
            <p>{notice.text}</p>
            {notice.requestId && (
              <p className="application-reference">Reference: {notice.requestId}</p>
            )}
          </div>
        )}
      </div>

      {busy === "generating" && (
        <div className="application-notice application-notice-info" role="status">
          <p>
            <strong>Generating...</strong> This can take up to about 2 minutes.
            Please keep this page open.
          </p>
        </div>
      )}

      {unknownOutcome !== null && busy !== "generating" && (
        <div className="application-notice application-notice-warning">
          <p>
            <strong>Outcome unknown.</strong> We could not confirm whether{" "}
            {UNKNOWN_OUTCOME_NAMES[unknownOutcome]} completed. Generate, Edit,
            Approve and Withdraw are unavailable until you refresh. The details
            below are from before that request.
          </p>
        </div>
      )}

      {isPending && busy !== "generating" && (
        <div className="application-notice application-notice-info">
          <p>
            <strong>Content is being generated.</strong> This can take up to
            about 2 minutes. Use Refresh to check whether it has finished.
          </p>
          {application.current_approval && (
            <p>
              Your approval of version {application.current_approval.content_version}{" "}
              stays valid unless new content is saved.
            </p>
          )}
        </div>
      )}

      {!isWithdrawn && application.processing_status === "generation_interrupted" && (
        <div className="application-notice application-notice-warning">
          <p>{INTERRUPTED_MESSAGE}</p>
        </div>
      )}

      {isWithdrawn && (
        <div className="application-notice application-notice-neutral">
          <p>
            This application was withdrawn
            {application.withdrawn_at ? ` on ${formatDateTime(application.withdrawn_at)}` : ""}.
            It can no longer be changed.
          </p>
        </div>
      )}

      {!isWithdrawn && application.job_changes.length > 0 && (
        <div className="application-notice application-notice-warning">
          <p>
            <strong>The employer has changed this job</strong> since your
            application was prepared. Changed:{" "}
            {application.job_changes.map((group) => labelFor(JOB_CHANGE_LABELS, group)).join(", ")}.
            You will be asked to confirm this before approving.
          </p>
        </div>
      )}

      {!isWithdrawn && (
        <section className="application-actions" aria-label="Application actions">
          <p className="application-remaining">
            Generations remaining: <strong>{application.generations_remaining}</strong>
          </p>

          <div className="application-action-buttons">
            <button
              type="button"
              className="application-primary"
              onClick={() => setConfirming("generate")}
              disabled={!generateAllowed || confirming !== null || approvalConfirmation !== null}
            >
              {busy === "generating"
                ? "Generating..."
                : hasContent
                  ? "Regenerate"
                  : "Generate application"}
            </button>

            <button
              type="button"
              onClick={() => void refresh()}
              disabled={busy !== null}
            >
              {busy === "refreshing" ? "Refreshing..." : "Refresh"}
            </button>

            <button
              type="button"
              className="application-danger"
              onClick={() => setConfirming("withdraw")}
              disabled={
                busy !== null ||
                isPending ||
                unknownOutcome !== null ||
                draft !== null ||
                confirming !== null ||
                approvalConfirmation !== null
              }
            >
              {busy === "withdrawing" ? "Withdrawing..." : "Withdraw"}
            </button>
          </div>

          {application.generations_remaining <= 0 && (
            <p className="application-hint">
              You have used all the generations allowed for this application.
            </p>
          )}
          {isPending && (
            <p className="application-hint">
              Withdraw is available once generation has finished.
            </p>
          )}
          {draft !== null && (
            <p className="application-hint">
              Generate and Withdraw are available once you save or cancel your edit.
            </p>
          )}

          {confirming === "generate" && (
            <div
              className="application-confirm"
              role="alertdialog"
              aria-labelledby="confirm-generate-title"
              aria-describedby="confirm-generate-text"
              onKeyDown={(event) => {
                if (event.key === "Escape") setConfirming(null);
              }}
            >
              <h2 id="confirm-generate-title">
                {hasContent ? "Regenerate this application?" : "Generate this application?"}
              </h2>
              <div id="confirm-generate-text">
                <p>
                  This uses 1 of your{" "}
                  <strong>{application.generations_remaining}</strong> remaining
                  generations and can take up to about 2 minutes.
                </p>
                {hasContent && (
                  <p>It replaces the current cover letter and fit points.</p>
                )}
                {application.current_approval && (
                  <p>
                    If new content is saved, your current approval will be
                    cleared and you will need to approve again. If generation
                    does not complete, your approval stays as it is.
                  </p>
                )}
              </div>
              <div className="application-action-buttons">
                <button
                  type="button"
                  className="application-primary"
                  onClick={() => void generate()}
                  disabled={!generateAllowed}
                >
                  {hasContent ? "Regenerate" : "Generate"}
                </button>
                <button type="button" ref={cancelButton} onClick={() => setConfirming(null)}>
                  Cancel
                </button>
              </div>
            </div>
          )}

          {confirming === "withdraw" && (
            <div
              className="application-confirm"
              role="alertdialog"
              aria-labelledby="confirm-withdraw-title"
              aria-describedby="confirm-withdraw-text"
              onKeyDown={(event) => {
                if (event.key === "Escape") setConfirming(null);
              }}
            >
              <h2 id="confirm-withdraw-title">Withdraw this application?</h2>
              <p id="confirm-withdraw-text">
                This cannot be undone. You could then prepare a new application
                for this job.
              </p>
              <div className="application-action-buttons">
                <button
                  type="button"
                  className="application-danger"
                  onClick={() => void withdraw()}
                  disabled={busy !== null}
                >
                  Withdraw application
                </button>
                <button type="button" ref={cancelButton} onClick={() => setConfirming(null)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {outdatedDrafts.map((outdated) => (
        <OutdatedDraftNotice
          key={outdated.key}
          draft={outdated}
          currentVersion={application.content_version}
          onDiscard={() =>
            setOutdatedDrafts((previous) =>
              previous.filter((item) => item.key !== outdated.key),
            )
          }
        />
      ))}

      <section className="application-content" aria-labelledby="content-heading">
        <div className="application-content-heading">
          <h2 id="content-heading">
            {draft ? "Edit application content" : "Application content"}
          </h2>
          {!isWithdrawn && hasContent && draft === null && (
            <button
              type="button"
              ref={editButton}
              onClick={startEdit}
              disabled={!editAllowed}
            >
              Edit
            </button>
          )}
        </div>

        {!hasContent && (
          <p className="application-muted">
            {isWithdrawn
              ? "No content was generated for this application."
              : "No content yet. Generate it to get a draft cover letter and fit points based on your approved CV."}
          </p>
        )}

        {hasContent && content === null && (
          <p className="application-notice application-notice-error" role="alert">
            This content cannot be displayed.
          </p>
        )}

        {draft !== null ? (
          <ApplicationEditor
            draft={draft}
            onChange={setDraft}
            onSave={() => void save()}
            onCancel={cancelEdit}
            saving={busy === "saving"}
            saveBlockedReason={
              unknownOutcome !== null
                ? "Refresh to confirm the current state before saving. Your draft is kept."
                : busy !== null && busy !== "saving"
                  ? "Please wait for the current action to finish."
                  : null
            }
            clearsApprovalOfVersion={
              isApprovedVersion(application) && application.current_approval
                ? application.current_approval.content_version
                : null
            }
          />
        ) : (
          content && (
            <>
              {(application.processing_status === "generation_failed" ||
                application.processing_status === "generation_interrupted") && (
                <p className="application-muted">
                  The last generation did not complete; this is your previous content.
                </p>
              )}
              <ApplicationContentView
                content={content}
                evidenceSources={application.evidence_sources}
              />
            </>
          )
        )}
      </section>

      {!isWithdrawn && hasContent && (
        <ApplicationApproval
          application={application}
          acknowledgedJobHash={acknowledgedJobHash}
          onAcknowledge={setAcknowledgedJobHash}
          blockedReason={approvalBlocked}
          confirmation={approvalConfirmation}
          approving={busy === "approving"}
          onOpen={openApproval}
          onCancel={closeApproval}
          onConfirm={() => void approve()}
          cancelButtonRef={cancelButton}
          approvedNoticeRef={approvedNotice}
          onNavigate={guardLeave}
        />
      )}

      {sendingOn && <SendToEmployer application={application} onSent={() => setSentCount((n) => n + 1)} />}

      <ApplicationTracking key={sentCount} applicationId={applicationId} status={application.status} sendingOn={sendingOn} />

      <ApplicationHistory
        // A new history (closed, not loaded) whenever the application changes.
        key={application.updated_at}
        applicationId={applicationId}
        currentApprovalId={application.current_approval?.id ?? null}
      />
    </div>
  );
}

function BackLinks({ onNavigate }: { onNavigate?: (event: MouseEvent) => void }) {
  return (
    <nav className="application-back" aria-label="Application navigation">
      <Link to="/applications" onClick={onNavigate}>
        My applications
      </Link>
      {" · "}
      <Link to="/jobs" onClick={onNavigate}>
        Discover jobs
      </Link>
    </nav>
  );
}
