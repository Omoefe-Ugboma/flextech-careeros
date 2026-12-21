import { useEffect, useState } from "react";

import { errorMessage } from "../../lib/careerApi";
import {
  blockedText,
  failureReasonText,
  OUTCOME_LABELS,
  type RetryStatus,
} from "../../lib/extractionRetry";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { Alert, Button } from "../ui/primitives";

interface Props {
  title: string;
  reason: string | null | undefined;
  // What the user can do instead when a retry will not help.
  fallback: string;
  loadStatus: (signal: AbortSignal) => Promise<RetryStatus>;
  retry: () => Promise<void>;
  // Changes when the item changes, to reload the status.
  version: unknown;
}

// A failed extraction: why it failed, a Retry button the server's policy
// controls, and the attempt history.
export default function ExtractionRetry({ title, reason, fallback, loadStatus, retry, version }: Props) {
  const status = useAsync(loadStatus, [version], "Could not load the retry status.");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showHistory, setShowHistory] = useState(false);

  async function run() {
    setBusy(true);
    setError("");
    try {
      await retry();
    } catch (err) {
      setError(errorMessage(err, "The retry did not start. Please try again."));
      await status.reload();
    } finally {
      setBusy(false);
    }
  }

  const data = status.data;
  const blocked = data ? blockedText(data) : null;

  // When the server says to wait, check again once the wait is over.
  const waitSeconds = data?.blocked_reason === "cooling_down" ? data.retry_after_seconds : null;
  const { reload } = status;
  useEffect(() => {
    if (!waitSeconds) return;
    const timer = window.setTimeout(() => void reload(), waitSeconds * 1000 + 250);
    return () => window.clearTimeout(timer);
  }, [waitSeconds, reload]);

  return (
    <Alert tone="error" title={title}>
      <div className="stack-sm">
        <p style={{ margin: 0 }}>{failureReasonText(reason)}</p>
        {data && (
          <>
            {data.can_retry ? (
              <div className="row-wrap">
                <Button size="sm" icon="refresh" loading={busy} onClick={() => void run()}>
                  {busy ? "Trying again…" : "Try again"}
                </Button>
                <span className="text-sm text-muted">
                  {data.retries_allowed - data.retries_used} of {data.retries_allowed} retries left.
                </span>
              </div>
            ) : (
              <p className="text-sm" style={{ margin: 0 }}>
                {blocked} {data.blocked_reason !== "cooling_down" ? fallback : ""}
              </p>
            )}
            {data.attempts.length > 0 && (
              <div>
                <button type="button" className="btn btn-ghost btn-sm" aria-expanded={showHistory} onClick={() => setShowHistory((v) => !v)}>
                  {showHistory ? "Hide attempts" : `Show attempts (${data.attempts.length})`}
                </button>
                {showHistory && (
                  <ol className="list text-sm" aria-label="Extraction attempts">
                    {data.attempts.map((a, i) => (
                      <li key={`${a.attempt}-${i}`} className="list-item">
                        <span className="text-strong">{OUTCOME_LABELS[a.outcome] ?? a.outcome}</span>
                        {" · "}
                        {a.trigger === "retry" ? "retry" : "automatic"} · {formatDate(a.finished_at)}
                        {a.failure_reason && <div className="text-muted">{failureReasonText(a.failure_reason)}</div>}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </>
        )}
        {status.error && !data && <p className="text-sm" style={{ margin: 0 }}>{status.error}</p>}
        {error && <p className="text-sm" role="alert" style={{ margin: 0 }}>{error}</p>}
      </div>
    </Alert>
  );
}
