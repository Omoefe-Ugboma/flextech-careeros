// Organisation profile: immaterial edits apply at once; a name change
// waits for the platform admin, then shows on the organisation's jobs.
import { expect, test } from "@playwright/test";

import { ACCOUNTS, signIn, signOut } from "./helpers";

test("profile edit, name change review and approval", async ({ page }) => {
  await signIn(page, ACCOUNTS.contosoAdmin);
  await page.goto("/organisation/profile");
  const form = page.getByRole("form", { name: "Organisation details" });
  await form.getByLabel(/^Name/).fill("Contoso Global Synthetic Ltd");
  await form.getByLabel(/^Description/).fill("Synthetic support services for e2e tests.");
  await form.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Description updated. Name sent for review.")).toBeVisible();
  await expect(page.getByText("Waiting for review")).toBeVisible();
  // The current name stays until approved.
  await expect(page.getByRole("definition").filter({ hasText: /^Contoso Synthetic Ltd$/ })).toBeVisible();
  await signOut(page);

  await signIn(page, ACCOUNTS.casey);
  await page.goto("/jobs");
  await expect(page.getByText("Contoso Synthetic Ltd").first()).toBeVisible();
  await expect(page.getByText("Contoso Global Synthetic Ltd")).toHaveCount(0);
  await signOut(page);

  await signIn(page, ACCOUNTS.platformAdmin);
  await page.goto("/admin/organisations");
  const changes = page.getByRole("list", { name: "Requested profile changes" });
  await changes.getByRole("listitem").filter({ hasText: "Contoso Global Synthetic Ltd" }).getByRole("button", { name: "Approve change" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Approve change" }).click();
  await expect(page.getByText("The change for Contoso Synthetic Ltd was approved.")).toBeVisible();
  await signOut(page);

  await signIn(page, ACCOUNTS.casey);
  await page.goto("/jobs");
  await expect(page.getByText("Contoso Global Synthetic Ltd").first()).toBeVisible();
});

test("recruiters see the profile read-only; candidates cannot open it", async ({ page }) => {
  await signIn(page, ACCOUNTS.recruiter);
  await page.goto("/organisation/profile");
  await expect(page.getByText("Read only")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save changes" })).toHaveCount(0);
  await signOut(page);

  await signIn(page, ACCOUNTS.casey);
  await page.goto("/organisation/profile");
  await expect(page.getByRole("heading", { name: "Organisation profile" })).toHaveCount(0);
});
