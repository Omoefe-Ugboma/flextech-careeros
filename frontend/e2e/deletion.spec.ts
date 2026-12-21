// Staged account deletion: request (password + phrase) signs the user
// out; signing back in shows the scheduled deletion, which can be
// cancelled. The only administrator of an organisation is refused.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, PASSWORD, signIn } from "./helpers";

test("request deletion, get signed out, sign back in and cancel", async ({ page }) => {
  await signIn(page, ACCOUNTS.evan);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Current password").fill(PASSWORD);
  await dialog.getByLabel(/Type DELETE MY ACCOUNT/).fill("DELETE MY ACCOUNT");
  await dialog.getByRole("button", { name: "Delete my account" }).click();
  await expect(page).toHaveURL(/\/login/);

  await signIn(page, ACCOUNTS.evan);
  await page.goto("/settings");
  await expect(page.getByText("Deletion scheduled")).toBeVisible();
  await page.getByRole("button", { name: "Keep my account" }).click();
  await expect(page.getByText("Your account will not be deleted.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete my account" })).toBeVisible();
});

test("a wrong password is refused and nothing changes", async ({ page }) => {
  await signIn(page, ACCOUNTS.dana);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Current password").fill("not-the-right-password");
  await dialog.getByLabel(/Type DELETE MY ACCOUNT/).fill("DELETE MY ACCOUNT");
  await dialog.getByRole("button", { name: "Delete my account" }).click();
  await expect(dialog.getByText("Your password is not correct.")).toBeVisible();
  await expect(page).toHaveURL(/\/settings/);
});

test("the only administrator of an organisation cannot request deletion", async ({ page }) => {
  await signIn(page, ACCOUNTS.contosoAdmin);
  await page.goto("/settings");
  await expect(page.getByText(/Invite another administrator before deleting your account/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete my account" })).toHaveCount(0);
});
