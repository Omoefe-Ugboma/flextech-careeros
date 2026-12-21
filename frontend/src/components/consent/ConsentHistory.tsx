import { useState, type ReactNode } from "react";

import { CONSENT_EVENT_LABELS, type ConsentPage, type HistoryQuery } from "../../lib/consentHistory";
import { errorMessage } from "../../lib/careerApi";
import { formatDate } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import type { Tone } from "../../lib/format";
import { Alert, Badge, Button, Card, EmptyState, Skeleton } from "../ui/primitives";

const PAGE_SIZE = 20;

const TONES: Record<string, Tone> = {
  requested: "blue",
  granted: "green",
  rejected: "gray",
  revoked: "amber",
};

interface Props<T extends { id: number; event_type: string; occurred_at: string }> {
  title: string;
  description?: string;
  load: (query: HistoryQuery, signal?: AbortSignal) => Promise<ConsentPage<T>>;
  // Who did it and to whom, for one event (audience-specific).
  describe: (event: T) => ReactNode;
  emptyText: string;
  deps?: unknown[];
}

// A paged, filterable timeline of consent events (newest first).
export default function ConsentHistory<T extends { id: number; event_type: string; occurred_at: string }>({
  title,
  description,
  load,
  describe,
  emptyText,
  deps = [],
}: Props<T>) {
  const [eventType, setEventType] = useState("");
  const [more, setMore] = useState<T[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");

  const state = useAsync(
    async (signal) => {
      const page = await load({ limit: PAGE_SIZE, event_type: eventType || undefined }, signal);
      if (!signal.aborted) {
        setMore([]);
        setMoreError("");
      }
      return page;
    },
    [eventType, ...deps],
    "Could not load the consent history.",
  );

  const items = state.data ? [...state.data.items, ...more] : [];
  const total = state.data?.total ?? 0;

  async function loadMore() {
    setLoadingMore(true);
    setMoreError("");
    try {
      const page = await load({ limit: PAGE_SIZE, offset: items.length, event_type: eventType || undefined });
      setMore((current) => [...current, ...page.items]);
    } catch (err) {
      setMoreError(errorMessage(err, "Could not load older entries. Please try again."));
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <Card
      title={title}
      description={description}
      actions={
        <label className="row text-sm">
          <select aria-label="Filter consent events" className="select" value={eventType} onChange={(e) => setEventType(e.target.value)}>
            <option value="">All events</option>
            {Object.entries(CONSENT_EVENT_LABELS).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>
        </label>
      }
      bodyClassName={items.length ? "" : "card-body"}
    >
      {state.status === "loading" && !state.data && (
        <div className="card-body stack" aria-label="Loading consent history"><Skeleton /><Skeleton width="70%" /></div>
      )}
      {state.error && !state.data && (
        <Alert tone="error" title="History unavailable" action={<button className="btn btn-secondary btn-sm" onClick={() => void state.reload()}>Try again</button>}>
          {state.error}
        </Alert>
      )}
      {state.data && items.length === 0 && (
        <EmptyState icon="lock" title="No consent activity yet">{emptyText}</EmptyState>
      )}
      {items.length > 0 && (
        <>
          <ul className="list" aria-label={title}>
            {items.map((event) => (
              <li key={event.id} className="list-item">
                <div className="row-between" style={{ alignItems: "flex-start", gap: 12 }}>
                  <div className="stack-xs">
                    <Badge tone={TONES[event.event_type] ?? "gray"}>{CONSENT_EVENT_LABELS[event.event_type] ?? event.event_type}</Badge>
                    <div className="text-sm">{describe(event)}</div>
                  </div>
                  <time className="text-xs text-muted" dateTime={event.occurred_at}>{formatDate(event.occurred_at)}</time>
                </div>
              </li>
            ))}
          </ul>
          <div className="card-body row-between text-sm text-muted">
            <span>Showing {items.length} of {total}</span>
            {items.length < total && (
              <Button size="sm" variant="secondary" loading={loadingMore} onClick={() => void loadMore()}>Load older entries</Button>
            )}
          </div>
          {moreError && <Alert tone="error">{moreError}</Alert>}
        </>
      )}
    </Card>
  );
}
