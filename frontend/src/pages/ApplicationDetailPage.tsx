import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  generateApplication,
  getApplication,
  messageFor,
  parseContent,
  requestIdOf,
  toApiError,
  withdrawApplication,
  type ApiError,
} from "../lib/applicationsApi";
import {
  JOB_CHANGE_LABELS,
  PROCESSING_LABELS,
  STATUS_LABELS,
  formatDateTime,
  labelFor,
  sectionLabel,
} from "../lib/applicationLabels";
import type { ApplicationRead } from "../types/application";
import "./ApplicationShared.css";
import "./ApplicationDetailPage.css";

// Generation safety, per browser tab and in memory only (never browser
// storage, so nothing about an application outlives the tab).
//
// generationsInFlight: applications with a generate request from this
// tab still waiting for its response. No second request is sent while
// one is waiting.
//
// unknownOutcomes: applications whose last generate request ended
// without a usable response (timeout, lost connection, server error, or
// the page was left). The server may still be generating, or may have
// finished either way, so Generate stays disabled until the candidate
// refreshes successfully. Without this, a failed generation (which
// leaves content_version unchanged) could be repeated by accident and
// use another attempt.
const generationsInFlight = new Set<number>();
const unknownOutcomes = new Set<number>();

type Notice = {
  tone: "error" | "info" | "success";
  text: string;
  requestId?: string | null;
};

type Busy = "generating" | "refreshing" | "withdrawing" | null;
type Confirming = "generate" | "withdraw" | null;

type LoadFailure = {
  notFound: boolean;
  message: string;
  requestId: string | null;
};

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
    <main className="application-detail">
      <h1 className="application-detail-title">Application not found</h1>
      <p className="application-detail-intro">
        This application could not be found.{" "}
        <Link to="/applications">Back to my applications</Link>
      </p>
    </main>
  );
}

// Generation is "outcome unknown" unless the server answered with a
// client error (4xx), which means it refused and nothing started.
function outcomeIsUnknown(error: ApiError): boolean {
  return error.kind !== "http" || error.status >= 500;
}

function ApplicationDetail({ applicationId }: { applicationId: number }) {
  const [application, setApplication] = useState<ApplicationRead | null>(null);
  const [loadFailure, setLoadFailure] = useState<LoadFailure | null>(null);
  const [busy, setBusy] = useState<Busy>(null);
  const [confirming, setConfirming] = useState<Confirming>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [outcomeUnknown, setOutcomeUnknown] = useState(() =>
    unknownOutcomes.has(applicationId),
  );

  // Set synchronously, so a double click cannot start two actions
  // before React re-renders with the buttons disabled.
  const busyRef = useRef(false);
  const generateController = useRef<AbortController | null>(null);
  const cancelButton = useRef<HTMLButtonElement | null>(null);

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

  useEffect(() => {
    if (confirming) {
      cancelButton.current?.focus();
    }
  }, [confirming]);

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

  // Refresh: GET only. It never starts or repeats a generation and so
  // never uses a generation attempt.
  async function refresh() {
    if (!beginAction("refreshing")) {
      return;
    }
    try {
      const fresh = await getApplication(applicationId);
      setApplication(fresh);
      unknownOutcomes.delete(applicationId);
      setOutcomeUnknown(false);
      setNotice({
        tone: "info",
        text:
          fresh.processing_status === "pending"
            ? "Still generating. Refresh again in a moment."
            : "Updated with the latest state.",
      });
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
      setApplication(await getApplication(applicationId));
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
      setApplication(result);
      setNotice(
        result.processing_status === "generated"
          ? { tone: "success", text: "Your application content is ready. Review it below." }
          : result.processing_status === "generation_failed"
            ? {
                tone: "error",
                text: "Generation did not complete. Any previous content is unchanged.",
              }
            : { tone: "info", text: "Generation is still running. Refresh to check." },
      );
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
        // Never retried automatically.
        unknownOutcomes.add(applicationId);
        setOutcomeUnknown(true);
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
    if (!application || !beginAction("withdrawing")) {
      return;
    }
    setConfirming(null);

    try {
      setApplication(await withdrawApplication(applicationId));
      setNotice({ tone: "success", text: "Your application has been withdrawn." });
    } catch (err) {
      const error = toApiError(err);

      if (outcomeIsUnknown(error)) {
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

  function canGenerate(current: ApplicationRead): boolean {
    return (
      current.status !== "withdrawn" &&
      current.processing_status !== "pending" &&
      current.generations_remaining > 0 &&
      !outcomeUnknown &&
      busy === null
    );
  }

  if (loadFailure && !application) {
    if (loadFailure.notFound) {
      return <NotFound />;
    }
    return (
      <main className="application-detail">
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
      </main>
    );
  }

  if (!application) {
    return (
      <main className="application-detail">
        <p className="application-detail-intro">Loading application...</p>
      </main>
    );
  }

  const isWithdrawn = application.status === "withdrawn";
  const isPending = application.processing_status === "pending";
  const hasContent = application.content !== null && application.content !== undefined;
  const content = parseContent(application.content);
  const generateAllowed = canGenerate(application);

  return (
    <main className="application-detail" aria-busy={busy !== null}>
      <BackLinks />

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

      {outcomeUnknown && busy !== "generating" && (
        <div className="application-notice application-notice-warning">
          <p>
            <strong>Generation outcome unknown.</strong> Generate is
            unavailable until you refresh. The details below are from before
            that request.
          </p>
        </div>
      )}

      {isPending && busy !== "generating" && (
        <div className="application-notice application-notice-info">
          <p>
            <strong>Content is being generated.</strong> This can take up to
            about 2 minutes. Use Refresh to check whether it has finished.
          </p>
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

      {application.current_approval && (
        <div className="application-notice application-notice-success">
          <p>
            You approved version {application.current_approval.content_version} on{" "}
            {formatDateTime(application.current_approval.approved_at)}. Nothing has
            been sent to the employer.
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
              disabled={!generateAllowed || confirming !== null}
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
              disabled={busy !== null || isPending || confirming !== null}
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
                  <p>Your current approval will be cleared, and you will need to approve again.</p>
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

      <section className="application-content" aria-labelledby="content-heading">
        <h2 id="content-heading">Application content</h2>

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

        {content && (
          <>
            {application.processing_status === "generation_failed" && (
              <p className="application-muted">
                The last generation did not complete; this is your previous content.
              </p>
            )}

            <h3>Cover letter</h3>
            <div className="application-cover-letter">{content.cover_letter}</div>

            <h3>How you fit the role</h3>
            {content.fit_points.length === 0 ? (
              <p className="application-muted">No fit points.</p>
            ) : (
              <ol className="application-fit-points">
                {content.fit_points.map((point) => (
                  <li key={point.id}>
                    <p className="application-fit-statement">{point.text}</p>
                    <p className="application-fit-requirement">
                      Requirement: {point.requirement.text}
                    </p>
                    {point.evidence.length > 0 && (
                      <ul className="application-evidence">
                        {point.evidence.map((reference, index) => {
                          const source = application.evidence_sources[reference.source_id];
                          return (
                            <li key={`${reference.source_id}-${index}`}>
                              <q>{reference.quote}</q>
                              <span className="application-evidence-source">
                                {" "}
                                From your CV:{" "}
                                {source ? sectionLabel(source.section) : "CV entry"}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </section>
    </main>
  );
}

function BackLinks() {
  return (
    <nav className="application-back" aria-label="Application navigation">
      <Link to="/applications">My applications</Link>
      {" · "}
      <Link to="/jobs">Discover jobs</Link>
    </nav>
  );
}
