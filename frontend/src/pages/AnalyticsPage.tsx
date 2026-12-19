import { useState } from "react";

import { BarList, ColumnChart, Donut, Funnel } from "../components/ui/Charts";
import Icon from "../components/ui/Icon";
import { Alert, Button, Card, EmptyState, PageHeader, PageSkeleton } from "../components/ui/primitives";
import { getAnalytics } from "../lib/careerApi";
import { titleCase } from "../lib/format";
import { useAsync } from "../lib/useAsync";
import type { SeriesPoint } from "../types/career";

const PERIODS = [7, 30, 90, 365] as const;

const BAND_COLORS: Record<string, string> = {
  "75-100": "#079455",
  "50-74": "#2e6be6",
  "25-49": "#dc6803",
  "0-24": "#d92d20",
  unscored: "#98a2b3",
};

function label(period: string, days: number): string {
  const date = new Date(`${period}T00:00:00`);
  if (Number.isNaN(date.getTime())) return period;
  return days > 31
    ? date.toLocaleDateString(undefined, { day: "numeric", month: "short" })
    : date.toLocaleDateString(undefined, { weekday: days <= 7 ? "short" : undefined, day: "numeric", month: days <= 7 ? undefined : "short" });
}

const points = (series: SeriesPoint[], days: number) => series.map((p) => ({ label: label(p.period, days), value: p.count }));

export default function AnalyticsPage() {
  const [days, setDays] = useState<(typeof PERIODS)[number]>(30);
  const state = useAsync((signal) => getAnalytics(days, signal), [days], "Could not load analytics.");
  const data = state.data;

  if (state.status === "loading" && !data) return <PageSkeleton />;

  const totals = data?.totals ?? {};
  const anything = data && (totals.cv_uploads || totals.matches_run || totals.applications_created || data.application_status.some((s) => s.count));

  return (
    <div className="stack-lg">
      <PageHeader
        title="Analytics"
        description="Your own job-search activity, computed from your records. Nothing is sampled or estimated."
        actions={
          <div className="segmented" role="group" aria-label="Period">
            {PERIODS.map((p) => (
              <button key={p} type="button" aria-pressed={days === p} onClick={() => setDays(p)}>
                {p === 365 ? "12 months" : `${p} days`}
              </button>
            ))}
          </div>
        }
      />

      {state.error && <Alert tone="error" action={<Button size="sm" variant="secondary" onClick={() => void state.reload()} style={{ marginTop: 8 }}>Try again</Button>}>{state.error}</Alert>}

      {data && !anything && (
        <Card><EmptyState icon="chart" title="No activity in this period">Upload a CV, match jobs or prepare applications and your activity appears here.</EmptyState></Card>
      )}

      {data && anything && (
        <>
          <div className="grid-3" aria-busy={state.status === "loading"}>
            {[
              { key: "cv_uploads", label: "CVs uploaded", icon: "file" as const, tone: "" },
              { key: "matches_run", label: "Match assessments", icon: "target" as const, tone: "violet" },
              { key: "applications_created", label: "Applications started", icon: "send" as const, tone: "green" },
            ].map((s) => (
              <div key={s.key} className="card stat">
                <span className={`stat-icon ${s.tone}`}><Icon name={s.icon} size={20} /></span>
                <div>
                  <div className="stat-label">{s.label}</div>
                  <div className="stat-value">{totals[s.key] ?? 0}</div>
                  <div className="stat-meta">In the last {days === 365 ? "12 months" : `${days} days`}</div>
                </div>
              </div>
            ))}
          </div>

          <Card title="Activity over time" description={days > 31 ? "Weekly totals" : "Daily totals"}>
            <ColumnChart
              caption="Activity over time"
              series={[
                { name: "CVs uploaded", color: "#2e6be6", points: points(data.cv_uploads, days) },
                { name: "Match assessments", color: "#7a5af8", points: points(data.matches_run, days) },
                { name: "Applications started", color: "#079455", points: points(data.applications_created, days) },
              ]}
            />
          </Card>

          <div className="grid-2">
            <Card title="Application pipeline" description="Applications by stage, from your own tracking records.">
              <Funnel
                caption="Application pipeline"
                data={[
                  { label: "Started", value: data.application_status.reduce((n, s) => n + s.count, 0) },
                  { label: "Approved", value: data.application_status.find((s) => s.key === "approved")?.count ?? 0 },
                  ...data.application_stages.filter((s) => s.key !== "note").map((s) => ({ label: titleCase(s.key), value: s.count })),
                ]}
              />
            </Card>
            <Card title="Match score distribution" description="Your latest score for each job you matched.">
              <Donut caption="Match score bands" data={data.match_score_bands.map((b) => ({ label: b.key === "unscored" ? "Not scored" : `${b.key}%`, value: b.count, color: BAND_COLORS[b.key] }))} />
            </Card>
          </div>

          <div className="grid-2">
            <Card title="Application status">
              <BarList caption="Applications by status" data={data.application_status.map((s) => ({ label: titleCase(s.key), value: s.count }))} />
            </Card>
            <Card title="Interview readiness" description="Practice answers across all preparations.">
              <BarList
                caption="Interview answers by readiness"
                data={data.interview_readiness.map((s) => ({ label: titleCase(s.key), value: s.count, color: s.key === "ready" ? "#079455" : s.key === "practising" ? "#dc6803" : "#98a2b3" }))}
              />
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
