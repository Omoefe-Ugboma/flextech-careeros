import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router-dom";

import Icon, { type IconName } from "./Icon";
import { SOURCE_LABELS, type Tone } from "../../lib/format";

// ------------------------------------------------------------ PageHeader

export function PageHeader({
  title,
  description,
  eyebrow,
  actions,
}: {
  title: string;
  description?: ReactNode;
  eyebrow?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        {eyebrow && <span className="page-eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

// -------------------------------------------------------------- Card

export function Card({
  title,
  description,
  actions,
  children,
  footer,
  className = "",
  bodyClassName = "card-body",
}: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-header">
          <div>
            {title && <h2>{title}</h2>}
            {description && <p>{description}</p>}
          </div>
          {actions}
        </div>
      )}
      {children !== undefined && <div className={bodyClassName}>{children}</div>}
      {footer && <div className="card-footer">{footer}</div>}
    </section>
  );
}

// ---------------------------------------------------------- StatCard

export function StatCard({
  label,
  value,
  meta,
  icon,
  tone = "blue",
  href,
}: {
  label: string;
  value: ReactNode;
  meta?: ReactNode;
  icon: IconName;
  tone?: "blue" | "green" | "amber" | "violet" | "red";
  href?: string;
}) {
  const body = (
    <div className="stat">
      <span className={`stat-icon ${tone === "blue" ? "" : tone}`}>
        <Icon name={icon} size={20} />
      </span>
      <div>
        <div className="stat-label">{label}</div>
        <div className="stat-value">{value}</div>
        {meta && <div className="stat-meta">{meta}</div>}
      </div>
    </div>
  );
  return href ? (
    <Link to={href} className="card card-interactive" style={{ color: "inherit", textDecoration: "none" }}>
      {body}
    </Link>
  ) : (
    <div className="card">{body}</div>
  );
}

// ------------------------------------------------------------ Badge

export function Badge({ tone = "gray", dot, children }: { tone?: Tone; dot?: boolean; children: ReactNode }) {
  return <span className={`badge ${tone === "gray" ? "" : `badge-${tone}`} ${dot ? "badge-dot" : ""}`}>{children}</span>;
}

// ------------------------------------------------------------ Alert

const ALERT_ICONS: Record<string, IconName> = {
  info: "info",
  success: "checkCircle",
  warning: "alert",
  error: "error",
};

export function Alert({
  tone = "info",
  title,
  children,
  action,
}: {
  tone?: "info" | "success" | "warning" | "error";
  title?: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={`alert ${tone === "info" ? "" : `alert-${tone}`}`} role={tone === "error" ? "alert" : "status"}>
      <Icon name={ALERT_ICONS[tone]} size={18} />
      <div className="alert-body">
        {title && <div className="alert-title">{title}</div>}
        {children && <div>{children}</div>}
        {action}
      </div>
    </div>
  );
}

// ---------------------------------------------------------- Spinner / Button

export function Spinner({ label }: { label?: string }) {
  return (
    <>
      <span className="spinner" aria-hidden="true" />
      {label && <span className="sr-only">{label}</span>}
    </>
  );
}

export function Button({
  variant = "primary",
  size,
  loading,
  icon,
  children,
  className = "",
  type = "button",
  ...rest
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "danger-solid";
  size?: "sm" | "lg";
  loading?: boolean;
  icon?: IconName;
}) {
  const classes = [
    "btn",
    variant === "primary" ? "" : `btn-${variant}`,
    size ? `btn-${size}` : "",
    className,
  ].join(" ");
  return (
    <button type={type} className={classes} disabled={loading || rest.disabled} aria-busy={loading || undefined} {...rest}>
      {loading ? <Spinner /> : icon ? <Icon name={icon} size={size === "sm" ? 15 : 16} /> : null}
      {children}
    </button>
  );
}

// ------------------------------------------------------- EmptyState

export function EmptyState({
  icon = "inbox",
  title,
  children,
  action,
}: {
  icon?: IconName;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon name={icon} size={22} />
      </span>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

// ---------------------------------------------------------- Skeleton

export function Skeleton({ width = "100%", height = 14, style }: { width?: number | string; height?: number; style?: React.CSSProperties }) {
  return <span className="skeleton" style={{ width, height, ...style }} aria-hidden="true" />;
}

export function SkeletonCard({ lines = 3 }: { lines?: number }) {
  return (
    <div className="card card-body stack-sm" aria-busy="true" aria-label="Loading">
      <Skeleton width="40%" height={16} />
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} width={`${90 - i * 12}%`} />
      ))}
    </div>
  );
}

export function PageSkeleton() {
  return (
    <div className="stack-lg" aria-busy="true" aria-label="Loading">
      <div className="stack-sm">
        <Skeleton width={220} height={26} />
        <Skeleton width={360} />
      </div>
      <div className="grid-4">
        {[0, 1, 2, 3].map((i) => (
          <SkeletonCard key={i} lines={1} />
        ))}
      </div>
      <SkeletonCard lines={5} />
    </div>
  );
}

// ------------------------------------------------------------ Modal

export function Modal({
  title,
  description,
  children,
  footer,
  onClose,
  wide,
}: {
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  // Callers often pass a new onClose on every render; reading it through a
  // ref keeps the effect to mount/unmount, so focus is not pulled back to
  // the panel (and away from the field being typed in) on each render.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onCloseRef.current();
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previous?.focus?.();
    };
  }, []);

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={panelRef}
        className={`modal ${wide ? "modal-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
        tabIndex={-1}
      >
        <div className="modal-header">
          <div className="row-between">
            <h2 id="modal-title">{title}</h2>
            <button type="button" className="btn btn-ghost btn-icon btn-sm" onClick={onClose} aria-label="Close">
              <Icon name="x" size={16} />
            </button>
          </div>
          {description && <p>{description}</p>}
        </div>
        {children && <div className="modal-body">{children}</div>}
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------- ScoreRing

export function ScoreRing({ value, size = 56, stroke = 5 }: { value: number | null; size?: number; stroke?: number }) {
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const pct = value === null ? 0 : Math.max(0, Math.min(100, value));
  const color = value === null ? "var(--gray-300)" : pct >= 75 ? "var(--green-600)" : pct >= 50 ? "var(--blue-500)" : pct >= 25 ? "var(--amber-600)" : "var(--red-600)";
  return (
    <span className="score-ring" style={{ width: size, height: size }} role="img" aria-label={value === null ? "Not scored" : `${Math.round(pct)} percent match`}>
      <svg width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="var(--gray-100)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - pct / 100)}
          style={{ transition: "stroke-dashoffset 500ms var(--ease)" }}
        />
      </svg>
      <span className="score-ring-value" style={{ fontSize: size * 0.26 }}>
        {value === null ? "–" : `${Math.round(pct)}%`}
      </span>
    </span>
  );
}

export function ProgressBar({ value, tone }: { value: number; tone?: "green" | "amber" }) {
  return (
    <div className={`progress ${tone ?? ""}`} role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}

export function SourceBadge({ source }: { source: string }) {
  const info = SOURCE_LABELS[source] ?? { label: source, tone: "gray" as Tone, help: "" };
  return (
    <span title={info.help} className="source-badge">
      <Badge tone={info.tone} dot>
        {info.label}
      </Badge>
    </span>
  );
}
