// Small, dependency-free SVG charts. Every chart has a text alternative
// (aria-label plus an accessible data table) so values are never only
// visual.

import { useId, useState } from "react";

export interface Datum {
  label: string;
  value: number;
  color?: string;
}

const PALETTE = ["#2754d9", "#079455", "#dc6803", "#6941c6", "#d92d20", "#98a2b3"];

// The wrapper is what hides it: a table never shrinks below its content, so a
// hidden table would still make a phone page scroll sideways.
function DataTable({ caption, data }: { caption: string; data: Datum[] }) {
  return (
    <div className="sr-only">
      <table>
        <caption>{caption}</caption>
        <tbody>
          {data.map((d) => (
            <tr key={d.label}>
              <th scope="row">{d.label}</th>
              <td>{d.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BarList({ data, caption, unit = "" }: { data: Datum[]; caption: string; unit?: string }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <div className="stack-sm" aria-label={caption}>
      {data.map((d, i) => (
        <div key={d.label} className="stack-sm" style={{ gap: 4 }}>
          <div className="row-between text-sm">
            <span className="text-secondary truncate">{d.label}</span>
            <span className="text-strong" style={{ fontVariantNumeric: "tabular-nums" }}>
              {d.value}
              {unit}
            </span>
          </div>
          <div className="progress" aria-hidden="true">
            <span style={{ width: `${(d.value / max) * 100}%`, background: d.color ?? PALETTE[i % PALETTE.length] }} />
          </div>
        </div>
      ))}
      <DataTable caption={caption} data={data} />
    </div>
  );
}

export function Donut({ data, caption, size = 150 }: { data: Datum[]; caption: string; size?: number }) {
  const total = data.reduce((sum, d) => sum + d.value, 0);
  const stroke = 18;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  return (
    <div className="row" style={{ gap: 20, flexWrap: "wrap" }}>
      <svg width={size} height={size} role="img" aria-label={`${caption}: ${data.map((d) => `${d.label} ${d.value}`).join(", ")}`}>
        <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
          <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="var(--gray-100)" strokeWidth={stroke} />
          {total > 0 &&
            data.map((d, i) => {
              const length = (d.value / total) * circumference;
              const segment = (
                <circle
                  key={d.label}
                  cx={size / 2}
                  cy={size / 2}
                  r={radius}
                  fill="none"
                  stroke={d.color ?? PALETTE[i % PALETTE.length]}
                  strokeWidth={stroke}
                  strokeDasharray={`${length} ${circumference - length}`}
                  strokeDashoffset={-offset}
                />
              );
              offset += length;
              return segment;
            })}
        </g>
        <text x="50%" y="48%" textAnchor="middle" fontSize="22" fontWeight="650" fill="var(--text)">
          {total}
        </text>
        <text x="50%" y="62%" textAnchor="middle" fontSize="11" fill="var(--text-muted)">
          total
        </text>
      </svg>
      <div className="legend" style={{ flexDirection: "column", gap: 8 }}>
        {data.map((d, i) => (
          <span key={d.label}>
            <i style={{ background: d.color ?? PALETTE[i % PALETTE.length] }} />
            {d.label}
            <strong style={{ color: "var(--text)", marginLeft: 4 }}>{d.value}</strong>
          </span>
        ))}
      </div>
    </div>
  );
}

export interface Series {
  name: string;
  color: string;
  points: { label: string; value: number }[];
}

export function ColumnChart({ series, caption, height = 200 }: { series: Series[]; caption: string; height?: number }) {
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const labels = series[0]?.points.map((p) => p.label) ?? [];
  const max = Math.max(1, ...series.flatMap((s) => s.points.map((p) => p.value)));
  const niceMax = max <= 4 ? 4 : Math.ceil(max / 4) * 4;
  const width = 640;
  const pad = { top: 10, right: 8, bottom: 26, left: 28 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const group = innerW / Math.max(1, labels.length);
  const barW = Math.max(2, Math.min(18, (group * 0.7) / Math.max(1, series.length)));
  const labelEvery = Math.ceil(labels.length / 8);

  return (
    <div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        role="img"
        aria-labelledby={`${id}-title`}
        onMouseLeave={() => setHover(null)}
      >
        <title id={`${id}-title`}>{caption}</title>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const y = pad.top + innerH * (1 - t);
          return (
            <g key={t}>
              <line x1={pad.left} x2={width - pad.right} y1={y} y2={y} className="chart-grid" />
              <text x={pad.left - 6} y={y + 4} textAnchor="end" className="chart-axis">
                {Math.round(niceMax * t)}
              </text>
            </g>
          );
        })}
        {labels.map((label, i) => {
          const x0 = pad.left + group * i + (group - barW * series.length) / 2;
          return (
            <g key={label} onMouseEnter={() => setHover(i)}>
              <rect x={pad.left + group * i} y={pad.top} width={group} height={innerH} fill={hover === i ? "var(--gray-50)" : "transparent"} />
              {series.map((s, si) => {
                const v = s.points[i]?.value ?? 0;
                const h = (v / niceMax) * innerH;
                return <rect key={s.name} x={x0 + si * barW} y={pad.top + innerH - h} width={barW - 1} height={Math.max(h, v > 0 ? 2 : 0)} rx={2} fill={s.color} />;
              })}
              {i % labelEvery === 0 && (
                <text x={pad.left + group * i + group / 2} y={height - 8} textAnchor="middle" className="chart-axis">
                  {label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="row-between" style={{ minHeight: 22 }}>
        <div className="legend">
          {series.map((s) => (
            <span key={s.name}>
              <i style={{ background: s.color }} />
              {s.name}
            </span>
          ))}
        </div>
        {hover !== null && (
          <span className="text-xs text-secondary">
            {labels[hover]}: {series.map((s) => `${s.name} ${s.points[hover]?.value ?? 0}`).join(" · ")}
          </span>
        )}
      </div>
      <div className="sr-only">
        <table>
          <caption>{caption}</caption>
          <thead>
            <tr>
              <th>Period</th>
              {series.map((s) => (
                <th key={s.name}>{s.name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {labels.map((label, i) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                {series.map((s) => (
                  <td key={s.name}>{s.points[i]?.value ?? 0}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function Funnel({ data, caption }: { data: Datum[]; caption: string }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <div className="stack-sm" aria-label={caption}>
      {data.map((d, i) => (
        <div key={d.label} className="row" style={{ gap: 12 }}>
          <span className="text-sm text-secondary" style={{ width: 92, flex: "none" }}>
            {d.label}
          </span>
          <div style={{ flex: 1, background: "var(--gray-50)", borderRadius: 6, height: 26, position: "relative" }}>
            <div
              style={{
                width: `${Math.max(d.value > 0 ? 4 : 0, (d.value / max) * 100)}%`,
                height: "100%",
                borderRadius: 6,
                background: d.color ?? PALETTE[i % PALETTE.length],
                opacity: 0.9,
                transition: "width 400ms var(--ease)",
              }}
            />
          </div>
          <span className="text-strong" style={{ width: 28, textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
            {d.value}
          </span>
        </div>
      ))}
      <DataTable caption={caption} data={data} />
    </div>
  );
}
