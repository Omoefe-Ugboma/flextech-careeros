// Shared helpers for the browser acceptance suite. Synthetic accounts
// only: see backend/scripts/seed_e2e.py.
import { expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

export const PASSWORD = process.env.E2E_PASSWORD ?? "Synthetic-E2E-Pass-2026!";
export const ACCOUNTS = {
  platformAdmin: "paula.platform@example.com",
  northwindAdmin: "ada.admin@example.com",
  recruiter: "rita.recruiter@example.com",
  contosoAdmin: "bo.admin@example.com",
  pendingAdmin: "pat.pending@example.com",
  casey: "casey.candidate@example.com",
  dana: "dana.candidate@example.com",
  evan: "evan.new@example.com",
} as const;

const SINK = path.resolve(import.meta.dirname, ".run", "emails");

export async function signIn(page: Page, email: string, password = PASSWORD): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

export async function signOut(page: Page): Promise<void> {
  await page.context().clearCookies();
  await page.goto("/login");
}

// The newest email sent to `to` whose subject matches, from the e2e sink.
export async function latestEmail(to: string, subject: RegExp, timeoutMs = 10_000): Promise<{ subject: string; html: string }> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (fs.existsSync(SINK)) {
      const messages = fs
        .readdirSync(SINK)
        .filter((f) => f.endsWith(".json"))
        .sort()
        .map((f) => JSON.parse(fs.readFileSync(path.join(SINK, f), "utf-8")))
        .filter((m) => m.to === to && subject.test(m.subject));
      if (messages.length) return messages[messages.length - 1];
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`No email to ${to} matching ${subject}`);
}

export function linkFrom(html: string, contains: string): string {
  const links = [...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1].replace(/&amp;/g, "&"));
  const link = links.find((l) => l.includes(contains));
  if (!link) throw new Error(`No link containing ${contains}`);
  const url = new URL(link);
  return url.pathname + url.search;
}

// A unique synthetic address for accounts a test registers itself.
export function uniqueEmail(prefix: string): string {
  return `${prefix}.${Date.now()}.${Math.floor(Math.random() * 1e6)}@example.com`;
}
