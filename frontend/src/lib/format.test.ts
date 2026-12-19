import { describe, expect, it } from "vitest";

import { formatDate, formatScore, initials, notificationWhen, relativeTime, SOURCE_LABELS, titleCase, todayISO } from "./format";

describe("initials", () => {
  it.each([
    ["Ada Lovelace", "AL"],
    ["ada.lovelace@example.com", "AL"],
    ["grace", "G"],
    ["", "?"],
    [null, "?"],
  ])("%s → %s", (input, expected) => {
    expect(initials(input)).toBe(expected);
  });
});

describe("relativeTime", () => {
  const now = Date.parse("2026-12-19T12:00:00Z");
  it.each([
    ["2026-12-19T11:59:30Z", "just now"],
    ["2026-12-19T11:45:00Z", "15 min ago"],
    ["2026-12-19T09:00:00Z", "3 h ago"],
    ["2026-12-16T12:00:00Z", "3 d ago"],
  ])("%s → %s", (value, expected) => {
    expect(relativeTime(value, now)).toBe(expected);
  });

  it("falls back to a date after a week", () => {
    expect(relativeTime("2026-11-01T12:00:00Z", now)).toBe(formatDate("2026-11-01T12:00:00Z"));
  });

  it.each([[null], [""], ["not a date"]])("is empty for %s", (value) => {
    expect(relativeTime(value, now)).toBe("");
  });
});

describe("formatting", () => {
  it("formats scores and missing scores", () => {
    expect(formatScore(72.6)).toBe("73%");
    expect(formatScore(0)).toBe("0%");
    expect(formatScore(null)).toBe("–");
    expect(formatScore(undefined)).toBe("–");
  });

  it("title-cases snake_case values", () => {
    expect(titleCase("full_time")).toBe("Full time");
    expect(titleCase("system_design")).toBe("System design");
  });

  it("gives an empty string for invalid dates", () => {
    expect(formatDate("nope")).toBe("");
    expect(formatDate(null)).toBe("");
  });

  it("returns today as a local ISO date", () => {
    expect(todayISO()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("labels every job source and marks synthetic data as not real", () => {
    expect(Object.keys(SOURCE_LABELS).sort()).toEqual(["employer", "imported", "manual", "synthetic"]);
    expect(SOURCE_LABELS.synthetic.help).toMatch(/not a real vacancy/);
  });
});

describe("notificationWhen", () => {
  const now = Date.parse("2026-12-19T12:00:00Z");

  it("shows a reminder's due date, never a time since midnight UTC", () => {
    const text = notificationWhen("reminder", "2026-12-19T00:00:00Z", now);
    expect(text.startsWith("Due ")).toBe(true);
    expect(text).toContain("19");
    expect(text).not.toMatch(/ago/);
  });

  it("uses relative time for other notifications", () => {
    expect(notificationWhen("application", "2026-12-19T11:45:00Z", now)).toBe("15 min ago");
  });
});
