// Real-user mode (DATA_MODE=live) on a throwaway test server: the warning
// is gone, and an invited person goes from registration to an application
// that an employer answers, then withdraws and asks to be deleted.
// Synthetic people and files only.
import { expect, test, type Page } from "@playwright/test";

import { ACCOUNTS, PASSWORD, appCode, latestEmail, linkFrom, signIn, signOut, syntheticPdf, uniqueEmail } from "../helpers";

test.describe.configure({ mode: "serial" });

const NEW_PASSWORD = "Blue-kettle-orbit-71";
const guest = uniqueEmail("live.guest");
let address = "";

async function acceptNotice(page: Page) {
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Accept and continue" }).click();
  await expect(page.getByRole("heading", { name: "Our privacy notice has changed" })).toHaveCount(0);
}

test("the warning is replaced by the privacy notice, and nobody can enter as a demo person", async ({ page, request }) => {
  await page.goto("/login");
  await expect(page.getByText(/CareerOS processes the personal data you provide/)).toBeVisible();
  await expect(page.getByText(/synthetic data only/)).toHaveCount(0);
  await expect(page.getByText("Explore the demo")).toHaveCount(0);
  const entry = await request.post("/api/v1/auth/demo", { data: { persona: "candidate" }, headers: { Origin: new URL(page.url()).origin } });
  expect(entry.status()).toBeGreaterThanOrEqual(400);
});

test("an administrator with two-step sign-in invites a candidate", async ({ page }) => {
  await signIn(page, ACCOUNTS.platformAdmin);
  await acceptNotice(page);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Set up two-step sign-in" }).click();
  await page.getByLabel("Your password").fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Code from your app").fill(appCode((await page.getByLabel("Setup key").textContent())!));
  await page.getByRole("button", { name: "Turn on" }).click();
  await expect(page.getByRole("list", { name: "Recovery codes" }).getByRole("listitem")).toHaveCount(10);
  await page.goto("/admin/users");
  await page.getByLabel("Email address").fill(guest);
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByRole("cell", { name: guest, exact: true })).toBeVisible();
});

test("the candidate registers, uploads a CV under the notice and approves what was read", async ({ page }) => {
  await page.goto(linkFrom((await latestEmail(guest, /invit/i)).html, "/register/candidate"));
  await page.getByLabel(/full name/i).fill("Synthetic Guest");
  await page.getByLabel(/^password/i).fill(NEW_PASSWORD);
  await page.getByLabel(/confirm/i).fill(NEW_PASSWORD);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: /create/i }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(linkFrom((await latestEmail(guest, /verif/i)).html, "verify"));
  await page.getByRole("button", { name: "Verify my email" }).click();
  await expect(page.getByText(/verified/i).first()).toBeVisible();
  await signIn(page, guest, NEW_PASSWORD);

  await page.goto("/profile");
  await page.getByLabel("Full name *").fill("Synthetic Guest");
  await page.getByLabel("Email *").fill(guest);
  await page.getByRole("button", { name: "Create profile" }).click();
  await expect(page.getByRole("button", { name: "Save personal information" })).toBeVisible();

  await page.goto("/cv");
  await expect(page.getByRole("checkbox", { name: /synthetic test data only/ })).toHaveCount(0);
  await page.getByRole("checkbox", { name: /I have read the privacy notice/ }).check();
  const pdf = syntheticPdf(["Name: Synthetic Guest", `Email: ${guest}`, "Headline: Backend engineer", "Location: Port Louis", "Skills: Python, FastAPI, PostgreSQL, Docker", "Summary: Synthetic CV for the live journey."]);
  await page.locator('input[type="file"]').setInputFiles({ name: "guest.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.getByRole("button", { name: /^Approve/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /^Approve/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve", exact: true }).click();
  const activate = page.getByRole("button", { name: /Make this my active/ });
  await activate.click();
  await expect(activate).toHaveCount(0);
});

test("the candidate matches, prepares, approves and sends an application", async ({ page }) => {
  await signIn(page, guest, NEW_PASSWORD);
  await page.goto("/jobs");
  await page.getByRole("link", { name: "Backend Engineer" }).first().click();
  await page.getByRole("button", { name: "Prepare application" }).click();
  await expect(page).toHaveURL(/\/applications\/\d+$/);
  address = new URL(page.url()).pathname;
  await page.getByRole("button", { name: /^Generate/ }).click();
  await page.getByRole("button", { name: /^(Yes, generate|Generate|Confirm)/ }).last().click();
  await expect(page.getByText("Your application content is ready. Review it below.")).toBeVisible();
  await page.getByRole("button", { name: /^Approve/ }).click();
  await page.getByRole("button", { name: /^(Yes, approve|Confirm|Approve)/ }).last().click();
  await page.getByRole("button", { name: "Send application" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Send application" }).click();
  await expect(page.getByText("Sent by you")).toBeVisible();
});

test("the recruiter accepts the notice and moves it to interview", async ({ page }) => {
  await signIn(page, ACCOUNTS.recruiter);
  await acceptNotice(page);
  await page.goto("/employer/applications");
  await page.getByRole("button", { name: /^Open Synthetic Guest's application/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Stage").selectOption("interview");
  await dialog.getByRole("button", { name: "Move to Interview" }).click();
  await dialog.getByRole("button", { name: "Close" }).last().click();
  await expect(page.getByRole("button", { name: "Interview (1)" })).toBeVisible();
});

test("the candidate sees it, withdraws, and asks for the account to be deleted", async ({ page }) => {
  await signIn(page, guest, NEW_PASSWORD);
  await page.goto(address);
  await expect(page.getByText("Moved to interview")).toBeVisible();
  await page.getByRole("button", { name: /^Withdraw/ }).click();
  await page.getByRole("button", { name: /withdraw/i }).last().click();
  await expect(page.getByText("Withdrawn by you")).toBeVisible();
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Current password").fill(NEW_PASSWORD);
  await dialog.getByLabel(/Type DELETE MY ACCOUNT/).fill("DELETE MY ACCOUNT");
  await dialog.getByRole("button", { name: "Delete my account" }).click();
  await expect(page).toHaveURL(/\/login/);

  await signOut(page);
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/employer/applications");
  await expect(page.getByText("No applications yet")).toBeVisible();
});
