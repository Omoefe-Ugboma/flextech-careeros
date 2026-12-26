// The real-user controls switched on together: an administrator sets up
// two-step sign-in and invites a candidate, who accepts the privacy
// notice, registers and uploads a CV that is read after the upload.
// Synthetic people and files only.
import { createHmac } from "node:crypto";

import { expect, test, type Page } from "@playwright/test";

import { ACCOUNTS, PASSWORD, latestEmail, linkFrom, signIn, signOut, syntheticPdf, uniqueEmail } from "../helpers";

test.describe.configure({ mode: "serial" });

const NEW_PASSWORD = "Blue-kettle-orbit-71";
const guest = uniqueEmail("invited.guest");
let recoveryCodes: string[] = [];

/** What an authenticator app would show now (RFC 6238). */
function appCode(key: string): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...key.replace(/\s/g, "")].map((c) => alphabet.indexOf(c).toString(2).padStart(5, "0")).join("");
  const secret = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const step = Buffer.alloc(8);
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const digest = createHmac("sha1", secret).update(step).digest();
  const offset = digest[19] & 15;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function acceptNotice(page: Page) {
  await expect(page.getByRole("heading", { name: "Our privacy notice has changed" })).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Accept and continue" }).click();
  await expect(page.getByRole("heading", { name: "Our privacy notice has changed" })).toHaveCount(0);
}

test("the demonstration warning is still shown", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByText("Demo: synthetic data only. Do not upload a real CV or personal information.")).toBeVisible();
});

test("an administrator accepts the notice, sets up two-step sign-in and invites a candidate", async ({ page }) => {
  await signIn(page, ACCOUNTS.platformAdmin);
  await acceptNotice(page);
  await page.goto("/admin/users");
  await expect(page.getByText(/Set up two-step sign-in in Settings/).first()).toBeVisible();

  await page.goto("/settings");
  await page.getByRole("button", { name: "Set up two-step sign-in" }).click();
  await page.getByLabel("Your password").fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  const key = (await page.getByLabel("Setup key").textContent())!;
  await page.getByLabel("Code from your app").fill(appCode(key));
  await page.getByRole("button", { name: "Turn on" }).click();
  const codes = page.getByRole("list", { name: "Recovery codes" }).getByRole("listitem");
  await expect(codes).toHaveCount(10);
  recoveryCodes = await codes.allTextContents();

  await page.goto("/admin/users");
  await page.getByLabel("Email address").fill(guest);
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByRole("cell", { name: guest, exact: true })).toBeVisible();
  await expect(page.getByText("Waiting", { exact: true })).toBeVisible();
});

test("the password alone no longer opens the administrator's account", async ({ page }) => {
  await signIn(page, ACCOUNTS.platformAdmin);
  await expect(page.getByRole("heading", { name: "Enter your code" })).toBeVisible();
  await page.goto("/admin/users");
  await expect(page.getByRole("heading", { name: "Enter your code" })).toBeVisible();
  await page.getByLabel("Code", { exact: true }).fill("000000");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText(/That code is not correct/)).toBeVisible();
  await page.getByLabel("Code", { exact: true }).fill(recoveryCodes[0]);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Users", exact: true })).toBeVisible();
  await page.reload(); // the session keeps it
  await expect(page.getByRole("heading", { name: "Users", exact: true })).toBeVisible();
});

test("nobody registers without an invitation", async ({ page }) => {
  await page.goto("/register/candidate");
  await expect(page.getByText(/open by invitation only/)).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveCount(0);
});

test("the invited candidate registers, and a CV is read after the upload", async ({ page }) => {
  const invitation = await latestEmail(guest, /invit/i);
  const link = linkFrom(invitation.html, "/register/candidate");
  await page.goto(link);
  await expect(page.getByLabel(/email/i)).toHaveValue(guest);
  await page.getByLabel(/full name/i).fill("Synthetic Guest");
  await page.getByLabel(/^password/i).fill(NEW_PASSWORD);
  await page.getByLabel(/confirm/i).fill(NEW_PASSWORD);
  await page.getByRole("button", { name: /create/i }).click();
  await expect(page.getByText("Read and accept the privacy notice to continue.")).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /create/i }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();

  await page.goto(link);
  await expect(page.getByText(/Registration is by invitation/)).toBeVisible(); // used

  const verification = await latestEmail(guest, /verif/i);
  await page.goto(linkFrom(verification.html, "verify"));
  await page.getByRole("button", { name: "Verify my email" }).click();
  await expect(page.getByText(/verified/i).first()).toBeVisible();
  await signIn(page, guest, NEW_PASSWORD);
  await expect(page.getByRole("heading", { name: "Our privacy notice has changed" })).toHaveCount(0); // accepted already

  await page.goto("/profile");
  await page.getByLabel("Full name *").fill("Synthetic Guest");
  await page.getByLabel("Email *").fill(guest);
  await page.getByRole("button", { name: "Create profile" }).click();
  await expect(page.getByRole("button", { name: "Save personal information" })).toBeVisible();

  await page.goto("/cv");
  const pdf = syntheticPdf(["Name: Synthetic Guest", "Headline: Data analyst", "Location: Port Louis", "Skills: Kotlin, Synthetic Queue Skill", "Summary: Synthetic CV for the queue."]);
  await page.getByRole("checkbox", { name: /synthetic test data only/ }).check();
  await page.locator('input[type="file"]').setInputFiles({ name: "guest.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.getByText(/We are reading it now/)).toBeVisible();
  // No reload: the page follows it by itself.
  await expect(page.getByText("Synthetic Queue Skill").first()).toBeVisible({ timeout: 30_000 });
  await signOut(page);
});
