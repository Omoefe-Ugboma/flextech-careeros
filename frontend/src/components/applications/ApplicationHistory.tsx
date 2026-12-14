import { useEffect, useId, useRef, useState } from "react";

import {
  getApplicationHistory,
  messageFor,
  parseContent,
  requestIdOf,
  toApiError,
} from "../../lib/applicationsApi";
import { describeEvent, formatDateTime } from "../../lib/applicationLabels";
import type { ApplicationHistory as History } from "../../types/application";
import ApplicationContentView from "./ApplicationContentView";
import "./ApplicationReview.css";

type LoadState =
  | { kind: "closed" }
  | { kind: "loading" }
  | { kind: "error"; message: string; requestId: string | null }
  | { kind: "ready"; history: History };

type Props = {
  applicationId: number;
  currentApprovalId: number | null;
};

// Approvals and activity, read only. Loaded only when the candidate asks
// for it. The page gives this component a new key whenever the
// application changes, so a history from before a change is never kept.
export default function ApplicationHistory({ applicationId, currentApprovalId }: Props) {
  const id = useId();
  const [state, setState] = useState<LoadState>({ kind: "closed" });
  const controller = useRef<AbortController | null>(null);
  const open = state.kind !== "closed";

  useEffect(() => () => controller.current?.abort(), []);

  async function load() {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setState({ kind: "loading" });

    try {
      const history = await getApplicationHistory(applicationId, current.signal);
      setState({ kind: "ready", history });
    } catch (err) {
      const error = toApiError(err);
      if (error.kind === "cancelled") {
        return;
      }
      setState({
        kind: "error",
        message: messageFor(error, "Could not load the history."),
        requestId: requestIdOf(error),
      });
    }
  }

  function toggle() {
    if (open) {
      controller.current?.abort();
      setState({ kind: "closed" });
    } else {
      void load();
    }
  }

  return (
    <section className="application-history" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>History</h2>
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        aria-controls={`${id}-panel`}
      >
        {open ? "Hide history" : "Show history"}
      </button>

      <div id={`${id}-panel`} hidden={!open}>
        {state.kind === "loading" && <p role="status">Loading history...</p>}

        {state.kind === "error" && (
          <div className="application-notice application-notice-error" role="alert">
            <p>{state.message}</p>
            {state.requestId && (
              <p className="application-reference">Reference: {state.requestId}</p>
            )}
            <button type="button" onClick={() => void load()}>
              Try again
            </button>
          </div>
        )}

        {state.kind === "ready" && (
          <>
            <h3>Approvals</h3>
            {state.history.approvals.length === 0 ? (
              <p className="application-muted">No version has been approved yet.</p>
            ) : (
              <ol className="application-history-list" reversed>
                {[...state.history.approvals].reverse().map((approval) => {
                  const content = parseContent(approval.approved_content);
                  return (
                    <li key={approval.id}>
                      <p className="application-history-title">
                        Version {approval.content_version} approved on{" "}
                        {formatDateTime(approval.approved_at)}
                        {approval.id === currentApprovalId && (
                          <span className="application-badge application-status-approved">
                            Current approval
                          </span>
                        )}
                      </p>
                      <details>
                        <summary>Show the approved content</summary>
                        {content ? (
                          <ApplicationContentView
                            content={content}
                            evidenceSources={null}
                            headingLevel={4}
                          />
                        ) : (
                          <p className="application-muted">
                            This approved content cannot be displayed.
                          </p>
                        )}
                      </details>
                    </li>
                  );
                })}
              </ol>
            )}

            <h3>Activity</h3>
            <p className="application-muted">Most recent first.</p>
            {state.history.events.length === 0 ? (
              <p className="application-muted">No activity recorded.</p>
            ) : (
              <ol className="application-history-list" reversed>
                {[...state.history.events].reverse().map((event) => {
                  const description = describeEvent(event.event_type, event.details);
                  return (
                    <li key={event.id}>
                      <p className="application-history-title">{description.title}</p>
                      {description.detail && (
                        <p className="application-history-detail">{description.detail}</p>
                      )}
                      <p className="application-history-time">
                        {formatDateTime(event.occurred_at)}
                      </p>
                    </li>
                  );
                })}
              </ol>
            )}
          </>
        )}
      </div>
    </section>
  );
}
