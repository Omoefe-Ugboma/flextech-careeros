// An application's whole life, on a phone and a desktop: the candidate
// prepares, approves and sends it; the employer moves it along; the
// candidate sees the stage but not the note; another organisation sees
// nothing; withdrawing hides it from the employer.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn, signOut } from "./helpers";

test.describe.configure({ mode: "serial" });
let address = "";

test("a candidate prepares, approves and sends an application from a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await signIn(page, ACCOUNTS.casey);
  await page.goto("/jobs");
  await page.getByRole("link", { name: "Backend Engineer" }).first().click();
  await page.getByRole("button", { name: "Prepare application" }).click();
  await expect(page).toHaveURL(/\/applications\/\d+$/);
  address = new URL(page.url()).pathname;
  await expect(page.getByText("Approve the application before you send it.")).toBeVisible();
  await page.getByRole("button", { name: /^Generate/ }).click();
  await page.getByRole("button", { name: /^(Yes, generate|Generate|Confirm)/ }).last().click();
  await expect(page.getByText("Your application content is ready. Review it below.")).toBeVisible();
  await page.getByRole("button", { name: /^Approve/ }).click();
  await page.getByRole("button", { name: /^(Yes, approve|Confirm|Approve)/ }).last().click();

  await page.getByRole("button", { name: "Send application" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("your name, email address, phone number");
  await dialog.getByRole("button", { name: "Send application" }).click();
  await expect(page.getByText("Sent by you")).toBeVisible();
  await expect(page.getByText("Sent to the employer through CareerOS.")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
});

test("the recruiter reads it and moves it to interview, with a private note", async ({ page }) => {
  await signIn(page, ACCOUNTS.recruiter);
  await page.getByRole("link", { name: "Received applications" }).click();
  await page.getByRole("button", { name: /^Open Casey Candidate's application/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(ACCOUNTS.casey)).toBeVisible();
  await dialog.getByLabel("Stage").selectOption("interview");
  await dialog.getByLabel(/Note for your team/).fill("Synthetic private note");
  await dialog.getByRole("button", { name: "Move to Interview" }).click();
  await expect(dialog.getByText("Synthetic private note")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).last().click();
  await expect(page.getByRole("button", { name: "Interview (1)" })).toBeVisible();
  // On a phone the page still fits.
  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByRole("button", { name: /^Open Casey/ }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
});

test("another organisation sees nothing of it", async ({ page }) => {
  await signIn(page, ACCOUNTS.contosoAdmin);
  await page.goto("/employer/applications");
  await expect(page.getByText("No applications yet")).toBeVisible();
});

test("the candidate sees the stage, not the note, and can withdraw", async ({ page }) => {
  await signIn(page, ACCOUNTS.casey);
  await page.goto("/notifications");
  await expect(page.getByText("Employer update: Interview").first()).toBeVisible();
  await page.goto(address);
  await expect(page.getByText("Moved to interview")).toBeVisible();
  await expect(page.getByText("Synthetic private note")).toHaveCount(0);
  await page.getByRole("button", { name: /^Withdraw/ }).click();
  await page.getByRole("button", { name: /withdraw/i }).last().click();
  await expect(page.getByText("Withdrawn by you")).toBeVisible();

  await signOut(page);
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/employer/applications");
  await expect(page.getByText("No applications yet")).toBeVisible();
});
