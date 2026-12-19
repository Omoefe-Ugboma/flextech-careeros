// Display helpers shared by pages.

export type Tone = "gray" | "blue" | "green" | "amber" | "red" | "violet" | "navy";

export function initials(text: string | null | undefined): string {
  const parts = (text ?? "").replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?";
}

export const SOURCE_LABELS: Record<string, { label: string; tone: Tone; help: string }> = {
  employer: { label: "Employer posting", tone: "green", help: "Posted by a verified organisation on CareerOS." },
  manual: { label: "Manually added", tone: "blue", help: "Entered by a CareerOS user." },
  imported: { label: "Imported", tone: "violet", help: "Imported from an external job provider." },
  synthetic: { label: "Synthetic demo", tone: "amber", help: "Development fixture: not a real vacancy." },
};


export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function relativeTime(value: string | null | undefined, now: number = Date.now()): string {
  if (!value) return "";
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return "";
  const seconds = Math.round((now - time) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} d ago`;
  return formatDate(value);
}

export function formatScore(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${Math.round(value)}%`;
}

export function titleCase(value: string): string {
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function todayISO(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 10);
}

// When a notification happened, or for a follow-up reminder the day it
// is due (sent as midnight UTC on that date, so shown in UTC).
export function notificationWhen(kind: string, occurredAt: string, now: number = Date.now()): string {
  if (kind !== "reminder") return relativeTime(occurredAt, now);
  const date = new Date(occurredAt);
  if (Number.isNaN(date.getTime())) return "";
  return `Due ${date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" })}`;
}
